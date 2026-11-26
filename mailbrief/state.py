"""에이전트 화면의 가상 폴더와 행동 기록. Gmail은 바꾸지 않는다.

파일에는 메일 id·폴더 이름·시각만 남긴다. 제목·본문·보낸이는 저장하지 않는다.
"""

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

INBOX = "inbox"
ARCHIVE = "archive"
TRASH = "trash"
MARKS = ("star", "important", "read")
HISTORY_LIMIT = 50
_FOLDER = re.compile(r"^[\w가-힣·\- ]{1,30}$")


def default_path() -> Path:
    """상태 파일 경로. MAILBRIEF_STATE 환경변수가 있으면 그것을 쓴다."""
    env = os.environ.get("MAILBRIEF_STATE")
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "mailbrief" / "app_state.json"


class State:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.folders: dict[str, str] = {}
        self.history: list[dict] = []
        self.marks: dict[str, list[str]] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            folders, history = data["folders"], data["history"]
            marks = data.get("marks", {})
            if not all(isinstance(x, t) for x, t in
                       ((folders, dict), (history, list), (marks, dict))):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"상태 파일을 읽을 수 없다: {self.path}") from None
        self.folders = {str(k): str(v) for k, v in folders.items()}
        self.history = history
        self.marks = {str(k): [m for m in v if m in MARKS] for k, v in marks.items()}

    def folder_of(self, mail_id: str) -> str:
        return self.folders.get(mail_id, INBOX)

    def marks_of(self, mail_id: str) -> list[str]:
        return list(self.marks.get(mail_id, []))

    def set_mark(self, mail_id: str, mark: str, on: bool, known: set[str]) -> list[str]:
        """별표·중요·읽음 표시를 켜거나 끈다. 바뀐 뒤의 표시 목록을 돌려준다."""
        if mark not in MARKS:
            raise ValueError("모르는 표시")
        if mail_id not in known:
            raise ValueError("모르는 메일 id")
        current = [m for m in self.marks_of(mail_id) if m != mark] + ([mark] if on else [])
        if current:
            self.marks[mail_id] = current
        else:
            self.marks.pop(mail_id, None)
        self.save()
        return current

    def move(self, ids: list[str], folder: str, known: set[str]) -> dict:
        """ids를 folder로 옮기고 행동 기록을 돌려준다. known에 없는 id는 거부한다."""
        if not _FOLDER.match(folder):
            raise ValueError("폴더 이름이 올바르지 않다")
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise ValueError(f"모르는 메일 id: {unknown[:3]}")
        moves = [
            {"id": i, "from": self.folder_of(i), "to": folder}
            for i in dict.fromkeys(ids)
            if self.folder_of(i) != folder
        ]
        if not moves:
            return {"action_id": None, "moves": []}
        for m in moves:
            self._set(m["id"], m["to"])
        action = {
            "action_id": secrets.token_hex(6),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "moves": moves,
        }
        self.history = (self.history + [action])[-HISTORY_LIMIT:]
        self.save()
        return action

    def undo(self, action_id: str | None = None) -> dict | None:
        """가장 최근(또는 지정한) 행동을 되돌린다. 되돌릴 것이 없으면 None."""
        for index in range(len(self.history) - 1, -1, -1):
            action = self.history[index]
            if action_id is None or action["action_id"] == action_id:
                for m in action["moves"]:
                    self._set(m["id"], m["from"])
                del self.history[index]
                self.save()
                return action
        return None

    def _set(self, mail_id: str, folder: str) -> None:
        if folder == INBOX:
            self.folders.pop(mail_id, None)
        else:
            self.folders[mail_id] = folder

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        data = json.dumps(
            {"version": 1, "folders": self.folders, "history": self.history, "marks": self.marks},
            ensure_ascii=False,
        )
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, data.encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, self.path)
