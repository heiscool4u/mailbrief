"""Gmail(읽기 전용) 소스.

인증은 로컬 서버 OAuth, 스코프는 gmail.readonly 하나만 쓴다.
토큰·비밀값은 로그와 예외 메시지에 넣지 않는다.
"""

import base64
import os
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from mailbrief.models import Mail

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

_SETUP_GUIDE = (
    "OAuth 클라이언트 비밀 파일이 없다: {path}\n"
    "설정 방법: Google Cloud Console에서 프로젝트를 만들고 Gmail API를 사용 설정한 뒤, "
    "'API 및 서비스 > 사용자 인증 정보'에서 OAuth 클라이언트 ID(데스크톱 앱)를 만들어 "
    "JSON을 내려받아 credentials.json으로 저장한다. "
    "다른 위치에 두었다면 환경변수 GMAIL_CREDENTIALS로 경로를 지정한다."
)


RETRIES = 5  # 429·쿼터 초과(403 rateLimitExceeded)·5xx는 라이브러리가 지수 백오프로 재시도한다

# ---- 인증 ----

def _save_token(creds: Credentials, token_path: Path) -> None:
    """토큰을 0600 권한으로 저장한다."""
    fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)  # 기존 파일이 느슨한 권한이어도 내용을 쓰기 전에 조인다
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(creds.to_json())


def _run_flow(credentials_path: Path, scopes: list[str] = SCOPES,
              timeout: int | None = None) -> Credentials:
    if not credentials_path.is_file():
        raise FileNotFoundError(_SETUP_GUIDE.format(path=credentials_path))
    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
    return flow.run_local_server(port=0, timeout_seconds=timeout)


def connect(token_path: str | Path, scopes: list[str] = SCOPES,
            credentials_path: str | Path | None = None, timeout: int | None = None) -> Path:
    """브라우저 Google 로그인으로 새 토큰을 만든다(설정 화면 버튼·connect-send 명령).

    자동 실행 여부(MAILBRIEF_NONINTERACTIVE)와 상관없이 사용자가 직접 누른 경우에만 부른다.
    """
    cred_file = Path(credentials_path or os.environ.get("GMAIL_CREDENTIALS", "credentials.json"))
    try:
        creds = _run_flow(cred_file, scopes, timeout)
    except FileNotFoundError:
        raise
    except Exception:  # noqa: BLE001 - 시간 초과·창 닫음·거부. 서버 응답은 출력하지 않는다
        raise ValueError(
            "Google 로그인을 마치지 못했다(시간 초과·취소·거부). 다시 누른다.") from None
    _save_token(creds, Path(token_path))
    return Path(token_path)


def load_credentials(
    credentials_path: str | Path | None = None,
    token_path: str | Path | None = None,
    scopes: list[str] = SCOPES,
) -> Credentials:
    """저장된 토큰을 읽고, 만료됐으면 refresh, 없으면 OAuth 흐름을 연다.

    scopes는 답장 발송용 토큰(mailbrief.reply)만 다르게 넘긴다. 기본은 읽기 전용이다.
    """
    cred_file = Path(credentials_path or os.environ.get("GMAIL_CREDENTIALS", "credentials.json"))
    token_file = Path(token_path or os.environ.get("GMAIL_TOKEN", "token.json"))

    creds = None
    if token_file.is_file():
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # 원인 메시지는 서버 응답을 담을 수 있어 출력하지 않고 재인증한다.
    else:
        creds = None
    if creds is None:
        if os.environ.get("MAILBRIEF_NONINTERACTIVE"):
            # 자동 실행(launchd·cron)에서는 브라우저 인증 창을 열지 않고 끝낸다.
            raise ValueError(
                "Gmail 재인증이 필요하다. 터미널이나 앱에서 직접 한 번 실행해 로그인한다."
            )
        creds = _run_flow(cred_file, scopes)
    _save_token(creds, token_file)
    return creds


def build_service(creds: Credentials):
    """Gmail API 서비스 객체를 만든다."""
    from googleapiclient.discovery import build

    return build("gmail", "v1", credentials=creds, cache_discovery=False)


# ---- 파싱 (순수 함수) ----

def _decode_header_value(value: str) -> str:
    return str(make_header(decode_header(value)))


def _b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _part_charset(part: dict) -> str:
    msg = Message()
    for h in part.get("headers", []):
        if h.get("name", "").lower() == "content-type":
            msg["Content-Type"] = h.get("value", "")
    return msg.get_content_charset() or "utf-8"


def _part_text(part: dict) -> str:
    data = part.get("body", {}).get("data", "")
    try:
        return _b64url(data).decode(_part_charset(part), errors="replace")
    except LookupError:  # 알 수 없는 charset
        return _b64url(data).decode("utf-8", errors="replace")


def _find_text(part: dict, mime: str) -> str | None:
    """part 트리에서 mime 타입의 첫 본문을 찾는다. 첨부 파일은 건너뛴다."""
    if part.get("filename") or part.get("body", {}).get("attachmentId"):
        return None
    if part.get("mimeType") == mime and part.get("body", {}).get("data"):
        return _part_text(part)
    for child in part.get("parts", []):
        found = _find_text(child, mime)
        if found is not None:
            return found
    return None


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("br", "p", "div", "li", "tr"):
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.chunks.append(data)


def html_to_text(html: str) -> str:
    parser = _HTMLText()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.chunks).splitlines())
    return "\n".join(line for line in lines if line)


def _received_at(date_header: str | None, internal_ms: str | None) -> str:
    if date_header:
        try:
            return parsedate_to_datetime(date_header).isoformat()
        except (TypeError, ValueError):
            pass
    if internal_ms:
        return datetime.fromtimestamp(int(internal_ms) / 1000, tz=UTC).isoformat()
    return ""


def parse_message(raw: dict) -> Mail:
    """Gmail API의 format=full 메시지를 Mail로 변환한다."""
    payload = raw.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}

    name, address = parseaddr(headers.get("from", ""))
    plain = _find_text(payload, "text/plain")
    if plain is not None:
        body = plain.strip()
    else:
        html = _find_text(payload, "text/html")
        body = html_to_text(html) if html is not None else ""

    return Mail(
        id=raw["id"],
        sender=address,
        sender_name=_decode_header_value(name) if name else "",
        subject=_decode_header_value(headers.get("subject", "")),
        body=body,
        received_at=_received_at(headers.get("date"), raw.get("internalDate")),
        is_unread="UNREAD" in raw.get("labelIds", []),
    )


# ---- 조회 ----

class GmailSource:
    """읽지 않은 Gmail 메시지를 가져온다. service를 주입하면 인증을 건너뛴다."""

    def __init__(self, service=None, days: int | None = None) -> None:
        self._service = service
        self._query = "is:unread" if days is None else f"is:unread newer_than:{days}d"

    def _get_service(self):
        if self._service is None:
            self._service = build_service(load_credentials())
        return self._service

    def _list_ids(self, limit: int | None) -> list[str]:
        messages = self._get_service().users().messages()
        ids: list[str] = []
        page_token = None
        while limit is None or len(ids) < limit:
            kwargs = {"userId": "me", "q": self._query}
            if limit is not None:
                kwargs["maxResults"] = limit - len(ids)
            if page_token:
                kwargs["pageToken"] = page_token
            resp = messages.list(**kwargs).execute(num_retries=RETRIES)
            ids.extend(m["id"] for m in resp.get("messages", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids if limit is None else ids[:limit]

    def fetch_unread(self, limit: int | None = None, progress=None) -> list[Mail]:
        """progress(done, total)를 주면 메일 한 통을 받을 때마다 부른다(앱 로딩 화면용)."""
        from googleapiclient.errors import HttpError

        messages = self._get_service().users().messages()
        try:
            ids = self._list_ids(limit)
            mails = []
            for mid in ids:
                raw = messages.get(userId="me", id=mid, format="full").execute(num_retries=RETRIES)
                mails.append(parse_message(raw))
                if progress:
                    progress(len(mails), len(ids))
            return mails
        except HttpError as exc:
            # 응답 본문에는 계정 정보가 섞일 수 있어 상태 코드만 알린다.
            raise ValueError(
                f"Gmail API 오류(HTTP {exc.resp.status}). 잠시 뒤 다시 실행한다."
            ) from None
