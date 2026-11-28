"""정정 버튼이 달린 리포트를 내 컴퓨터(127.0.0.1)에서만 보여 주는 작은 서버."""

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from mailbrief import feedback, progress, reply, report
from mailbrief.agent import LOCAL_DEFAULT_URL, Agent, LocalLLM, RemoteLLM, ToolError
from mailbrief.categories import classify
from mailbrief.ics import make_ics
from mailbrief.settings import REMOTE, Settings
from mailbrief.settings import default_path as default_settings_path
from mailbrief.sources import gmail
from mailbrief.state import ARCHIVE, INBOX, MARKS, TRASH, State
from mailbrief.state import default_path as default_state_path

HOST = "127.0.0.1"
_MAX_BODY = 4096
_SEND_MAX_BODY = 15 * 1024 * 1024  # 본문 + 첨부 10MB(base64로 약 13.4MB)
_NONCE_TTL = 300  # 발송 확인 화면이 유효한 시간(초)
_NONCE_MAX = 5  # 첨부를 메모리에 들고 있으므로 확인 대기는 이 개수까지만
_LOGIN_TIMEOUT = 180  # 설정 화면 Google 로그인 대기(초)
_LOGIN_LOCK = threading.Lock()  # 로그인 창은 한 번에 하나만


class _Server(ThreadingHTTPServer):
    def __init__(self, port: int, out_dir: Path, feedback_path: Path,
                 state_path: Path | None = None, llm: LocalLLM | None = None,
                 settings_path: Path | None = None, keystore=None):
        super().__init__((HOST, port), _Handler)
        self.out_dir = out_dir
        self.feedback_path = feedback_path
        self.state_path = state_path or default_state_path()
        self.env_llm = llm  # 시작할 때 환경변수로 받은 로컬 LLM
        self.settings = Settings(settings_path or default_settings_path(), keystore)
        self.llm = self.make_llm()
        self.token = secrets.token_urlsafe(24)
        self.allowed_hosts = {f"{HOST}:{self.server_port}", f"localhost:{self.server_port}"}
        self.send_service_factory = reply.load_send_service  # 테스트는 가짜 Gmail로 바꾼다
        self.send_nonces: dict[str, dict] = {}
        self.send_lock = threading.Lock()  # nonce 소비와 발송을 한 번에 하나만


    def make_llm(self) -> LocalLLM | RemoteLLM | None:
        """설정대로 LLM을 만든다. 외부 API는 키가 있을 때만, 없으면 규칙 모드(None)."""
        provider = self.settings.data["provider"]
        if provider in REMOTE:
            key = self.settings.keystore.get(provider)
            return RemoteLLM(provider, self.settings.model(provider), key) if key else None
        model = self.settings.data["models"].get("local")
        if not model:
            return self.env_llm
        env = self.env_llm
        url = env.base_url if env else os.environ.get("LOCAL_LLM_URL") or LOCAL_DEFAULT_URL
        key = env.api_key if env else os.environ.get("LOCAL_LLM_API_KEY")
        return LocalLLM(url, model, key or None)


def make_server(port: int, out_dir: str | Path, feedback_path: Path,
                state_path: Path | None = None, llm: LocalLLM | None = None,
                settings_path: Path | None = None, keystore=None) -> _Server:
    return _Server(port, Path(out_dir), feedback_path, state_path, llm, settings_path, keystore)


def _predicted_priorities(context: dict) -> dict[str, str]:
    return {m["id"]: s["code"] for s in context["sections"] for m in s["items"]}


def _page(server: _Server) -> str | None:
    paths = report.sidecar_paths(server.out_dir)
    if not paths:
        return None
    context = report.load_sidecar(paths[-1])["context"]
    final = feedback.latest(feedback.load(server.feedback_path))
    for section in context["sections"]:
        for item in section["items"]:
            fixed = []
            if (item["id"], feedback.PRIORITY) in final:
                fixed.append(final[(item["id"], feedback.PRIORITY)]["corrected"])
            if (item["id"], feedback.DEADLINE) in final:
                fixed.append("마감 틀림")
            item["fixed"] = fixed
    context["feedback"] = {"token": server.token}
    return report.render_html(context)


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def _reply(self, code: int, body: str = "", headers: dict | None = None) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self) -> bool:
        # DNS 리바인딩 방어: 우리가 연 주소로 들어온 요청만 받는다.
        return self.headers.get("Host") in self.server.allowed_hosts

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._reply(403, "허용되지 않은 주소")
        path = urlsplit(self.path).path
        if path == "/app":
            return self._reply(200, report.render_app(self.server.token))
        if path == "/settings":
            return self._reply(200, report.render_settings(self.server.token))
        if path == "/loading":  # 앱 실행 직후 0→100% 화면. 끝나면 /app으로 간다
            return self._reply(200, report.render_loading())
        if path == "/progress":  # 단계 문구와 숫자만 담겨 있어 토큰 없이 읽는다(Host 검사는 위에서)
            return self._json(200, progress.read(self.server.out_dir))
        if path.startswith("/api/"):
            return self._api("GET", path)
        if path != "/":
            return self._reply(404, "없는 주소")
        try:
            page = _page(self.server)
        except ValueError as exc:
            return self._reply(500, f"오류: {exc}")
        if page is None:
            return self._reply(404, "리포트가 없다. 먼저 mailbrief run을 실행한다.")
        self._reply(200, page)

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._reply(403, "허용되지 않은 주소")
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self._api("POST", path)
        if path != "/feedback":
            return self._reply(404, "없는 주소")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._reply(400, "잘못된 요청")
        if not 0 < length <= _MAX_BODY:
            return self._reply(400, "잘못된 요청")
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        values = {k: v[0] for k, v in form.items() if v}
        if not hmac.compare_digest(values.get("token", ""), self.server.token):
            return self._reply(403, "토큰이 맞지 않다. 페이지를 새로 연다.")
        try:
            self._save(values.get("id", ""), values.get("action", ""))
        except ValueError as exc:
            return self._reply(400, f"정정하지 못했다: {exc}")
        self._reply(303, "", {"Location": "/#m-" + quote(values["id"])})

    def _save(self, mail_id: str, action: str) -> None:
        paths = report.sidecar_paths(self.server.out_dir)
        if not paths:
            raise ValueError("리포트가 없다")
        predicted = _predicted_priorities(report.load_sidecar(paths[-1])["context"])
        if mail_id not in predicted:
            raise ValueError("이 리포트에 없는 메일이다")
        if action == "DEADLINE":
            feedback.record(self.server.feedback_path, mail_id, feedback.DEADLINE)
        else:
            feedback.record(
                self.server.feedback_path, mail_id, feedback.PRIORITY, predicted[mail_id], action
            )

    # ---- 에이전트 화면 API --------------------------------------------------
    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _send(self, code: int, data: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self, limit: int = _MAX_BODY) -> dict:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ValueError("잘못된 요청") from None
        if not 0 < length <= limit:
            raise ValueError("잘못된 요청")
        data = json.loads(self.rfile.read(length).decode("utf-8", "replace"))
        if not isinstance(data, dict):
            raise ValueError("잘못된 요청")
        return data

    def _agent(self) -> tuple[Agent, dict]:
        paths = report.sidecar_paths(self.server.out_dir)
        if not paths:
            raise LookupError("리포트가 없다. 먼저 mailbrief run을 실행한다.")
        data = report.load_sidecar(paths[-1])
        items = [dict(i, category=classify(i)) for i in report.iter_items(data["context"])]
        agent = Agent(items, State(self.server.state_path), self.server.llm,
                      date.fromisoformat(data["date"]), self.server.settings.data["signature"])
        return agent, data

    def _api(self, method: str, path: str) -> None:
        token = self.headers.get("X-Mailbrief-Token", "")
        if not hmac.compare_digest(token, self.server.token):
            return self._json(403, {"error": "토큰이 맞지 않다. 페이지를 새로 연다."})
        try:
            if (method, path) in _SETTINGS_ROUTES:
                body = self._read_json() if method == "POST" else {}
                return _SETTINGS_ROUTES[(method, path)](self, body)
            agent, data = self._agent()
            limit = (_SEND_MAX_BODY if path == "/api/send/prepare"
                     else 40_000 if path.startswith(("/api/send/", "/api/compose/"))
                     else _MAX_BODY)
            body = self._read_json(limit) if method == "POST" else {}
            handler = _ROUTES.get((method, path))
            if handler is None:
                return self._json(404, {"error": "없는 주소"})
            return handler(self, agent, data, body)
        except LookupError as exc:
            return self._json(404, {"error": str(exc)})
        except (ToolError, ValueError, KeyError, TypeError, OSError) as exc:
            return self._json(400, {"error": str(exc)[:200]})

    def _api_mails(self, agent: Agent, data: dict, body: dict) -> None:
        views = [agent.view(i) for i in agent.items.values()]
        tabs = [{"key": "all", "label": "전체", "count": sum(v["folder"] == INBOX for v in views)}]
        for name in dict.fromkeys(v["category"] for v in views):
            count = sum(v["folder"] == INBOX and v["category"] == name for v in views)
            tabs.append({"key": "cat:" + name, "label": name, "count": count})
        for mark, label in (("star", "⭐ 별표"), ("important", "🏷 중요")):
            tabs.append({"key": "mark:" + mark, "label": label,
                         "count": sum(mark in v["marks"] and v["folder"] != TRASH for v in views)})
        custom = sorted({v["folder"] for v in views} - {INBOX, ARCHIVE, TRASH})
        folders = [(ARCHIVE, "보관함")] + [(f, "📁 " + f) for f in custom] + [(TRASH, "휴지통")]
        for folder, label in folders:
            tabs.append({"key": "folder:" + folder, "label": label,
                         "count": sum(v["folder"] == folder for v in views)})
        llm = self.server.llm
        self._json(200, {
            "date": data["date"], "source": data["context"].get("source_label"),
            "badge": {"local_only": llm is None or llm.local, "model": llm.model if llm else None,
                      "provider": self.server.settings.data["provider"]},
            "tabs": tabs, "mails": views, "folders": custom, "briefing": agent.briefing(),
            "briefing_text": agent.briefing_text(),
        })

    def _api_mail(self, agent: Agent, data: dict, body: dict) -> None:
        mail_id = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
        detail = agent.get_mail(mail_id)
        detail["draft"] = agent.items[mail_id].get("draft")
        detail["chips"] = agent.chips(mail_id)
        self._json(200, detail)

    def _api_chat(self, agent: Agent, data: dict, body: dict) -> None:
        message = body.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("메시지가 비었다")
        self._json(200, agent.run(message, body.get("selected_id")))

    def _api_tool(self, agent: Agent, data: dict, body: dict) -> None:
        """제안 칩 전용. 메일 한 통만 다룬다(일괄 처리 없음)."""
        tool, mail_id = body.get("tool"), body.get("id")
        agent.get_mail(mail_id)
        if tool == "summary":
            message = "이 메일 요약해줘"
        elif tool == "draft":
            message = "이 메일 답장 초안 써줘"
        elif tool == "ics":
            message = "이 메일 일정 추가해줘"
        elif tool == "archive":
            message = "이 메일 보관해줘"
        elif tool == "trash":
            message = "이 메일 휴지통으로 옮겨줘"
        elif tool == "restore":
            message = "이 메일 받은편지함으로 꺼내줘"
        else:
            raise ValueError("모르는 도구")
        self._json(200, agent.run(message, mail_id) | {"echo": message})

    def _api_undo(self, agent: Agent, data: dict, body: dict) -> None:
        action_id = body.get("action_id")
        if action_id is not None and not isinstance(action_id, str):
            raise ValueError("잘못된 action_id")
        self._json(200, agent.undo(action_id))

    def _api_ics(self, agent: Agent, data: dict, body: dict) -> None:
        item = agent.items.get(body.get("id"))
        if item is None:
            raise ValueError("이 리포트에 없는 메일이다")
        text = make_ics(item)
        self._send(200, text.encode("utf-8"), "text/calendar; charset=utf-8",
                   {"Content-Disposition": 'attachment; filename="mailbrief.ics"'})

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - 기록에 메일 id를 남기지 않는다
        return


def _api_mark(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """메일 줄의 별표·중요·읽음 버튼. 사용자가 직접 누른 것이라 에이전트를 거치지 않는다."""
    mark, on = body.get("mark"), body.get("on")
    if mark not in MARKS or not isinstance(on, bool):
        raise ValueError("잘못된 표시 요청")
    marks = agent.state.set_mark(body.get("id"), mark, on, set(agent.items))
    self._json(200, {"id": body["id"], "marks": marks})


def _api_move(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """메일 줄의 보관·이동·삭제 버튼. 한 통씩, 되돌릴 수 있게 기록한다."""
    folder = body.get("folder")
    if not isinstance(folder, str) or not isinstance(body.get("id"), str):
        raise ValueError("잘못된 이동 요청")
    action = agent.state.move([body["id"]], folder.strip(), set(agent.items))
    self._json(200, {"action_id": action["action_id"], "moves": action["moves"]})


def _gmail_token() -> Path:
    """gmail.py와 같은 규칙으로 찾은 Google 연결 토큰 파일."""
    return Path(os.environ.get("GMAIL_TOKEN", "token.json"))


def _settings_view(self: _Handler) -> dict:
    view = self.server.settings.public()
    if not self.server.settings.data["models"].get("local"):
        view["models"]["local"] = self.server.env_llm.model if self.server.env_llm else ""
    token = _gmail_token()
    view["google"] = {"connected": token.is_file(), "file": token.name}
    send_token = reply.send_token_path()
    view["google_send"] = {"connected": send_token.is_file(), "file": send_token.name}
    llm = self.server.llm
    view["active"] = {"model": llm.model if llm else None, "local": llm is None or llm.local}
    return view


def _api_settings_get(self: _Handler, body: dict) -> None:
    self._json(200, _settings_view(self))


def _api_settings_save(self: _Handler, body: dict) -> None:
    self.server.settings.update(body)
    self.server.llm = self.server.make_llm()
    self._json(200, _settings_view(self))


def _api_settings_test(self: _Handler, body: dict) -> None:
    """지금 설정된 AI에 짧은 문장 하나를 보내 연결을 확인한다."""
    llm = self.server.llm
    if llm is None:
        raise ValueError("연결된 AI가 없다(규칙 모드). 모델이나 API 키를 확인한다.")
    start = time.monotonic()
    try:
        reply = llm.chat([{"role": "user", "content": "연결 확인입니다. OK라고만 답하세요."}], 20)
    except Exception as exc:  # noqa: BLE001 - 원인을 짧게 보여 준다
        if getattr(exc, "code", None) == 401:
            msg = ("연결 실패: AI 서버가 API 키를 요구한다(HTTP 401). "
                   "LOCAL_LLM_API_KEY 환경 변수에 키를 넣고 서버를 다시 띄운다.")
            raise ValueError(msg) from None
        raise ValueError(f"연결 실패: {type(exc).__name__} {str(exc)[:80]}") from None
    self._json(200, {"ok": True, "reply": (reply or "")[:40], "model": llm.model,
                     "seconds": round(time.monotonic() - start, 1)})


def _token_for(kind) -> tuple[Path, list[str]]:
    if kind == "read":
        return _gmail_token(), gmail.SCOPES
    if kind == "send":
        return reply.send_token_path(), reply.SEND_SCOPES
    raise ValueError("연결 종류는 read 또는 send")


def _api_google_connect(self: _Handler, body: dict) -> None:
    """설정 화면 버튼: 브라우저에 Google 로그인 창을 열고, 허용하면 토큰을 저장한다."""
    token, scopes = _token_for(body.get("kind"))
    if not _LOGIN_LOCK.acquire(blocking=False):
        raise ValueError("이미 Google 로그인 창이 열려 있다. 브라우저를 확인한다.")
    try:
        gmail.connect(token, scopes, timeout=_LOGIN_TIMEOUT)
    except FileNotFoundError:
        raise ValueError("credentials.json(OAuth 클라이언트 파일)이 없다. "
                         "README '내 Gmail에 연결하기'를 따라 먼저 만든다.") from None
    finally:
        _LOGIN_LOCK.release()
    self._json(200, _settings_view(self))


def _api_google_disconnect(self: _Handler, body: dict) -> None:
    """Google 연결 토큰(read: 읽기, send: 답장 발송)을 지운다."""
    token, _ = _token_for(body.get("kind", "read"))
    if token.is_file():
        try:
            data = json.loads(token.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        if not isinstance(data, dict) or "refresh_token" not in data and "token" not in data:
            raise ValueError("Google 토큰 파일이 아니라서 지우지 않았다")
        token.unlink()
    self._json(200, _settings_view(self))


# ---- 답장 제안·발송 -------------------------------------------------------------
# 흐름: 초안(/api/reply/draft) → 화면에서 적용·수정 → 보내기·확인 → /api/send/prepare가
# 실제로 나갈 받는 사람·제목·본문과 nonce를 돌려줌 → 다시확인 → /api/send/commit.
# commit은 prepare 때 확인한 본문과 한 글자라도 다르면 보내지 않는다.

def _gmail_call(fn, *args):
    """Gmail API 오류는 상태 코드만 알린다(응답 본문에 계정 정보가 섞일 수 있다)."""
    from googleapiclient.errors import HttpError

    try:
        return fn(*args)
    except HttpError as exc:
        raise ValueError(f"Gmail API 오류(HTTP {exc.resp.status})") from None
    except (LookupError, ValueError):
        raise
    except Exception as exc:  # noqa: BLE001 - 네트워크·인증 오류는 종류 이름만 알린다
        raise ValueError(f"Gmail 연결 오류({type(exc).__name__})") from None


def _digest(mail_id: str, headers: dict, text: str, attachments: list[dict] = ()) -> str:
    parts = [mail_id or "", headers["to"], headers.get("cc") or "", headers["subject"], text]
    parts += [a["name"] + ":" + hashlib.sha256(a["data"]).hexdigest() for a in attachments]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _llm_draft(self: _Handler, agent: Agent, item: dict, examples: list[str]) -> tuple[str, str]:
    llm = self.server.llm
    if llm is not None:
        try:
            text = llm.chat(reply.draft_messages(item, examples), max_tokens=600).strip()
            if text:
                return reply.with_signature(text, agent.signature), "llm"
        except Exception:  # noqa: BLE001 - AI가 실패하면 기본 문장으로 대신한다
            pass
    return agent.draft_reply(item["id"])["draft"], "rules"


def _api_reply_draft(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """답장 초안을 만든다. Gmail 메일이고 발송 연결이 있으면 받는 사람·문체 예시를 붙인다.

    manual=true(답장 쓰기)면 AI를 부르지 않고 서명만 넣은 빈 답장을 돌려준다.
    """
    mail_id, manual = body.get("id"), body.get("manual") is True
    item = agent._item(mail_id)
    headers, examples, note = None, [], ""
    if reply.is_gmail_item(mail_id, data["context"].get("source_label")):
        try:
            service = self.server.send_service_factory()
            headers = _gmail_call(reply.original_headers, service, mail_id)
            llm = self.server.llm
            if not manual and llm is not None and llm.local:  # 보낸 메일은 밖 AI에 넘기지 않음
                examples = _gmail_call(reply.sent_examples, service, headers["to"])
        except (LookupError, ValueError) as exc:
            note = str(exc)[:200]
    else:
        note = "합성 데이터라 보낼 수 없다. 초안만 만든다."
    if manual:
        draft, mode = (f"\n\n{agent.signature}" if agent.signature else ""), "manual"
    else:
        draft, mode = _llm_draft(self, agent, item, examples)
    enabled = self.server.settings.data["send_enabled"]
    sent = mail_id in reply.load_sent(reply.sent_path(self.server.state_path))
    self._json(200, {"id": mail_id, "draft": draft, "mode": mode, "examples": len(examples),
                     "to": headers and headers["to"], "subject": headers and headers["subject"],
                     "send_enabled": enabled, "sent": sent,
                     "reply_to_differs": bool(headers and headers["reply_to_differs"]),
                     "can_send": bool(headers) and enabled and not sent, "note": note})


def _compose(self: _Handler, agent: Agent, data: dict, body: dict) -> tuple[str | None, dict]:
    """발송할 헤더를 만든다. id가 있으면 그 메일에 대한 답장, 없으면 새 메일.

    답장의 스레드·인용 헤더는 원본 Gmail에서 가져오고, 받는 사람·참조·제목은 사용자가
    작성 창에서 고친 값을 검사해 쓴다(보내지 않은 값은 원본 그대로).
    """
    mail_id = body.get("id")
    if mail_id is None:
        headers = {"to": "", "subject": "", "thread_id": None, "reply_to_differs": False}
    else:
        agent._item(mail_id)
        if not reply.is_gmail_item(mail_id, data["context"].get("source_label")):
            raise ValueError("Gmail에서 읽은 메일에만 답장을 보낼 수 있다")
        if mail_id in reply.load_sent(reply.sent_path(self.server.state_path)):
            raise ValueError("이미 답장을 보냈거나 보낸 결과를 확인하지 못한 메일이다")
        headers = _gmail_call(reply.original_headers, self.server.send_service_factory(), mail_id)
    original_to = headers["to"]
    if body.get("to") is not None or mail_id is None:
        headers["to"] = reply.parse_recipients(body.get("to") or "")
    headers["cc"] = reply.parse_recipients(body.get("cc") or "", "참조", required=False)
    if body.get("subject") is not None or mail_id is None:
        subject = reply._one_line(str(body.get("subject") or ""))[:200]
        headers["subject"] = subject or "(제목 없음)"
    headers["to_changed"] = bool(mail_id) and headers["to"] != original_to
    return mail_id, headers


def _api_send_prepare(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """다시확인 화면에 보여 줄 실제 발송 내용과 1회용 nonce를 만든다."""
    if not self.server.settings.data["send_enabled"]:
        raise ValueError("설정에서 '답장 바로 보내기'를 켜야 보낼 수 있다")
    if not isinstance(body.get("body"), str):
        raise ValueError("본문이 없다")
    mail_id, headers = _compose(self, agent, data, body)
    attachments = reply.clean_attachments(body.get("attachments"))
    # 실제로 보낼 MIME을 여기서 한 번 만들어 본다.
    # 첨부 이름 같은 문제가 'sending' 기록 전에 걸러진다.
    reply.build_message(headers, body["body"], attachments).as_bytes()
    text = reply.build_message(headers, body["body"]).get_content().strip()
    try:
        sender = _gmail_call(reply.account_address, self.server.send_service_factory())
    except (LookupError, ValueError):
        sender = ""
    nonce = secrets.token_urlsafe(18)
    now = time.monotonic()
    with self.server.send_lock:
        nonces = self.server.send_nonces
        for key in [k for k, v in nonces.items() if v["expires"] < now]:
            del nonces[key]
        while len(nonces) >= _NONCE_MAX:  # 가장 오래된 것부터 버린다(dict는 넣은 순서)
            del nonces[next(iter(nonces))]
        nonces[nonce] = {"id": mail_id, "headers": headers, "text": text,
                         "attachments": attachments, "expires": now + _NONCE_TTL,
                         "digest": _digest(mail_id, headers, text, attachments)}
    warnings = []
    if headers["reply_to_differs"] and not headers["to_changed"]:
        warnings.append(f"보낸 사람({headers['from']})과 답장 받을 주소가 다릅니다. "
                        "맞는지 확인하세요.")
    if headers["to_changed"]:
        warnings.append("받는 사람을 원래 메일과 다르게 고쳤습니다. 맞는지 확인하세요.")
    self._json(200, {"nonce": nonce, "from": sender, "to": headers["to"], "cc": headers["cc"],
                     "subject": headers["subject"], "body": text,
                     "attachments": [{"name": a["name"], "size": len(a["data"])}
                                     for a in attachments],
                     "expires_in": _NONCE_TTL, "warning": " ".join(warnings)})


def _api_send_commit(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """다시확인 뒤 실제 발송. nonce는 한 번만 쓰인다.

    보낼 내용은 prepare 때 서버에 맡겨 둔 것을 쓴다. 화면이 본문을 함께 보내면
    맡겨 둔 것과 한 글자라도 다를 때 보내지 않는다.
    """
    nonce, text = body.get("nonce"), body.get("body")
    if not isinstance(nonce, str) or (text is not None and not isinstance(text, str)):
        raise ValueError("잘못된 발송 요청")
    if not self.server.settings.data["send_enabled"]:
        raise ValueError("설정에서 '답장 바로 보내기'가 꺼져 있다")
    with self.server.send_lock:
        entry = self.server.send_nonces.pop(nonce, None)
        if entry is None or entry["expires"] < time.monotonic():
            raise ValueError("확인 시간이 지났거나 이미 처리한 요청이다. 다시 보내기를 누른다.")
        mail_id, headers, attachments = entry["id"], entry["headers"], entry["attachments"]
        if text is not None:
            text = text.replace("\r\n", "\n").strip()
            again = _digest(mail_id, headers, text, attachments)
            if not hmac.compare_digest(entry["digest"], again):
                raise ValueError("확인한 내용과 본문이 다르다. 다시 보내기를 누른다.")
        path = reply.sent_path(self.server.state_path)
        if mail_id is not None:
            if mail_id in reply.load_sent(path):
                raise ValueError("이미 답장을 보냈거나 보낸 결과를 확인하지 못한 메일이다")
            # 보내기 전에 먼저 적어 둔다. 응답이 끊겨 결과를 모르면 이 기록이 남아 재발송을 막는다.
            reply.record_sent(path, mail_id, "sending")
        try:
            sent_id = _gmail_call(reply.send, self.server.send_service_factory(), headers,
                                  entry["text"], attachments)
        except ValueError as exc:
            raise ValueError(f"{exc}. 실제로 나갔는지 알 수 없어 다시 보내지 않는다. "
                             "Gmail 보낸편지함을 확인한다.") from None
        if mail_id is not None:
            reply.record_sent(path, mail_id)
    self._json(200, {"sent": True, "id": mail_id, "to": headers["to"], "message_id": sent_id})


def _api_compose_revise(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """작성 창의 'AI 수정': 쓰고 있는 본문을 요청대로 고쳐 돌려준다(보내지는 않는다)."""
    llm = self.server.llm
    if llm is None:
        raise ValueError("AI가 연결되어 있지 않다. 설정에서 AI 연결을 확인한다.")
    draft, request = body.get("body"), body.get("request") or ""
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("고칠 본문이 없다. 먼저 내용을 쓴다.")
    if len(draft) > reply.BODY_LIMIT or not isinstance(request, str):
        raise ValueError("본문이 너무 길거나 요청 형식이 아니다")
    item = agent._item(body["id"]) if body.get("id") is not None else None
    messages = reply.revise_messages(draft, request.strip()[:reply.REVISE_LIMIT], item)
    try:
        text = llm.chat(messages, max_tokens=900).strip()
    except Exception:  # noqa: BLE001 - AI 오류의 자세한 내용은 화면에 넘기지 않는다
        raise ValueError("AI 응답을 받지 못했다. 잠시 뒤 다시 시도한다.") from None
    if not text:
        raise ValueError("AI가 빈 답을 돌려줬다. 다시 시도한다.")
    self._json(200, {"body": text[:reply.BODY_LIMIT]})


def _api_send_account(self: _Handler, agent: Agent, data: dict, body: dict) -> None:
    """작성 창 머리에 보여 줄 보내는 사람과 발송 가능 여부."""
    enabled = self.server.settings.data["send_enabled"]
    try:
        sender, note = _gmail_call(reply.account_address, self.server.send_service_factory()), ""
    except (LookupError, ValueError) as exc:
        sender, note = "", str(exc)[:200]
    self._json(200, {"from": sender, "send_enabled": enabled, "can_send": bool(sender) and enabled,
                     "note": note})


_SETTINGS_ROUTES = {
    ("GET", "/api/settings"): _api_settings_get,
    ("POST", "/api/settings"): _api_settings_save,
    ("POST", "/api/settings/test"): _api_settings_test,
    ("POST", "/api/google/disconnect"): _api_google_disconnect,
    ("POST", "/api/google/connect"): _api_google_connect,
}

_ROUTES = {
    ("GET", "/api/mails"): _Handler._api_mails,
    ("GET", "/api/mail"): _Handler._api_mail,
    ("POST", "/api/chat"): _Handler._api_chat,
    ("POST", "/api/tool"): _Handler._api_tool,
    ("POST", "/api/undo"): _Handler._api_undo,
    ("POST", "/api/ics"): _Handler._api_ics,
    ("POST", "/api/mark"): _api_mark,
    ("POST", "/api/move"): _api_move,
    ("POST", "/api/reply/draft"): _api_reply_draft,
    ("POST", "/api/send/prepare"): _api_send_prepare,
    ("POST", "/api/send/commit"): _api_send_commit,
    ("GET", "/api/send/account"): _api_send_account,
    ("POST", "/api/compose/revise"): _api_compose_revise,
}
