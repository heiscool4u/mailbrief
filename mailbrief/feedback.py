"""개인 정정 기록과 주간 통계.

기록에는 메일 id·종류·예측값·정정값·시각만 남긴다. 제목·본문·보낸이는 저장하지 않는다.
"""

import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

PRIORITIES = ("HIGH", "MEDIUM", "LOW")
PRIORITY = "priority"
DEADLINE = "deadline"
_MAX_ID = 200


def default_path() -> Path:
    """정정 기록 파일 경로. MAILBRIEF_FEEDBACK 환경변수가 있으면 그것을 쓴다."""
    env = os.environ.get("MAILBRIEF_FEEDBACK")
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "mailbrief" / "feedback.jsonl"


def record(
    path: Path,
    mail_id: str,
    kind: str,
    predicted: str | None = None,
    corrected: str | None = None,
    now: datetime | None = None,
) -> dict:
    """정정 한 건을 추가한다(파일 권한 0600). 추가한 레코드를 돌려준다."""
    if not mail_id or len(mail_id) > _MAX_ID:
        raise ValueError("메일 id가 올바르지 않다")
    if kind == PRIORITY:
        if predicted not in PRIORITIES or corrected not in PRIORITIES:
            raise ValueError("중요도는 HIGH/MEDIUM/LOW 중 하나여야 한다")
        if predicted == corrected:
            raise ValueError("예측과 같은 값으로는 정정할 수 없다")
    elif kind == DEADLINE:
        predicted = corrected = None
    else:
        raise ValueError(f"알 수 없는 정정 종류: {kind!r}")
    moment = now or datetime.now(timezone.utc)
    rec = {
        "ts": moment.isoformat(timespec="seconds"),
        "mail_id": mail_id,
        "kind": kind,
        "predicted": predicted,
        "corrected": corrected,
    }
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    return rec


def load(path: Path) -> list[dict]:
    """기록 파일을 읽는다. 없으면 빈 목록, 깨진 줄이 있으면 줄 번호와 함께 오류."""
    if not path.exists():
        return []
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            records.append({k: rec[k] for k in ("ts", "mail_id", "kind", "predicted", "corrected")})
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"정정 기록 {number}번째 줄을 읽을 수 없다: {path}") from None
    return records


def latest(records: list[dict]) -> dict[tuple[str, str], dict]:
    """(메일 id, 종류)마다 가장 나중 기록만 남긴다."""
    return {(r["mail_id"], r["kind"]): r for r in records}


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def render_weekly(
    records: list[dict], total: int, days: int = 7, now: datetime | None = None
) -> str:
    """최근 days일의 정정 기록과 처리 메일 수(total)로 주간 통계를 마크다운으로 만든다."""
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    window = [r for r in records if start <= _parse_ts(r["ts"]) <= end]
    final = latest(window)
    pri = [r for (_, k), r in final.items() if k == PRIORITY]
    dead = [r for (_, k), r in final.items() if k == DEADLINE]
    lines = [f"# 주간 정정 통계 (최근 {days}일)", ""]
    lines.append(f"- 처리한 메일: {total}통 (id 기준 중복 제외)")
    lines.append(f"- 중요도 정정: {len(pri)}건 · 마감 틀림 표시: {len(dead)}건")
    if total:
        acc = max(0, total - len(pri)) / total * 100
        lines.append(
            f"- 중요도 정확도: {acc:.1f}% — 정정하지 않은 메일을 맞은 것으로 센 값이라 "
            "실제는 이보다 낮을 수 있다"
        )
    if pri:
        lines += ["", "## 오분류 유형 (예측 → 정정)", ""]
        types = Counter((r["predicted"], r["corrected"]) for r in pri)
        for (pred, fixed), count in types.most_common():
            lines.append(f"- {pred} → {fixed}: {count}건")
    if not pri and not dead:
        lines += ["", "이 기간에 정정 기록이 없다."]
    return "\n".join(lines) + "\n"
