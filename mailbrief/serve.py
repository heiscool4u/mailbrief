"""정정 버튼이 달린 리포트를 내 컴퓨터(127.0.0.1)에서만 보여 주는 작은 서버."""

import hmac
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from mailbrief import feedback, report

HOST = "127.0.0.1"
_MAX_BODY = 4096


class _Server(ThreadingHTTPServer):
    def __init__(self, port: int, out_dir: Path, feedback_path: Path):
        super().__init__((HOST, port), _Handler)
        self.out_dir = out_dir
        self.feedback_path = feedback_path
        self.token = secrets.token_urlsafe(24)
        self.allowed_hosts = {f"{HOST}:{self.server_port}", f"localhost:{self.server_port}"}


def make_server(port: int, out_dir: str | Path, feedback_path: Path) -> _Server:
    return _Server(port, Path(out_dir), feedback_path)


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
        if urlsplit(self.path).path != "/":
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
        if urlsplit(self.path).path != "/feedback":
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

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - 기록에 메일 id를 남기지 않는다
        return
