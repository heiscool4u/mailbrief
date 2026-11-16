"""정답(labels.json)과 예측을 비교하는 정확도 평가. 표준 라이브러리만 쓴다.

예측 레코드: {mail_id, priority, deadline, has_reply_draft, backend}.
backend 값이 평가 대상 백엔드 이름과 다르면 그 메일은 폴백된 것으로 센다.
"""

import json
from collections import Counter
from pathlib import Path

from mailbrief.models import Result

CLASSES = ("HIGH", "MEDIUM", "LOW")
_LABEL_KEYS = {"priority", "deadline", "needs_reply"}
_RECORD_KEYS = ("mail_id", "priority", "deadline", "has_reply_draft", "backend")


def load_labels(path: str | Path, mail_ids: set[str]) -> dict[str, dict]:
    """정답을 읽고 형식과 메일 id 일치를 검사한다."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("정답 파일의 최상위가 객체가 아니다")
    if set(data) != mail_ids:
        missing = sorted(mail_ids - set(data))
        extra = sorted(set(data) - mail_ids)
        raise ValueError(f"정답과 메일 id가 다르다 (정답 없음: {missing}, 메일 없음: {extra})")
    for mail_id, label in data.items():
        if not isinstance(label, dict) or not _LABEL_KEYS <= set(label):
            raise ValueError(f"{mail_id}: 정답 필드 누락")
        if label["priority"] not in CLASSES:
            raise ValueError(f"{mail_id}: priority 값 오류 {label['priority']!r}")
    return data


def to_record(result: Result) -> dict:
    """Result를 저장용 예측 레코드로 바꾼다. 요약·초안 본문은 담지 않는다."""
    return {
        "mail_id": result.mail_id,
        "priority": result.priority.value,
        "deadline": result.deadline,
        "has_reply_draft": result.reply_draft is not None,
        "backend": result.backend,
    }


def _div(num: int, den: int) -> float | None:
    return num / den if den else None


def _prf(tp: int, fp: int, fn: int) -> dict:
    precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
    if precision is None and recall is None:
        f1 = None
    else:
        p, r = precision or 0.0, recall or 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}


def _check_ids(labels: dict[str, dict], records: list[dict]) -> None:
    ids = [r["mail_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("예측에 중복된 mail_id가 있다")
    unknown = sorted(set(ids) - set(labels))
    if unknown:
        raise ValueError(f"정답에 없는 mail_id: {unknown}")


def priority_metrics(labels: dict[str, dict], records: list[dict]) -> dict:
    """정확도, 혼동표(행=정답, 열=예측), 클래스별 P/R/F1, macro-F1."""
    matrix = {g: dict.fromkeys(CLASSES, 0) for g in CLASSES}
    for r in records:
        matrix[labels[r["mail_id"]]["priority"]][r["priority"]] += 1
    correct = sum(matrix[c][c] for c in CLASSES)
    per_class = {}
    for c in CLASSES:
        tp = matrix[c][c]
        fp = sum(matrix[g][c] for g in CLASSES) - tp
        fn = sum(matrix[c].values()) - tp
        per_class[c] = _prf(tp, fp, fn)
    f1s = [m["f1"] for m in per_class.values() if m["f1"] is not None]
    return {
        "n": len(records),
        "correct": correct,
        "accuracy": _div(correct, len(records)),
        "confusion": matrix,
        "per_class": per_class,
        "macro_f1": sum(f1s) / len(f1s) if f1s else None,
    }


def deadline_metrics(labels: dict[str, dict], records: list[dict]) -> dict:
    """정답 마감이 있는 메일 기준 일치·불일치·누락, 정답 null인데 마감을 낸 오탐."""
    gold = [(labels[r["mail_id"]]["deadline"], r["deadline"]) for r in records]
    with_gold = [(g, p) for g, p in gold if g is not None]
    exact = sum(1 for g, p in with_gold if g == p)
    missed = sum(1 for _, p in with_gold if p is None)
    return {
        "gold_with_deadline": len(with_gold),
        "exact": exact,
        "exact_rate": _div(exact, len(with_gold)),
        "wrong_date": len(with_gold) - exact - missed,
        "missed": missed,
        "false_positive": sum(1 for g, p in gold if g is None and p is not None),
        "gold_without_deadline": len(gold) - len(with_gold),
    }


def reply_metrics(labels: dict[str, dict], records: list[dict]) -> dict:
    """needs_reply(정답)와 has_reply_draft(예측)의 precision/recall."""
    pairs = [(bool(labels[r["mail_id"]]["needs_reply"]), r["has_reply_draft"]) for r in records]
    tp = sum(1 for g, p in pairs if g and p)
    fp = sum(1 for g, p in pairs if not g and p)
    fn = sum(1 for g, p in pairs if g and not p)
    return _prf(tp, fp, fn)


def evaluate(labels: dict[str, dict], records: list[dict], backend: str) -> dict:
    """모든 지표를 한 딕셔너리로 계산한다."""
    _check_ids(labels, records)
    fallback = [r["mail_id"] for r in records if r["backend"] != backend]
    return {
        "backend": backend,
        "priority": priority_metrics(labels, records),
        "deadline": deadline_metrics(labels, records),
        "reply": reply_metrics(labels, records),
        "fallback_count": len(fallback),
        "errors": [
            (r["mail_id"], labels[r["mail_id"]]["priority"], r["priority"])
            for r in records
            if labels[r["mail_id"]]["priority"] != r["priority"]
        ],
    }


def build_saved(
    run_date: str, backend: str, model: str | None, records: list[dict], reasons: dict[str, str]
) -> dict:
    """저장본 딕셔너리. 메일 본문·제목·키는 담지 않는다."""
    return {
        "date": run_date,
        "backend": backend,
        "model": model,
        "data": "synthetic",
        "predictions": [{k: r[k] for k in _RECORD_KEYS} for r in records],
        "fallback_reasons": dict(sorted(Counter(reasons.values()).items())),
    }


def save(path: str | Path, saved: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(saved, ensure_ascii=False, indent=2) + "\n"
    Path(path).write_text(text, encoding="utf-8")


def load_saved(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not {"date", "backend", "predictions"} <= set(data):
        raise ValueError("저장본 형식 오류: date, backend, predictions가 필요하다")
    for r in data["predictions"]:
        if not isinstance(r, dict) or set(_RECORD_KEYS) - set(r):
            raise ValueError("저장본 형식 오류: 예측 레코드 필드 누락")
        if r["priority"] not in CLASSES:
            raise ValueError(f"{r['mail_id']}: priority 값 오류 {r['priority']!r}")
    return data


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def _pct(num: int, den: int) -> str:
    return f"{num}/{den}" + ("" if not den else f" ({num / den:.1%})")


def _priority_lines(pm: dict) -> list[str]:
    lines = [
        "## 중요도",
        "",
        f"- 정확도: {_pct(pm['correct'], pm['n'])}",
        f"- **HIGH recall: {_fmt(pm['per_class']['HIGH']['recall'])}**"
        f" (급한 메일 {pm['per_class']['HIGH']['tp']}"
        f"/{pm['per_class']['HIGH']['tp'] + pm['per_class']['HIGH']['fn']}통을 HIGH로 판정)",
        f"- macro-F1: {_fmt(pm['macro_f1'])}",
        "",
        "혼동표 (행=정답, 열=예측)",
        "",
        "| 정답 \\ 예측 | " + " | ".join(CLASSES) + " | 합계 |",
        "|---|" + "---:|" * (len(CLASSES) + 1),
    ]
    for g in CLASSES:
        row = pm["confusion"][g]
        cells = " | ".join(str(row[p]) for p in CLASSES)
        lines.append(f"| {g} | {cells} | {sum(row.values())} |")
    lines += ["", "| 클래스 | precision | recall | F1 |", "|---|---:|---:|---:|"]
    for c in CLASSES:
        m = pm["per_class"][c]
        lines.append(f"| {c} | {_fmt(m['precision'])} | {_fmt(m['recall'])} | {_fmt(m['f1'])} |")
    return lines


def render_markdown(
    metrics: dict, saved: dict, subjects: dict[str, str] | None = None
) -> str:
    """지표를 마크다운으로 렌더링한다. subjects가 있으면 오답 목록에 제목을 병기한다."""
    subjects = subjects or {}
    dm, rm = metrics["deadline"], metrics["reply"]
    lines = [
        f"# 정확도 평가: {saved['backend']}",
        "",
        "합성 데이터 평가 (samples/mails.json의 미확인 메일, 정답 samples/labels.json)",
        "",
        f"- 실행일: {saved['date']}",
        f"- 백엔드: {saved['backend']}",
        f"- 모델: {saved.get('model') or '해당 없음'}",
        f"- 평가 메일 수: {metrics['priority']['n']}",
        "",
        *_priority_lines(metrics["priority"]),
        "",
        "## 마감일",
        "",
        f"- 정답에 마감이 있는 메일 중 정확히 일치: {_pct(dm['exact'], dm['gold_with_deadline'])}",
        f"- 날짜가 다름: {dm['wrong_date']}, 마감을 내지 않음: {dm['missed']}",
        f"- 정답이 null인데 마감을 낸 오탐: {dm['false_positive']}"
        f" (정답 null {dm['gold_without_deadline']}통 중)",
        "",
        "## 회신 필요(needs_reply) 대 회신 초안 생성(has_reply_draft)",
        "",
        f"- precision: {_fmt(rm['precision'])} (TP {rm['tp']}, FP {rm['fp']})",
        f"- recall: {_fmt(rm['recall'])} (FN {rm['fn']})",
        "",
        "## 폴백",
        "",
        f"- 폴백된 메일: {metrics['fallback_count']}통",
    ]
    for reason, count in (saved.get("fallback_reasons") or {}).items():
        lines.append(f"  - {reason}: {count}건")
    lines += ["", "## 중요도 오답", ""]
    if not metrics["errors"]:
        lines.append("없음")
    else:
        lines += ["| 메일 | 정답 → 예측 | 제목 |", "|---|---|---|"]
        for mail_id, gold, pred in metrics["errors"]:
            title = subjects.get(mail_id, "").replace("|", "\\|")
            lines.append(f"| {mail_id} | {gold} → {pred} | {title} |")
    return "\n".join(lines) + "\n"
