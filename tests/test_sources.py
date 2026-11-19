import json
import os
import stat
from pathlib import Path

import pytest

from mailbrief.sources import gmail
from mailbrief.sources.gmail import SCOPES, GmailSource, html_to_text, parse_message
from mailbrief.sources.mock import DEFAULT_PATH, MockSource

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---- mock ----

def test_mock_returns_only_unread():
    mails = MockSource(FIXTURES / "mails_min.json").fetch_unread()
    assert [m.id for m in mails] == ["m1", "m3"]
    assert all(m.is_unread for m in mails)
    assert mails[0].sender == "alice@example.com"


def test_mock_limit():
    assert [m.id for m in MockSource(FIXTURES / "mails_min.json").fetch_unread(1)] == ["m1"]


def test_mock_default_path_is_package_relative():
    assert DEFAULT_PATH == Path(gmail.__file__).resolve().parents[2] / "samples" / "mails.json"


def _write(tmp_path, data) -> Path:
    path = tmp_path / "mails.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_mock_missing_field(tmp_path):
    item = load("mails_min.json")[0]
    del item["subject"]
    with pytest.raises(ValueError, match=r"id='m1'.*'subject' 누락"):
        MockSource(_write(tmp_path, [item])).fetch_unread()


def test_mock_wrong_type(tmp_path):
    item = {**load("mails_min.json")[0], "is_unread": "yes"}
    with pytest.raises(ValueError, match=r"id='m1'.*'is_unread'.*bool"):
        MockSource(_write(tmp_path, [item])).fetch_unread()


def test_mock_missing_id_uses_index(tmp_path):
    items = load("mails_min.json")
    del items[1]["id"]
    with pytest.raises(ValueError, match=r"1번째 항목.*'id' 누락"):
        MockSource(_write(tmp_path, items)).fetch_unread()


def test_mock_top_level_not_list(tmp_path):
    with pytest.raises(ValueError, match="배열"):
        MockSource(_write(tmp_path, {"id": "m1"})).fetch_unread()


# ---- gmail: 스코프·인증 ----

def test_scopes_readonly_only():
    assert SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]


def test_missing_credentials_file_guides_setup(tmp_path):
    with pytest.raises(FileNotFoundError, match="Google Cloud Console"):
        gmail.load_credentials(tmp_path / "credentials.json", tmp_path / "token.json")


def test_save_token_permission_0600(tmp_path):
    class FakeCreds:
        def to_json(self):
            return '{"token": "fake"}'

    path = tmp_path / "token.json"
    path.write_text("old")
    os.chmod(path, 0o644)
    gmail._save_token(FakeCreds(), path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text() == '{"token": "fake"}'


# ---- gmail: 파싱 ----

def test_parse_plain():
    mail = parse_message(load("gmail_plain.json"))
    assert mail.id == "msg-plain-001"
    assert mail.sender == "alice@example.com"
    assert mail.sender_name == "Alice Kim"
    assert mail.subject == "Weekly report"
    assert mail.body == "Hi,\nPlease review the weekly report."
    assert mail.received_at == "2026-11-16T09:30:00+09:00"
    assert mail.is_unread is True


def test_parse_multipart_html_fallback_skips_attachment():
    mail = parse_message(load("gmail_multipart_html.json"))
    assert mail.sender == "bob@example.com"
    assert mail.sender_name == ""
    assert mail.body == "Invoice & receipt\nDue Friday"
    assert "ATTACHMENT" not in mail.body
    assert mail.received_at == "2026-11-16T09:00:00+00:00"  # Date 없음 → internalDate
    assert mail.is_unread is False


def test_parse_korean_rfc2047():
    mail = parse_message(load("gmail_korean_subject.json"))
    assert mail.subject == "회의 일정 변경 안내"
    assert mail.sender_name == "홍길동"
    assert mail.sender == "hong@example.com"
    assert mail.body == "내일 회의는 오후 3시로 변경됩니다."  # text/plain 우선
    assert mail.is_unread is True


def test_html_to_text_strips_script():
    assert html_to_text("<script>x=1</script><div>A</div><div>B</div>") == "A\nB"


# ---- gmail: 가짜 서비스로 조회 ----

class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self, num_retries=0):
        return self._result


class FakeMessages:
    def __init__(self, pages, store):
        self.pages = pages  # pageToken(None=첫 페이지) → (ids, nextPageToken)
        self.store = store
        self.list_calls = []
        self.get_calls = []

    def list(self, **kwargs):
        self.list_calls.append(kwargs)
        ids, nxt = self.pages[kwargs.get("pageToken")]
        ids = ids[: kwargs.get("maxResults", len(ids))]
        resp = {"messages": [{"id": i, "threadId": i} for i in ids]}
        if nxt:
            resp["nextPageToken"] = nxt
        return _Call(resp)

    def get(self, **kwargs):
        self.get_calls.append(kwargs)
        return _Call(self.store[kwargs["id"]])


class FakeService:
    def __init__(self, messages):
        self._messages = messages

    def users(self):
        return self

    def messages(self):
        return self._messages


def _fake(pages):
    base = load("gmail_plain.json")
    ids = [i for page_ids, _ in pages.values() for i in page_ids]
    store = {i: {**base, "id": i} for i in ids}
    return FakeMessages(pages, store)


PAGES = {None: (["a", "b"], "p2"), "p2": (["c", "d"], "p3"), "p3": (["e"], None)}


def test_fetch_unread_paginates_up_to_limit():
    msgs = _fake(PAGES)
    mails = GmailSource(FakeService(msgs)).fetch_unread(limit=3)
    assert [m.id for m in mails] == ["a", "b", "c"]
    assert msgs.list_calls == [
        {"userId": "me", "q": "is:unread", "maxResults": 3},
        {"userId": "me", "q": "is:unread", "maxResults": 1, "pageToken": "p2"},
    ]
    assert all(c["format"] == "full" and c["userId"] == "me" for c in msgs.get_calls)
    assert len(msgs.get_calls) == 3


def test_days_adds_newer_than_to_query():
    msgs = _fake(PAGES)
    GmailSource(FakeService(msgs), days=3).fetch_unread(limit=1)
    assert msgs.list_calls == [{"userId": "me", "q": "is:unread newer_than:3d", "maxResults": 1}]


def test_fetch_unread_no_limit_reads_all_pages():
    msgs = _fake(PAGES)
    mails = GmailSource(FakeService(msgs)).fetch_unread()
    assert [m.id for m in mails] == ["a", "b", "c", "d", "e"]
    assert len(msgs.list_calls) == 3


def test_fetch_unread_empty_inbox():
    msgs = FakeMessages({None: ([], None)}, {})
    assert GmailSource(FakeService(msgs)).fetch_unread(limit=5) == []


def test_noninteractive_does_not_open_auth_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("MAILBRIEF_NONINTERACTIVE", "1")

    def boom(_path):
        raise AssertionError("브라우저 인증 흐름을 열면 안 된다")

    monkeypatch.setattr(gmail, "_run_flow", boom)
    with pytest.raises(ValueError, match="재인증"):
        gmail.load_credentials(tmp_path / "credentials.json", tmp_path / "token.json")


def test_http_error_becomes_value_error_without_body(monkeypatch):
    import httplib2
    from googleapiclient.errors import HttpError

    class Boom:
        def execute(self, num_retries=0):
            raise HttpError(httplib2.Response({"status": 403}), b'{"secret": "x@example.com"}')

    class Msgs:
        def list(self, **_kw):
            return Boom()

    class Svc:
        def users(self):
            return self

        def messages(self):
            return Msgs()

    src = GmailSource()  # 생성만으로는 인증하지 않는다
    monkeypatch.setattr(src, "_get_service", lambda: Svc(), raising=False)
    with pytest.raises(ValueError, match="HTTP 403") as info:
        src.fetch_unread(5)
    assert "example.com" not in str(info.value)
