"""정확도 평가 테스트. 정답·예측·메일은 모두 이 파일에서 지어낸 가상 데이터다."""

import json

import pytest

from mailbrief import evaluate
from mailbrief.__main__ import main
from mailbrief.models import Priority, Result

LABELS = {
    "a1": {"priority": "HIGH", "deadline": "2026-11-17", "needs_reply": True},
    "a2": {"priority": "HIGH", "deadline": "2026-11-16", "needs_reply": False},
    "a3": {"priority": "MEDIUM", "deadline": "2026-11-20", "needs_reply": True},
    "a4": {"priority": "MEDIUM", "deadline": None, "needs_reply": True},
    "a5": {"priority": "LOW", "deadline": None, "needs_reply": False},
    "a6": {"priority": "LOW", "deadline": None, "needs_reply": False},
}


def rec(mail_id, priority, deadline=None, draft=False, backend="rules"):
    return {
        "mail_id": mail_id,
        "priority": priority,
        "deadline": deadline,
        "has_reply_draft": draft,
        "backend": backend,
    }


# 정답 HIGH 2: HIGH, MEDIUM / MEDIUM 2: HIGH, MEDIUM / LOW 2: LOW, MEDIUM
RECORDS = [
    rec("a1", "HIGH", "2026-11-17", True),
    rec("a2", "MEDIUM", "2026-11-18"),
    rec("a3", "HIGH", None, True),
    rec("a4", "MEDIUM", "2026-11-19", False),
    rec("a5", "LOW", None, True),
    rec("a6", "MEDIUM"),
]


def test_confusion_and_prf_hand_checked():
    pm = evaluate.priority_metrics(LABELS, RECORDS)
    assert pm["confusion"] == {
        "HIGH": {"HIGH": 1, "MEDIUM": 1, "LOW": 0},
        "MEDIUM": {"HIGH": 1, "MEDIUM": 1, "LOW": 0},
        "LOW": {"HIGH": 0, "MEDIUM": 1, "LOW": 1},
    }
    assert pm["correct"] == 3 and pm["accuracy"] == pytest.approx(0.5)
    high, med, low = (pm["per_class"][c] for c in evaluate.CLASSES)
    assert (high["precision"], high["recall"]) == (pytest.approx(0.5), pytest.approx(0.5))
    assert (med["precision"], med["recall"]) == (pytest.approx(1 / 3), pytest.approx(0.5))
    assert med["f1"] == pytest.approx(0.4)
    assert (low["precision"], low["recall"], low["f1"]) == (1.0, 0.5, pytest.approx(2 / 3))
    assert pm["macro_f1"] == pytest.approx((0.5 + 0.4 + 2 / 3) / 3)


def test_zero_denominator_gives_none_not_error():
    labels = {"b1": {"priority": "HIGH", "deadline": None, "needs_reply": False}}
    pm = evaluate.priority_metrics(labels, [rec("b1", "LOW")])
    assert pm["per_class"]["HIGH"]["precision"] is None  # HIGH 예측 0건
    assert pm["per_class"]["HIGH"]["recall"] == 0.0
    assert pm["per_class"]["HIGH"]["f1"] == 0.0
    assert pm["per_class"]["MEDIUM"]["f1"] is None  # 정답·예측 모두 0건이면 macro에서 제외
    assert pm["macro_f1"] == 0.0
    dm = evaluate.deadline_metrics(labels, [rec("b1", "LOW")])
    assert dm["gold_with_deadline"] == 0 and dm["exact_rate"] is None
    rm = evaluate.reply_metrics(labels, [rec("b1", "LOW")])
    assert rm["precision"] is None and rm["recall"] is None and rm["f1"] is None
    assert evaluate.priority_metrics({}, [])["accuracy"] is None


def test_deadline_exact_wrong_missed_and_false_positive():
    dm = evaluate.deadline_metrics(LABELS, RECORDS)
    assert dm["gold_with_deadline"] == 3
    assert dm["exact"] == 1  # a1
    assert dm["wrong_date"] == 1  # a2
    assert dm["missed"] == 1  # a3
    assert dm["false_positive"] == 1  # a4


def test_reply_precision_recall():
    rm = evaluate.reply_metrics(LABELS, RECORDS)
    assert (rm["tp"], rm["fp"], rm["fn"]) == (2, 1, 1)
    assert rm["precision"] == pytest.approx(2 / 3) and rm["recall"] == pytest.approx(2 / 3)


def test_fallback_counted_from_backend_field():
    records = [rec("a1", "HIGH", backend="gemini"), rec("a2", "HIGH", backend="gemini→rules 폴백")]
    assert evaluate.evaluate(LABELS, records, "gemini")["fallback_count"] == 1


def test_id_mismatch_errors(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text(json.dumps(LABELS), encoding="utf-8")
    with pytest.raises(ValueError, match="id"):
        evaluate.load_labels(path, set(LABELS) | {"zz"})
    assert evaluate.load_labels(path, set(LABELS)) == LABELS
    with pytest.raises(ValueError, match="정답에 없는"):
        evaluate.evaluate(LABELS, [rec("zz", "LOW")], "rules")
    with pytest.raises(ValueError, match="중복"):
        evaluate.evaluate(LABELS, [rec("a1", "LOW"), rec("a1", "LOW")], "rules")


def test_to_record_drops_text():
    result = Result("a1", Priority.HIGH, "비밀 요약 문장", "초안 본문", "2026-11-17", "rules")
    assert evaluate.to_record(result) == rec("a1", "HIGH", "2026-11-17", True)


def test_save_roundtrip_same_metrics_and_no_text(tmp_path):
    saved = evaluate.build_saved("2026-11-16", "rules", None, RECORDS, {"a2": "HTTP 429"})
    path = tmp_path / "eval" / "saved.json"
    evaluate.save(path, saved)
    loaded = evaluate.load_saved(path)
    assert loaded == saved
    assert evaluate.evaluate(LABELS, loaded["predictions"], "rules") == evaluate.evaluate(
        LABELS, RECORDS, "rules"
    )
    assert loaded["fallback_reasons"] == {"HTTP 429": 1}


def _write_fixture(tmp_path):
    mails = [
        {
            "id": mail_id,
            "sender": "pat@example.com",
            "sender_name": "Pat Example",
            "subject": f"가상 제목 {mail_id}",
            "body": f"가상 본문 {mail_id}: 2026-11-17까지 확인 부탁드립니다.",
            "received_at": "2026-11-16T09:00:00+09:00",
            "is_unread": mail_id != "a6",
        }
        for mail_id in LABELS
    ]
    mails_path, labels_path = tmp_path / "mails.json", tmp_path / "labels.json"
    mails_path.write_text(json.dumps(mails, ensure_ascii=False), encoding="utf-8")
    labels_path.write_text(json.dumps(LABELS), encoding="utf-8")
    return mails, ["--mock-file", str(mails_path), "--labels", str(labels_path)]


def test_cli_save_then_from_saved_same_report(tmp_path, capsys):
    mails, files = _write_fixture(tmp_path)
    saved, live, again = tmp_path / "s.json", tmp_path / "live.md", tmp_path / "again.md"
    assert main(["eval", *files, "--save", str(saved), "--out", str(live)]) == 0
    assert "합성 데이터 평가" in capsys.readouterr().out
    assert main(["eval", *files, "--from-saved", str(saved), "--out", str(again)]) == 0
    assert live.read_text(encoding="utf-8") == again.read_text(encoding="utf-8")
    text = saved.read_text(encoding="utf-8")
    assert len(json.loads(text)["predictions"]) == 5  # 읽은 a6 제외
    for mail in mails:
        assert mail["subject"] not in text and mail["body"] not in text
        assert mail["sender"] not in text


def test_cli_from_saved_errors_exit_1(tmp_path, capsys):
    _, files = _write_fixture(tmp_path)
    assert main(["eval", *files, "--from-saved", str(tmp_path / "없음.json")]) == 1
    partial = evaluate.build_saved("2026-11-16", "rules", None, RECORDS[:2], {})
    evaluate.save(tmp_path / "p.json", partial)
    assert main(["eval", *files, "--from-saved", str(tmp_path / "p.json")]) == 1
    assert "미확인 메일과 다르다" in capsys.readouterr().err
