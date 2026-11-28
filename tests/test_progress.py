"""앱 로딩 화면용 진행률 기록·조회 테스트(합성 데이터)."""

import http.client
import json
import threading

from mailbrief import progress
from mailbrief.__main__ import main
from mailbrief.serve import make_server
from tests.test_agent import FakeKeys


def test_run_with_progress_ends_done_and_holds_no_mail_content(tmp_path):
    out = tmp_path / "out"
    assert main(["run", "--out", str(out), "--date", "2026-11-17", "--progress"]) == 0
    p = progress.read(out)
    assert p["state"] == "done" and p["pct"] == 100 and set(p) == {"pct", "msg", "state", "ts"}


def test_run_without_flag_writes_nothing(tmp_path):
    out = tmp_path / "out"
    assert main(["run", "--out", str(out), "--date", "2026-11-17"]) == 0
    assert progress.read(out) == {"state": "none"}


def test_run_failure_marks_error(tmp_path):
    out = tmp_path / "out"
    code = main(["run", "--out", str(out), "--mock-file", str(tmp_path / "없음.json"),
                 "--progress"])
    assert code == 1 and progress.read(out)["state"] == "error"


def test_span_maps_counts_into_range(tmp_path):
    prog = progress.Progress(tmp_path / "p.json")
    prog.span(5, 75, "가져오는 중")(7, 14)
    data = json.loads((tmp_path / "p.json").read_text(encoding="utf-8"))
    assert data["pct"] == 40 and data["msg"] == "가져오는 중 7/14"


def test_loading_page_and_progress_endpoint(tmp_path):
    out = tmp_path / "out"
    assert main(["run", "--out", str(out), "--date", "2026-11-17", "--progress"]) == 0
    srv = make_server(0, out, tmp_path / "fb.jsonl", tmp_path / "state.json",
                      settings_path=tmp_path / "settings.json", keystore=FakeKeys())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def get(path, host=None):
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            conn.request("GET", path, headers={"Host": host or f"127.0.0.1:{srv.server_port}"})
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8")
        status, page = get("/loading")
        assert status == 200 and "/progress" in page and 'location.replace("/app")' in page
        status, body = get("/progress")
        assert status == 200 and json.loads(body)["state"] == "done"
        assert get("/progress", host="evil.example:80")[0] == 403
    finally:
        srv.shutdown()
        srv.server_close()
