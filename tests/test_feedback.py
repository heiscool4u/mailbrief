"""정정 기록·주간 통계·정정 서버 테스트(합성 데이터, 임시 폴더만 사용)."""

import http.client
import json
import stat
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from mailbrief import feedback
from mailbrief.__main__ import main
from mailbrief.serve import make_server

NOW = datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)


def test_record_stores_only_ids_and_values_with_0600(tmp_path):
    path = tmp_path / "sub" / "fb.jsonl"
    feedback.record(path, "m001", feedback.PRIORITY, "LOW", "HIGH", now=NOW)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert set(rec) == {"ts", "mail_id", "kind", "predicted", "corrected"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mail_id": "", "kind": "priority", "predicted": "LOW", "corrected": "HIGH"},
        {"mail_id": "a", "kind": "priority", "predicted": "LOW", "corrected": "LOW"},
        {"mail_id": "a", "kind": "priority", "predicted": "LOW", "corrected": "X"},
        {"mail_id": "a", "kind": "other"},
    ],
)
def test_record_rejects_bad_input(tmp_path, kwargs):
    with pytest.raises(ValueError):
        feedback.record(tmp_path / "fb.jsonl", **kwargs)
    assert not (tmp_path / "fb.jsonl").exists()


def test_load_missing_is_empty_and_corrupt_line_reports_number(tmp_path):
    assert feedback.load(tmp_path / "none.jsonl") == []
    bad = tmp_path / "bad.jsonl"
    bad.write_text("not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="1번째"):
        feedback.load(bad)


def test_weekly_counts_latest_per_mail_and_window(tmp_path):
    path = tmp_path / "fb.jsonl"
    feedback.record(path, "a", feedback.PRIORITY, "LOW", "MEDIUM", now=NOW - timedelta(days=1))
    feedback.record(path, "a", feedback.PRIORITY, "LOW", "HIGH", now=NOW - timedelta(hours=1))
    feedback.record(path, "b", feedback.PRIORITY, "MEDIUM", "LOW", now=NOW - timedelta(days=2))
    feedback.record(path, "c", feedback.DEADLINE, now=NOW - timedelta(days=2))
    feedback.record(path, "old", feedback.PRIORITY, "LOW", "HIGH", now=NOW - timedelta(days=30))
    text = feedback.render_weekly(feedback.load(path), total=10, now=NOW)
    assert "중요도 정정: 2건 · 마감 틀림 표시: 1건" in text
    assert "80.0%" in text
    assert "LOW → HIGH: 1건" in text and "LOW → MEDIUM" not in text


def test_weekly_accuracy_never_negative():
    base = {"ts": NOW.isoformat(), "kind": "priority", "predicted": "LOW", "corrected": "HIGH"}
    recs = [{**base, "mail_id": c} for c in "ab"]
    assert "0.0%" in feedback.render_weekly(recs, total=1, now=NOW)


def test_weekly_empty():
    assert "정정 기록이 없다" in feedback.render_weekly([], total=0, now=NOW)


def _run_report(tmp_path):
    out = tmp_path / "out"
    assert main(["run", "--out", str(out), "--date", "2026-11-17"]) == 0
    return out


def _serve(tmp_path):
    out = _run_report(tmp_path)
    server = make_server(0, out, tmp_path / "fb.jsonl")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _request(server, method, path, body=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    headers = {"Host": host or f"127.0.0.1:{server.server_port}"}
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    conn.request(method, path, body, headers)
    resp = conn.getresponse()
    return resp.status, resp.read().decode("utf-8"), resp


def test_serve_page_has_buttons_and_saves_correction(tmp_path):
    server = _serve(tmp_path)
    try:
        status, page, _ = _request(server, "GET", "/")
        assert status == 200 and server.token in page and "마감 틀림" in page
        mail_id = json.loads(next((tmp_path / "out").glob("*.json")).read_text())[
            "context"
        ]["sections"][0]["items"][0]["id"]
        form = urlencode({"token": server.token, "id": mail_id, "action": "LOW"})
        status, _, resp = _request(server, "POST", "/feedback", form)
        assert status == 303 and resp.getheader("Location") == f"/#m-{mail_id}"
        recs = feedback.load(tmp_path / "fb.jsonl")
        assert [(r["mail_id"], r["predicted"], r["corrected"]) for r in recs] == [
            (mail_id, "HIGH", "LOW")
        ]
        assert "정정함: LOW" in _request(server, "GET", "/")[1]
    finally:
        server.shutdown()
        server.server_close()


def test_serve_rejects_bad_token_host_and_unknown_mail(tmp_path):
    server = _serve(tmp_path)
    try:
        good = urlencode({"token": server.token, "id": "nope", "action": "LOW"})
        assert _request(server, "POST", "/feedback", good)[0] == 400
        bad_token = urlencode({"token": "x", "id": "m001", "action": "LOW"})
        assert _request(server, "POST", "/feedback", bad_token)[0] == 403
        assert _request(server, "GET", "/", host="evil.example:80")[0] == 403
        assert _request(server, "GET", "/other")[0] == 404
        assert _request(server, "GET", "/?x=1")[0] == 200
        assert not (tmp_path / "fb.jsonl").exists()
    finally:
        server.shutdown()
        server.server_close()


def test_weekly_command_counts_unique_processed_mails(tmp_path, capsys):
    out = _run_report(tmp_path)
    fb = tmp_path / "fb.jsonl"
    assert main(["weekly", "--out", str(out), "--feedback", str(fb), "--days", "36500"]) == 0
    assert "처리한 메일: 36통" in capsys.readouterr().out
