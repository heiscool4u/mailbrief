"""소스·백엔드·리포트가 공유하는 자료형."""

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Mail:
    """소스에서 읽어 온 메일 한 통. received_at은 ISO 8601 문자열."""

    id: str
    sender: str
    sender_name: str
    subject: str
    body: str
    received_at: str
    is_unread: bool


class Priority(Enum):
    """중요도 라벨."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


@dataclass(frozen=True)
class Result:
    """메일 한 통에 대한 분류·요약 결과. backend는 처리한 백엔드 이름."""

    mail_id: str
    priority: Priority
    summary: str
    reply_draft: str | None
    deadline: str | None
    backend: str
