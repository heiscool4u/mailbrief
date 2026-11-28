"""메일 소스 인터페이스."""

from collections.abc import Callable
from typing import Protocol

from mailbrief.models import Mail


class MailSource(Protocol):
    """읽지 않은 메일을 돌려주는 소스."""

    def fetch_unread(self, limit: int | None = None,
                     progress: Callable[[int, int], None] | None = None) -> list[Mail]: ...
