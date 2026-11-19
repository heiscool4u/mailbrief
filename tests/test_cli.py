import json
import subprocess
import sys
import types
from datetime import date
from pathlib import Path

import pytest

from mailbrief.__main__ import main
from mailbrief.models import Mail
from mailbrief.sources.mock import DEFAULT_PATH, MockSource

REPO_ROOT = Path(__file__).resolve().parents[1]
UNREAD = len(MockSource().fetch_unread())


def _run(tmp_path, *extra):
    return main(["run", "--out", str(tmp_path / "out"), *extra])


def _read(tmp_path, name):
    return (tmp_path / "out" / name).read_text(encoding="utf-8")


def _fake_mail(mail_id: str, subject: str) -> Mail:
    return Mail(
        id=mail_id,
        sender="sender@example.com",
        sender_name="Sam Example",
        subject=subject,
        body="Please confirm the schedule by 2026-12-02.",
        received_at="2026-11-30T09:00:00+09:00",
        is_unread=True,
    )


def test_default_run_writes_both_reports(tmp_path, capsys):
    assert _run(tmp_path) == 0
    out = capsys.readouterr().out
    files = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert len(files) == 3  # html, json(사이드카), md
    assert files[0].startswith("report_") and files[0].endswith(".html")
    assert files[1].endswith(".json")
    assert files[2].endswith(".md")
    assert f"처리한 메일: {UNREAD}통" in out
    assert "HIGH" in out and "MEDIUM" in out and "LOW" in out
    assert "백엔드: rules" in out
    assert str(tmp_path / "out" / files[2]) in out
    assert str(tmp_path / "out" / files[0]) in out


def test_default_run_skips_read_mails(tmp_path, capsys):
    total = len(json.loads(DEFAULT_PATH.read_text(encoding="utf-8")))
    assert UNREAD < total
    assert _run(tmp_path) == 0
    assert f"처리한 메일: {UNREAD}통" in capsys.readouterr().out


def test_default_date_is_latest_received_date(tmp_path):
    expected = max(m.received_at for m in MockSource().fetch_unread())[:10]
    assert _run(tmp_path) == 0
    assert (tmp_path / "out" / f"report_{expected}.md").is_file()


def test_limit(tmp_path, capsys):
    assert _run(tmp_path, "--limit", "3") == 0
    assert "처리한 메일: 3통" in capsys.readouterr().out


def test_limit_must_be_positive(tmp_path, capsys):
    with pytest.raises(SystemExit) as info:
        _run(tmp_path, "--limit", "0")
    assert info.value.code == 2


def test_explicit_date(tmp_path):
    assert _run(tmp_path, "--date", "2026-12-01") == 0
    assert (tmp_path / "out" / "report_2026-12-01.md").is_file()
    assert (tmp_path / "out" / "report_2026-12-01.html").is_file()


@pytest.mark.parametrize("bad", ["2026-13-01", "20261201", "내일", "2026-1-5"])
def test_invalid_date(tmp_path, capsys, bad):
    assert _run(tmp_path, "--date", bad) == 1
    err = capsys.readouterr().err
    assert err.startswith("mailbrief: 오류:")
    assert "--date" in err
    assert "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_missing_mock_file(tmp_path, capsys):
    assert _run(tmp_path, "--mock-file", str(tmp_path / "none.json")) == 1
    err = capsys.readouterr().err
    assert err.startswith("mailbrief: 오류:")
    assert "Traceback" not in err


def test_broken_json(tmp_path, capsys):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert _run(tmp_path, "--mock-file", str(broken)) == 1
    err = capsys.readouterr().err
    assert err.startswith("mailbrief: 오류:")
    assert "Traceback" not in err


def test_wrong_shape_json(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text('{"a": 1}', encoding="utf-8")
    assert _run(tmp_path, "--mock-file", str(bad)) == 1
    assert "최상위가 배열이 아니다" in capsys.readouterr().err


def test_empty_mock_file_uses_today(tmp_path, capsys):
    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    before = date.today()
    assert _run(tmp_path, "--mock-file", str(empty)) == 0
    assert "처리한 메일: 0통" in capsys.readouterr().out
    names = {p.name for p in (tmp_path / "out").iterdir()}
    assert {f"report_{d.isoformat()}.md" for d in (before, date.today())} & names


def test_gemini_without_key_falls_back(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert _run(tmp_path, "--backend", "gemini", "--limit", "3") == 0
    out = capsys.readouterr().out
    assert "백엔드: gemini→rules 폴백" in out
    assert "폴백 사유: GEMINI_API_KEY 없음 3건" in out
    assert "gemini→rules 폴백" in _read(tmp_path, next(
        p.name for p in (tmp_path / "out").iterdir() if p.suffix == ".md"
    ))


def test_local_without_model_is_error(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LOCAL_LLM_MODEL", raising=False)
    assert _run(tmp_path, "--backend", "local") == 1
    assert "LOCAL_LLM_MODEL" in capsys.readouterr().err


def _install_fake_gmail(monkeypatch, mails):
    calls = []

    class FakeGmailSource:
        def __init__(self, days=None):
            calls.append("init" if days is None else ("init", days))

        def fetch_unread(self, limit=None):
            calls.append(("fetch", limit))
            return mails if limit is None else mails[:limit]

    module = types.ModuleType("mailbrief.sources.gmail")
    module.GmailSource = FakeGmailSource
    monkeypatch.setitem(sys.modules, "mailbrief.sources.gmail", module)
    return calls


def test_days_is_passed_to_gmail_source(tmp_path, monkeypatch):
    calls = _install_fake_gmail(monkeypatch, [_fake_mail("g1", "Schedule check")])
    assert _run(tmp_path, "--source", "gmail", "--days", "3") == 0
    assert calls == [("init", 3), ("fetch", None)]


def test_days_rejected_for_mock_source(tmp_path, capsys):
    assert _run(tmp_path, "--days", "3") == 2
    assert "--days" in capsys.readouterr().err


def test_cloud_guard_blocks_gmail_with_gemini(tmp_path, monkeypatch, capsys):
    calls = _install_fake_gmail(monkeypatch, [_fake_mail("g1", "Schedule")])
    assert _run(tmp_path, "--source", "gmail", "--backend", "gemini") == 2
    err = capsys.readouterr().err
    assert "--allow-cloud-llm" in err
    assert "외부" in err
    assert calls == []
    assert not (tmp_path / "out").exists()


def test_cloud_guard_blocks_gmail_with_remote_local_url(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LOCAL_LLM_MODEL", "m")
    monkeypatch.setenv("LOCAL_LLM_URL", "https://llm.example.com/v1")
    calls = _install_fake_gmail(monkeypatch, [_fake_mail("g1", "Schedule")])
    assert _run(tmp_path, "--source", "gmail", "--backend", "local") == 2
    assert "--allow-cloud-llm" in capsys.readouterr().err
    assert calls == []


def test_cloud_guard_passes_gmail_with_localhost_local_url(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_MODEL", "m")
    monkeypatch.setenv("LOCAL_LLM_URL", "http://127.0.0.1:8000/v1")
    calls = _install_fake_gmail(monkeypatch, [_fake_mail("g1", "Schedule")])
    assert _run(tmp_path, "--source", "gmail", "--backend", "local") == 0
    assert calls == ["init", ("fetch", None)]


def test_cloud_guard_allows_with_flag(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    calls = _install_fake_gmail(monkeypatch, [_fake_mail("g1", "Schedule")])
    code = _run(tmp_path, "--source", "gmail", "--backend", "gemini", "--allow-cloud-llm")
    assert code == 0
    assert calls == ["init", ("fetch", None)]
    assert "백엔드: gemini→rules 폴백" in capsys.readouterr().out


def test_guard_does_not_apply_to_mock_or_local(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert _run(tmp_path, "--backend", "gemini", "--limit", "1") == 0


def test_gmail_source_path(tmp_path, monkeypatch, capsys):
    mails = [_fake_mail("g1", "Schedule check"), _fake_mail("g2", "Second note")]
    calls = _install_fake_gmail(monkeypatch, mails)
    before = date.today()
    assert _run(tmp_path, "--source", "gmail", "--backend", "rules") == 0
    out = capsys.readouterr().out
    assert "처리한 메일: 2통" in out
    assert "소스: Gmail(읽기 전용)" in out
    assert calls == ["init", ("fetch", None)]
    names = {p.name for p in (tmp_path / "out").iterdir()}
    assert {f"report_{d.isoformat()}.md" for d in (before, date.today())} & names
    md = next(p for p in (tmp_path / "out").iterdir() if p.suffix == ".md")
    text = md.read_text(encoding="utf-8")
    assert "Schedule check" in text and "Gmail(읽기 전용)" in text


def test_gmail_not_imported_for_mock(tmp_path, monkeypatch):
    def boom(name):
        raise AssertionError("gmail 모듈을 불러서는 안 된다")

    module = types.ModuleType("mailbrief.sources.gmail")
    module.__getattr__ = boom
    monkeypatch.setitem(sys.modules, "mailbrief.sources.gmail", module)
    assert _run(tmp_path, "--limit", "2") == 0


def test_gmail_setup_error_is_reported(tmp_path, monkeypatch, capsys):
    class NoCredentials:
        def __init__(self, days=None):
            pass

        def fetch_unread(self, limit=None):
            raise FileNotFoundError("OAuth 클라이언트 비밀 파일이 없다")

    module = types.ModuleType("mailbrief.sources.gmail")
    module.GmailSource = NoCredentials
    monkeypatch.setitem(sys.modules, "mailbrief.sources.gmail", module)
    assert _run(tmp_path, "--source", "gmail") == 1
    err = capsys.readouterr().err
    assert err.startswith("mailbrief: 오류:")
    assert "Traceback" not in err


def test_same_input_same_files(tmp_path):
    for name in ("a", "b"):
        assert main(["run", "--out", str(tmp_path / name)]) == 0
    first = sorted((tmp_path / "a").iterdir())
    second = sorted((tmp_path / "b").iterdir())
    assert [p.name for p in first] == [p.name for p in second]
    for x, y in zip(first, second, strict=True):
        assert x.read_bytes() == y.read_bytes()


def test_gen_subcommand_removed():
    with pytest.raises(SystemExit) as info:
        main(["gen"])
    assert info.value.code == 2


def test_module_entry_point_in_subprocess(tmp_path):
    out = tmp_path / "out"
    proc = subprocess.run(
        [sys.executable, "-m", "mailbrief", "run", "--out", str(out)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert f"처리한 메일: {UNREAD}통" in proc.stdout
    assert len(list(out.iterdir())) == 3
