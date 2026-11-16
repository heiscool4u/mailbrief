"""규칙 기반 백엔드 테스트. 메일은 모두 이 파일에서 지어낸 가상 메일이다."""

from datetime import date

import pytest

from mailbrief.backends import Backend
from mailbrief.backends.rules import SUMMARY_LIMIT, RulesBackend, extract_deadline
from mailbrief.models import Mail, Priority

REF = date(2026, 11, 16)  # 월요일
RECEIVED = "2026-11-16T09:00:00+09:00"


def make_mail(subject: str, body: str, sender: str = "alex.kim@example.com",
              sender_name: str = "김하늘", received_at: str = RECEIVED) -> Mail:
    return Mail(
        id="t1", sender=sender, sender_name=sender_name, subject=subject, body=body,
        received_at=received_at, is_unread=True,
    )


def nonblank_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip()]


# --- 마감일 추출 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("보고서는 2026-11-18까지 보내 주세요.", "2026-11-18"),
        ("보고서는 2026/11/18까지 보내 주세요.", "2026-11-18"),
        ("신청서는 11/18까지 내 주세요.", "2026-11-18"),
        ("최종본은 11월 18일까지 올려 주세요.", "2026-11-18"),
        ("최종본은 11월 18일 오후 5시까지 올려 주세요.", "2026-11-18"),
        ("Please send the slides by Nov 18.", "2026-11-18"),
        ("The form is due November 18.", "2026-11-18"),
        ("Deadline: Nov 18, 5 PM.", "2026-11-18"),
        ("오늘까지 확인 부탁드립니다.", "2026-11-16"),
        ("내일 오전 10시까지 회신 주세요.", "2026-11-17"),
        ("모레까지 검토해 주세요.", "2026-11-18"),
        ("Please reply by today.", "2026-11-16"),
        ("Please reply by tomorrow.", "2026-11-17"),
        ("이번 주 금요일까지 알려 주세요.", "2026-11-20"),
        ("다음 주 월요일까지 제출해 주세요.", "2026-11-23"),
        ("Please confirm by this Friday.", "2026-11-20"),
        ("The draft is due next Monday.", "2026-11-23"),
        ("자료는 18일까지 부탁드립니다.", "2026-11-18"),
        ("제출 기한은 11월 19일입니다.", "2026-11-19"),
        ("Submit no later than Nov 20.", "2026-11-20"),
    ],
)
def test_extract_deadline_formats(text: str, expected: str) -> None:
    assert extract_deadline(text, REF) == expected


def test_event_date_is_not_deadline() -> None:
    text = "세미나는 11월 25일에 열립니다. 참석 여부는 11월 19일까지 알려 주세요."
    assert extract_deadline(text, REF) == "2026-11-19"
    assert extract_deadline("세미나는 11월 25일 오후 2시에 열립니다.", REF) is None
    assert extract_deadline("The workshop takes place on Nov 25.", REF) is None


def test_event_and_reply_deadline_in_one_sentence() -> None:
    text = "회의는 11월 27일에 열리며 참석 여부는 11월 20일까지 회신 바랍니다."
    assert extract_deadline(text, REF) == "2026-11-20"


def test_earliest_deadline_wins() -> None:
    text = "초안은 11월 18일까지, 최종본은 11월 25일까지 보내 주세요."
    assert extract_deadline(text, REF) == "2026-11-18"


def test_yearless_date_before_ref_rolls_to_next_year() -> None:
    assert extract_deadline("갱신 신청은 1월 5일까지 해 주세요.", REF) == "2027-01-05"


def test_day_only_rolls_to_next_month() -> None:
    assert extract_deadline("서류는 3일까지 보내 주세요.", REF) == "2026-12-03"


def test_invalid_dates_are_skipped() -> None:
    assert extract_deadline("11월 31일까지 제출", REF) is None
    assert extract_deadline("by 13/40", REF) is None


def test_sent_by_name_is_not_deadline() -> None:
    assert extract_deadline("This note was sent by Alex on Nov 18.", REF) is None


# --- 중요도 -----------------------------------------------------------------


def analyze(mail: Mail):
    return RulesBackend().analyze(mail)


def test_backend_protocol_and_name() -> None:
    backend: Backend = RulesBackend()
    result = backend.analyze(make_mail("안내", "참고 바랍니다."))
    assert backend.name == "rules"
    assert result.backend == "rules"
    assert result.mail_id == "t1"


def test_promo_with_urgent_words_is_low() -> None:
    mail = make_mail(
        "[긴급] 오늘까지만! 마지막 기회",
        "(광고) 오늘까지 전 품목 특가입니다. 지금 확인하세요.\n수신거부는 여기를 누르세요.",
        sender="deals@shop.example.com", sender_name="예시 쇼핑",
    )
    result = analyze(mail)
    assert result.priority is Priority.LOW
    assert result.reply_draft is None


def test_english_promo_last_chance_is_low() -> None:
    mail = make_mail(
        "URGENT: last chance, ends today",
        "Limited time offer ends today. Log in to claim it.\n\nUnsubscribe from these emails.",
        sender="newsletter@store.example.com", sender_name="Example Store",
    )
    assert analyze(mail).priority is Priority.LOW


def test_auto_outage_alert_with_imminent_deadline_is_high() -> None:
    mail = make_mail(
        "[알림] 결제 실패로 서비스 중단 예고",
        "등록된 카드의 결제가 실패했습니다. 11월 17일까지 결제 수단을 갱신하지 않으면 서비스가 "
        "중단됩니다.\n이 메일은 발신 전용입니다.",
        sender="no-reply@cloud.example.com", sender_name="예시 클라우드",
    )
    result = analyze(mail)
    assert result.priority is Priority.HIGH
    assert result.deadline == "2026-11-17"
    assert result.reply_draft is None


def test_auto_build_failed_with_deadline_is_high() -> None:
    mail = make_mail(
        "Build failed on main",
        "The nightly build failed. Fix it by tomorrow before the release cut.\n"
        "This is an automated message.",
        sender="alerts@ci.example.com", sender_name="CI Bot",
    )
    assert analyze(mail).priority is Priority.HIGH


def test_scheduled_maintenance_notice_is_low() -> None:
    mail = make_mail(
        "정기 점검 안내",
        "11월 18일 02시부터 04시까지 정기 점검으로 서비스 중단 예정입니다. "
        "별도 조치는 필요 없습니다.",
        sender="notification@portal.example.com", sender_name="예시 포털",
    )
    assert analyze(mail).priority is Priority.LOW


def test_polite_tomorrow_deadline_is_high() -> None:
    mail = make_mail(
        "자료 공유 요청",
        "안녕하세요.\n\n번거로우시겠지만 지난 회의 자료를 내일까지 공유해 주시면 "
        "감사하겠습니다.\n\n"
        "정다온 드림",
        sender="daon.jung@example.com", sender_name="정다온",
    )
    result = analyze(mail)
    assert result.priority is Priority.HIGH
    assert result.deadline == "2026-11-17"


def test_simple_notification_is_low() -> None:
    mail = make_mail(
        "새 로그인 기록 요약",
        "이번 달 활동 요약입니다. 조회수 120회, 새 팔로워 3명.",
        sender="notifications@social.example.com", sender_name="예시 SNS",
    )
    result = analyze(mail)
    assert result.priority is Priority.LOW
    assert result.reply_draft is None


def test_no_action_statement_is_low() -> None:
    mail = make_mail(
        "Your monthly report is ready",
        "Your report is available online. No action is needed on your part.",
        sender="reports@bank.example.com", sender_name="Example Bank",
    )
    assert analyze(mail).priority is Priority.LOW


def test_far_deadline_is_medium() -> None:
    mail = make_mail("설문 요청", "설문은 11월 27일까지 제출해 주세요.")
    assert analyze(mail).priority is Priority.MEDIUM


def test_reply_only_is_medium() -> None:
    mail = make_mail("Lunch next week?", "Hi Sam,\n\nCould you let me know which day works?\n")
    assert analyze(mail).priority is Priority.MEDIUM


def test_title_in_sender_name_raises_to_medium() -> None:
    mail = make_mail(
        "참고 자료", "지난번 이야기한 논문 링크 공유합니다.", sender_name="박도윤 교수"
    )
    assert analyze(mail).priority is Priority.MEDIUM


# --- 회신 초안 --------------------------------------------------------------


def test_korean_reply_draft_with_deadline() -> None:
    mail = make_mail(
        "면담 가능 시간 문의",
        "안녕하세요.\n다음 주 면담 가능 시간을 11월 20일까지 알려 주세요.\n박도윤 드림",
        sender_name="박도윤 교수",
    )
    draft = analyze(mail).reply_draft
    assert draft is not None
    assert "박도윤 교수님" in draft
    assert "11월 20일까지" in draft
    assert 3 <= len(nonblank_lines(draft)) <= 5


def test_english_reply_draft_language() -> None:
    mail = make_mail(
        "Review request",
        "Hi,\n\nCould you review the attached draft and confirm by Nov 20?\n\nThanks,\nJordan",
        sender="jordan@example.com", sender_name="Jordan Lee",
    )
    draft = analyze(mail).reply_draft
    assert draft is not None
    assert draft.startswith("Hi Jordan Lee,")
    assert "by Nov 20" in draft
    assert 3 <= len(nonblank_lines(draft)) <= 5


def test_name_ending_with_nim_is_not_doubled() -> None:
    mail = make_mail("확인 요청", "견적서 확인 부탁드립니다.", sender_name="담당자님")
    draft = analyze(mail).reply_draft
    assert draft is not None
    assert "님님" not in draft


def test_no_draft_for_low_mail() -> None:
    mail = make_mail("주간 소식", "이번 주 소식을 전해 드립니다.", sender="newsletter@example.com")
    assert analyze(mail).reply_draft is None


# --- 요약 -------------------------------------------------------------------


def test_summary_skips_greeting_and_keeps_deadline_out() -> None:
    mail = make_mail(
        "예산안 검토 요청",
        "안녕하세요, 정다온입니다.\n\n첨부한 내년 예산안을 검토해 주세요. "
        "11월 18일까지 의견 주시면 됩니다.",
    )
    result = analyze(mail)
    summary = result.summary
    assert "안녕하세요" not in summary
    assert summary.startswith("첨부한 내년 예산안")
    assert "예산안 검토 요청" not in summary
    assert "마감" not in summary  # 마감은 deadline 필드로만 전달(리포트가 한 번 표시)
    assert result.deadline == "2026-11-18"
    assert len(summary) <= SUMMARY_LIMIT


def test_english_summary_skips_hi_line() -> None:
    mail = make_mail(
        "Re: Venue booking",
        "Hi Sam,\n\nThe venue needs the signed form by Nov 19.\n\nBest,\nJordan",
    )
    result = analyze(mail)
    summary = result.summary
    assert summary.startswith("The venue needs the signed form")
    assert "Venue booking" not in summary
    assert "due" not in summary
    assert result.deadline == "2026-11-19"


def test_long_summary_is_truncated_to_limit() -> None:
    body = "이 문장은 일부러 아주 길게 써서 요약 길이 제한이 지켜지는지 보기 위한 것이며 " * 3
    subject = "아주 긴 제목이 붙은 프로젝트 진행 상황 공유와 다음 단계 논의 요청"
    mail = make_mail(subject, body + "11월 18일까지")
    summary = analyze(mail).summary
    assert len(summary) <= SUMMARY_LIMIT
    assert summary.endswith("…")


def test_same_input_same_output() -> None:
    mail = make_mail("자료 요청", "안녕하세요.\n내일까지 자료 부탁드립니다.")
    assert analyze(mail) == analyze(mail)
    assert RulesBackend().analyze(mail) == RulesBackend().analyze(mail)


def test_extra_formats_outside_spec() -> None:
    assert extract_deadline("금요일까지 보내 주세요.", REF) == "2026-11-20"
    assert extract_deadline("Please reply by Friday.", REF) == "2026-11-20"
    assert extract_deadline("2026년 12월 1일까지 제출", REF) == "2026-12-01"
    assert extract_deadline("Due Dec 1st, 2026.", REF) == "2026-12-01"


def test_time_range_start_is_not_deadline() -> None:
    assert extract_deadline("세미나는 11월 25일 오후 2시부터 4시까지 진행합니다.", REF) is None
    assert extract_deadline("신청은 11월 10일부터 11월 18일까지 받습니다.", REF) == "2026-11-18"


def test_maintenance_notice_has_no_deadline() -> None:
    mail = make_mail(
        "정기 점검 안내",
        "11월 18일 02시부터 04시까지 정기 점검이 있습니다. 별도 조치 없이 이용하시면 됩니다.",
        sender="notification@portal.example.com", sender_name="예시 포털",
    )
    result = analyze(mail)
    assert result.deadline is None
    assert result.priority is Priority.LOW


def test_extra_action_needed_is_not_no_action() -> None:
    mail = make_mail("서류 보완 요청", "제출하신 서류에 별도 조치가 필요합니다. 확인 부탁드립니다.")
    result = analyze(mail)
    assert result.priority is Priority.MEDIUM
    assert result.reply_draft is not None


def test_this_week_weekday_on_sunday_is_not_past() -> None:
    sunday = date(2026, 11, 15)
    text = "가능한 시간대를 이번 주 금요일까지 알려 주세요."
    assert extract_deadline(text, sunday) == "2026-11-20"
    assert extract_deadline("Please reply by this Friday.", sunday) == "2026-11-20"
    assert extract_deadline("금요일까지 알려 주세요.", sunday) == "2026-11-20"
    mail = make_mail("면담 일정", text, received_at="2026-11-15T19:40:00+09:00")
    result = analyze(mail)
    assert result.deadline == "2026-11-20"
    assert result.priority is Priority.MEDIUM


def test_past_dates_are_not_deadlines() -> None:
    assert extract_deadline("서류는 2026-11-10까지 제출", REF) is None
    assert extract_deadline("2026년 11월 10일까지 제출", REF) is None
    assert extract_deadline("오늘까지 제출", REF) == "2026-11-16"


def test_summary_falls_back_to_subject_without_body_sentence() -> None:
    assert analyze(make_mail("서버 점검 결과", "")).summary == "서버 점검 결과"
    assert analyze(make_mail("Weekly sync", "Hi Sam,\n\nThanks,\nJordan")).summary == "Weekly sync"
    long_thanks = "Thank you for the quick update. Could you share the final numbers?"
    assert analyze(make_mail("Numbers", long_thanks)).summary.startswith("Could you share")


# --- v2 보정 회귀 테스트(T8 후속). 문장은 모두 새로 지어낸 가상 예시다. ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please return the budget sheet by 3:30 PM on Thursday, November 19.", "2026-11-19"),
        ("Kindly send the slides by noon, Friday Nov 20.", "2026-11-20"),
        ("Please RSVP by 9 a.m. on Monday, December 7, 2026.", "2026-12-07"),
    ],
)
def test_v2_by_time_weekday_date(text: str, expected: str) -> None:
    assert extract_deadline(text, REF) == expected


def test_v2_by_time_still_rejects_sender_phrase() -> None:
    assert extract_deadline("The memo was written by Alex on Nov 18 last year.", REF) is None


@pytest.mark.parametrize(
    "body",
    [
        "오후 4시까지 회의록 초안을 공유해 줄 수 있어?",
        "저녁 7시 반까지 출석부 사진을 제출해 주세요.",
        "자정 전까지 수정본 올려 주실 수 있나요?",
    ],
)
def test_v2_time_only_request_is_same_day(body: str) -> None:
    result = analyze(make_mail("자료 요청", body))
    assert result.deadline == "2026-11-16"
    assert result.priority is Priority.HIGH


@pytest.mark.parametrize(
    "body",
    [
        "도서관 열람실은 평일 오후 10시까지 운영합니다.",
        "워크숍은 오후 1시부터 5시까지 진행됩니다. 참석해 주세요.",
    ],
)
def test_v2_time_only_needs_request_and_not_range_end(body: str) -> None:
    assert analyze(make_mail("안내", body)).deadline is None


@pytest.mark.parametrize(
    "body",
    [
        "회의실이 3층으로 바뀌었습니다. 따로 답장은 필요 없습니다.",
        "출장 일정표를 첨부합니다. 회신하지 않으셔도 됩니다.",
        "Attached is the updated seating chart. No reply needed.",
        "Here are the minutes. You don't need to respond to this.",
    ],
)
def test_v2_no_reply_needed_negation(body: str) -> None:
    result = analyze(make_mail("공지", body))
    assert result.reply_draft is None
    assert result.priority is Priority.LOW


@pytest.mark.parametrize(
    ("sender", "body"),
    [
        ("alerts@monitor.example.net", "Nightly backup job failed. Please check by today."),
        ("noreply@ci.example.net", "배포 작업이 실패했습니다. 오늘 6시까지 확인해 주세요."),
        ("notify@db.example.net", "Replication failure detected on replica-2. Fix due today."),
    ],
)
def test_v2_failure_alert_is_action(sender: str, body: str) -> None:
    result = analyze(make_mail("Job report", body, sender=sender, sender_name=""))
    assert result.priority is Priority.HIGH


@pytest.mark.parametrize(
    "body",
    [
        "다음 주 발표를 저 대신 맡아 주실 수 있는지 궁금합니다.",
        "목요일 오전 실험실 청소 당번을 바꿔도 괜찮을까요",
        "Do you know where the spare projector cable is kept?",
    ],
)
def test_v2_question_form_request_gets_reply(body: str) -> None:
    result = analyze(make_mail("문의", body))
    assert result.priority is Priority.MEDIUM
    assert result.reply_draft is not None


@pytest.mark.parametrize(
    "body",
    [
        "등록금 분할 납부분을 2026-11-25까지 결제해 주시기 바랍니다.",
        "연구 윤리 서약서를 2026-11-27까지 시스템에 제출해 주세요.",
        "Please submit your timesheet by Nov 27 through the portal.",
    ],
)
def test_v2_action_only_mail_has_no_draft(body: str) -> None:
    result = analyze(make_mail("처리 요청", body))
    assert result.priority is Priority.MEDIUM
    assert result.reply_draft is None


def test_v2_action_plus_reply_request_keeps_draft() -> None:
    body = "보고서를 2026-11-27까지 제출해 주시고, 발표 가능 여부도 회신 부탁드립니다."
    assert analyze(make_mail("처리 요청", body)).reply_draft is not None
