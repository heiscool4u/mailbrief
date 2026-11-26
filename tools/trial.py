"""실제 Gmail 3일 시험(읽기 전용). 메일 내용은 저장·출력하지 않고 id·분류·라벨 신호만 남긴다.

    python tools/trial.py collect   # 최근 메일(읽음 포함)을 규칙·로컬 LLM으로 분류해 기록
    python tools/trial.py observe   # 내 행동(답장·별표·삭제 등)을 읽기 전용으로 관찰
    python tools/trial.py summary   # 집계표(개수·일치율)만 출력

정답이 없는 실제 메일이라 정답 대신 쓰는 신호:
- 내가 답장함(같은 스레드에 내가 보낸 메일이 이후에 있음), 별표, 정정 버튼 기록 → 중요했다는 신호
- 읽지 않은 채 휴지통·보관 → 중요하지 않았다는 신호
- Gmail의 IMPORTANT 라벨 → 참고용 외부 기준
Gmail에는 읽기(get·list)만 하고, 스코프도 gmail.readonly 하나다.
"""

import json
import os
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mailbrief import feedback  # noqa: E402
from mailbrief.backends.llm import LLMBackend  # noqa: E402
from mailbrief.backends.rules import RulesBackend  # noqa: E402
from mailbrief.categories import classify  # noqa: E402

TRIAL_DIR = Path(os.environ.get("MAILBRIEF_TRIAL", Path.home() / "mailbrief_trial"))
RECORDS = TRIAL_DIR / "records.json"
END = date(2026, 11, 30)  # 이 날짜부터 collect는 아무것도 하지 않는다
QUERY = "newer_than:{days}d -in:sent -in:chats -in:drafts"
GMAIL_CATEGORIES = ("CATEGORY_PERSONAL", "CATEGORY_UPDATES", "CATEGORY_PROMOTIONS",
                    "CATEGORY_SOCIAL", "CATEGORY_FORUMS")


def _load() -> dict:
    return json.loads(RECORDS.read_text(encoding="utf-8")) if RECORDS.exists() else {}


def _save(records: dict) -> None:
    TRIAL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = RECORDS.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(records, ensure_ascii=False, indent=1).encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, RECORDS)


def _service():
    from mailbrief.sources.gmail import build_service, load_credentials
    return build_service(load_credentials())


def _brief(result, fallback: bool | None = None) -> dict:
    out = {"priority": result.priority.value, "deadline": bool(result.deadline),
           "draft": bool(result.reply_draft)}
    if fallback is not None:
        out["fallback"] = fallback
    return out


def collect(days: int = 2, limit: int = 60) -> None:
    if date.today() >= END:
        print("시험 기간이 끝나 수집하지 않는다.")
        return
    from mailbrief.sources.gmail import GmailSource
    records = _load()
    source = GmailSource(service=_service())
    source._query = QUERY.format(days=days)  # 읽은 메일도 포함(빼면 표본이 치우침)
    new = [m for m in source.fetch_unread(limit) if m.id not in records]
    rules, local = RulesBackend(), LLMBackend("local", fallback=RulesBackend())
    for mail in new:
        r = rules.analyze(mail)
        lr = local.analyze(mail)
        records[mail.id] = {
            "collected": date.today().isoformat(), "received": mail.received_at[:16],
            "unread_at_collect": mail.is_unread,
            "category": classify({"sender": mail.sender, "subject": mail.subject,
                                  "body": mail.body}),
            "rules": _brief(r), "local": _brief(lr, mail.id in local.last_errors),
        }
    _save(records)
    print(f"새로 기록 {len(new)}통, 누적 {len(records)}통")


def observe() -> None:
    records = _load()
    if not records:
        print("기록이 없다.")
        return
    api = _service().users()
    for mid, rec in records.items():
        try:
            msg = api.messages().get(userId="me", id=mid, format="minimal").execute(num_retries=3)
        except Exception:  # noqa: BLE001 - 영구 삭제된 메일 등. 상태 코드만 기록한다
            rec["signals"] = {"gone": True}
            continue
        labels = set(msg.get("labelIds", []))
        thread = api.threads().get(userId="me", id=msg["threadId"], format="minimal").execute(
            num_retries=3)
        after = int(msg.get("internalDate", 0))
        replied = any("SENT" in m.get("labelIds", []) and int(m.get("internalDate", 0)) > after
                      for m in thread.get("messages", []))
        rec["signals"] = {
            "unread": "UNREAD" in labels, "important": "IMPORTANT" in labels,
            "starred": "STARRED" in labels, "trash": "TRASH" in labels,
            "inbox": "INBOX" in labels, "replied": replied,
            "gmail_category": next((c[9:].lower() for c in GMAIL_CATEGORIES if c in labels), ""),
            "observed": datetime.now().isoformat(timespec="minutes"),
        }
    _save(records)
    print(f"관찰 {len(records)}통")


def _verdict(rec: dict, fixes: dict) -> str | None:
    """정답 대신 쓰는 신호. 'HIGH'/'LOW'/정정값, 판단할 수 없으면 None."""
    if rec["id"] in fixes:
        return fixes[rec["id"]]
    s = rec.get("signals") or {}
    if s.get("replied") or s.get("starred"):
        return "HIGH+"  # HIGH 또는 MEDIUM이어야 맞다
    if s.get("trash") or (s.get("unread") is True and not s.get("inbox")):
        return "LOW"
    return None


def _hit(pred: str, verdict: str) -> bool:
    return pred in ("HIGH", "MEDIUM") if verdict == "HIGH+" else pred == verdict


def summary() -> str:
    records = _load()
    fixes = {k[0]: v["corrected"] for k, v in feedback.latest(
        feedback.load(feedback.default_path())).items() if k[1] == feedback.PRIORITY}
    rows = [dict(r, id=k) for k, r in records.items()]
    lines = [f"# 실제 Gmail 시험 집계 ({date.today()})", "",
             f"- 기록한 메일 {len(rows)}통, 수집일 {sorted({r['collected'] for r in rows})}",
             f"- 카테고리: {dict(Counter(r['category'] for r in rows))}",
             f"- 로컬 LLM 폴백: {sum(r['local'].get('fallback', False) for r in rows)}통", ""]
    for name in ("rules", "local"):
        dist = Counter(r[name]["priority"] for r in rows)
        lines.append(f"- {name} 분포: HIGH {dist['HIGH']} / MEDIUM {dist['MEDIUM']}"
                     f" / LOW {dist['LOW']} · 마감 추출 {sum(r[name]['deadline'] for r in rows)}")
    agree = sum(r["rules"]["priority"] == r["local"]["priority"] for r in rows)
    lines += [f"- 규칙·로컬 일치: {agree}/{len(rows)}", ""]
    seen = [r for r in rows if r.get("signals") and not r["signals"].get("gone")]
    lines.append(f"## 내 행동·Gmail 신호 (관찰 {len(seen)}통)")
    for key, label in (("replied", "답장함"), ("starred", "별표"), ("trash", "휴지통"),
                       ("important", "Gmail 중요")):
        group = [r for r in seen if r["signals"][key]]
        for name in ("rules", "local"):
            dist = Counter(r[name]["priority"] for r in group)
            lines.append(f"- {label} {len(group)}통 → {name}: H{dist['HIGH']} M{dist['MEDIUM']} "
                         f"L{dist['LOW']}")
    judged = [(r, v) for r in rows if (v := _verdict(r, fixes))]
    lines += ["", f"## 정답 대신 쓴 신호로 본 정확도 (판단 가능 {len(judged)}통, 정정 기록 "
              f"{sum(r['id'] in fixes for r, _ in judged)}통 포함)"]
    for name in ("rules", "local"):
        hits = sum(_hit(r[name]["priority"], v) for r, v in judged)
        lines.append(f"- {name}: {hits}/{len(judged)}")
    misses = Counter((v, r["rules"]["priority"], r["category"]) for r, v in judged
                     if not _hit(r["rules"]["priority"], v))
    if misses:
        lines.append("- 규칙 오답 유형(신호, 예측, 카테고리): "
                     + ", ".join(f"{k}×{n}" for k, n in misses.most_common(6)))
    text = "\n".join(lines) + "\n"
    TRIAL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    (TRIAL_DIR / "summary.md").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "collect":
        collect()
    elif cmd == "observe":
        observe()
    else:
        print(summary(), end="")
