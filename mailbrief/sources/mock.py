"""JSON 파일에서 메일을 읽는 mock 소스."""

import json
from pathlib import Path

from mailbrief.models import Mail

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "samples" / "mails.json"

_FIELDS: dict[str, type] = {
    "id": str,
    "sender": str,
    "sender_name": str,
    "subject": str,
    "body": str,
    "received_at": str,
    "is_unread": bool,
}


def _to_mail(item: object, index: int) -> Mail:
    if not isinstance(item, dict):
        raise ValueError(f"{index}번째 항목이 객체가 아니다")
    label = f"id={item['id']!r}" if isinstance(item.get("id"), str) else f"{index}번째 항목"
    for name, kind in _FIELDS.items():
        if name not in item:
            raise ValueError(f"{label}: 필드 '{name}' 누락")
        if not isinstance(item[name], kind):
            raise ValueError(
                f"{label}: 필드 '{name}'의 타입이 {kind.__name__}이 아니다"
                f" ({type(item[name]).__name__})"
            )
    return Mail(**{name: item[name] for name in _FIELDS})


class MockSource:
    """mails.json 형식(Mail 필드를 가진 객체의 배열)을 읽는다."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_PATH

    def fetch_unread(self, limit: int | None = None, progress=None) -> list[Mail]:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"{self.path.name}: 최상위가 배열이 아니다")
        mails = [_to_mail(item, i) for i, item in enumerate(data)]
        unread = [m for m in mails if m.is_unread]
        unread = unread if limit is None else unread[:limit]
        if progress:
            progress(len(unread), len(unread))
        return unread
