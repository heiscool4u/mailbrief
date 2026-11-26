"""정정 버튼이 달린 리포트를 내 컴퓨터(127.0.0.1)에서만 보여 주는 작은 서버."""

import hmac
import json
import os
import secrets
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from mailbrief import feedback, report
from mailbrief.agent import LOCAL_DEFAULT_URL, Agent, LocalLLM, RemoteLLM, ToolError
from mailbrief.categories import classify
from mailbrief.ics import make_ics
from mailbrief.settings import REMOTE, Settings
from mailbrief.settings import default_path as default_settings_path
from mailbrief.state import ARCHIVE, INBOX, MARKS, TRASH, State
from mailbrief.state import default_path as default_state_path

HOST = "127.0.0.1"
_MAX_BODY = 4096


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

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ValueError("잘못된 요청") from None
        if not 0 < length <= _MAX_BODY:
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
            body = self._read_json() if method == "POST" else {}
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
    except Exception as exc:  # noqa: BLE001 - 원인을 짧게 보여 주고 끝낸다
        raise ValueError(f"연결 실패: {type(exc).__name__} {str(exc)[:80]}") from None
    self._json(200, {"ok": True, "reply": (reply or "")[:40], "model": llm.model,
                     "seconds": round(time.monotonic() - start, 1)})


def _api_google_disconnect(self: _Handler, body: dict) -> None:
    """Google 연결 토큰을 지운다. 다시 연결하려면 mailbrief run --source gmail."""
    token = _gmail_token()
    if token.is_file():
        try:
            data = json.loads(token.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        if not isinstance(data, dict) or "refresh_token" not in data and "token" not in data:
            raise ValueError("Google 토큰 파일이 아니라서 지우지 않았다")
        token.unlink()
    self._json(200, _settings_view(self))


_SETTINGS_ROUTES = {
    ("GET", "/api/settings"): _api_settings_get,
    ("POST", "/api/settings"): _api_settings_save,
    ("POST", "/api/settings/test"): _api_settings_test,
    ("POST", "/api/google/disconnect"): _api_google_disconnect,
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
}
