"""run 진행률 기록. 앱의 로딩 화면(/loading)이 이 파일을 읽어 0→100%를 보여 준다.

파일에는 단계 이름과 숫자만 쓴다(메일 제목·주소 같은 내용은 넣지 않는다).
"""

import json
import os
import time
from pathlib import Path

FILENAME = ".progress.json"


def path_for(out_dir: str | Path) -> Path:
    return Path(out_dir) / FILENAME


def read(out_dir: str | Path) -> dict:
    """기록이 없거나 깨졌으면 state=none."""
    try:
        data = json.loads(path_for(out_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "none"}
    return data if isinstance(data, dict) else {"state": "none"}


class Progress:
    """pct(0~100)·단계 문구·상태(running/done/error)를 원자적으로 쓴다.

    path가 None이면 아무것도 하지 않는다(--progress 없이 실행한 경우).
    """

    def __init__(self, path: Path | None):
        self.path = path

    def __call__(self, pct: float, msg: str, state: str = "running") -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        data = {"pct": max(0, min(100, round(pct))), "msg": msg, "state": state, "ts": time.time()}
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def span(self, start: float, end: float, msg: str):
        """i/n 진행을 start~end 구간의 퍼센트로 바꿔 쓰는 콜백."""
        def report(done: int, total: int) -> None:
            ratio = done / total if total else 1
            self(start + (end - start) * ratio, f"{msg} {done}/{total}")
        return report
