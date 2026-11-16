"""분류·요약 백엔드 인터페이스."""

from typing import Protocol

from mailbrief.models import Mail, Result


class Backend(Protocol):
    """메일 한 통을 받아 중요도·요약·회신 초안·마감일을 돌려주는 백엔드."""

    name: str

    def analyze(self, mail: Mail) -> Result: ...
