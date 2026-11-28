"""분류 결과를 아침 요약 리포트(md, html)로 렌더링한다."""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from jinja2 import Environment, PackageLoader

from mailbrief.models import Mail, Priority, Result

_RANK = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2}
_LABEL = {Priority.HIGH: "높음", Priority.MEDIUM: "보통", Priority.LOW: "낮음"}
_MD_SPECIAL = re.compile(r"([\\|<`])")
BODY_LIMIT = 2000


def _parse_time(value: str) -> datetime:
    """수신 시각 문자열을 비교 가능한 aware datetime으로 바꾼다. 해석 못 하면 맨 뒤."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _display_time(value: str) -> str:
    try:
        return datetime.fromisoformat(value).isoformat(" ", "minutes")
    except ValueError:
        return value


def _sort_key(pair: tuple[Mail, Result]) -> tuple:
    mail, result = pair
    return (
        _RANK[result.priority],
        result.deadline is None,
        result.deadline or "",
        _parse_time(mail.received_at),
    )


def _escape(text: str) -> str:
    return _MD_SPECIAL.sub(r"\\\1", text)


def md_line(text: str) -> str:
    """md 구조를 깨는 줄바꿈·`|`·`<` 등을 정리해 한 줄 텍스트로 만든다."""
    return _escape(" ".join(text.split()))


def md_quote(text: str) -> str:
    """여러 줄 텍스트를 인용 블록으로 만든다. 줄 구조는 유지하고 `<`만 막는다."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")
    return "\n".join(f"> {_escape(line)}".rstrip() for line in lines)


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("mailbrief", "templates"),
        autoescape=lambda name: bool(name) and name.endswith(".html.j2"),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["md_line"] = md_line
    env.filters["md_quote"] = md_quote
    return env


def _item(mail: Mail, result: Result) -> dict:
    return {
        "id": mail.id,
        "subject": mail.subject,
        "sender": f"{mail.sender_name} <{mail.sender}>",
        "received": _display_time(mail.received_at),
        "summary": result.summary,
        "deadline": result.deadline,
        "draft": result.reply_draft,
        "priority": result.priority.value,
        "body": mail.body[:BODY_LIMIT],
    }


def render_reports(
    pairs: list[tuple[Mail, Result]],
    out_dir: str | Path,
    report_date: date,
    source_label: str,
    backend_label: str,
) -> tuple[Path, Path]:
    """report_YYYY-MM-DD.md/.html을 out_dir에 쓰고 두 경로를 돌려준다.

    같은 이름의 .json(사이드카)도 쓴다. serve가 정정 버튼 화면을 그릴 때 읽는다.
    """
    for mail, result in pairs:
        if mail.id != result.mail_id:
            raise ValueError(f"메일과 결과가 짝이 아니다: {mail.id!r} / {result.mail_id!r}")
    ordered = sorted(pairs, key=_sort_key)
    sections = [
        {
            "label": _LABEL[p],
            "code": p.value,
            "items": [_item(m, r) for m, r in ordered if r.priority is p],
        }
        for p in (Priority.HIGH, Priority.MEDIUM, Priority.LOW)
    ]
    context = {
        "title": f"아침 메일 브리핑 — {report_date.isoformat()}",
        "unread": sum(1 for mail, _ in pairs if mail.is_unread),
        "total": len(pairs),
        "sections": sections,
        "urgent": sections[0]["items"],
        "source_label": source_label,
        "backend_label": backend_label,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    env = _env()
    paths = []
    for ext in ("md", "html"):
        path = out / f"report_{report_date.isoformat()}.{ext}"
        text = env.get_template(f"report.{ext}.j2").render(context)
        path.write_text(text, encoding="utf-8", newline="\n")
        paths.append(path)
    sidecar = out / f"report_{report_date.isoformat()}.json"
    sidecar.write_text(
        json.dumps({"date": report_date.isoformat(), "context": context}, ensure_ascii=False),
        encoding="utf-8",
        newline="\n",
    )
    return paths[0], paths[1]


def sidecar_paths(out_dir: str | Path) -> list[Path]:
    """out_dir의 사이드카 json을 날짜 순으로 돌려준다."""
    return sorted(Path(out_dir).glob("report_*.json"))


def load_sidecar(path: Path) -> dict:
    """사이드카를 읽어 {"date", "context"}를 돌려준다."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["context"]["sections"]
        date.fromisoformat(data["date"])
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"리포트 사이드카를 읽을 수 없다: {path}") from None
    return data


def render_html(context: dict) -> str:
    """사이드카의 context로 html 리포트를 다시 그린다(정정 버튼 포함 여부는 context에 달렸다)."""
    return _env().get_template("report.html.j2").render(context)


def render_app(token: str) -> str:
    """에이전트 화면(빈 껍데기). 데이터는 화면이 /api로 받아 온다."""
    return _env().get_template("app.html.j2").render(token=token)


def render_settings(token: str) -> str:
    """환경설정 화면(빈 껍데기). 값은 화면이 /api/settings로 받아 온다."""
    return _env().get_template("settings.html.j2").render(token=token)


def render_loading() -> str:
    """앱 실행 직후 로딩 화면(진행률은 /progress를 읽는다)."""
    return _env().get_template("loading.html.j2").render()


def iter_items(context: dict) -> list[dict]:
    """사이드카의 메일 항목을 평평한 목록으로 돌려준다.

    예전 사이드카(priority·body 없음)는 섹션 코드와 빈 본문으로 채운다. 원본은 바꾸지 않는다.
    """
    items = []
    for section in context["sections"]:
        for item in section["items"]:
            items.append({"priority": section["code"], "body": "", **item})
    return items
