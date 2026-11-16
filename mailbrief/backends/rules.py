"""표준 라이브러리만 쓰는 규칙 기반 백엔드. 키·네트워크 없이 동작한다."""

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta

from mailbrief.models import Mail, Priority, Result

SUMMARY_LIMIT = 80

_KO_WEEKDAYS = "월화수목금토일"
_EN_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_EN_WEEKDAY_RE = "|".join(_EN_WEEKDAYS)
_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}  # fmt: skip
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))

# --- 마감일 추출 -------------------------------------------------------------

_TIME = re.compile(
    r"(?:오전|오후|저녁|밤|낮|새벽)?\s*\d{1,2}\s*시(?:\s*\d{1,2}\s*분|\s*반)?"
    r"|\d{1,2}:\d{2}\s*(?:am|pm|a\.m\.|p\.m\.)?|\d{1,2}\s*(?:am|pm|a\.m\.|p\.m\.)"
    r"|\b(?:eod|noon|midnight)\b|정오|자정",
    re.IGNORECASE,
)
_POST_KEYWORD = re.compile(r"[^\d]{0,12}?(?:전까지|까지|마감|기한|due|deadline)", re.IGNORECASE)
# "by"는 "sent by Alex on …" 오인을 막으려고 날짜 바로 앞에 붙은 경우만 인정한다.
# 시각은 지운 뒤 보므로 "by 5 PM on Friday, Nov 20"처럼 사이에 on·요일이 끼는 것까지 허용한다.
_PRE_KEYWORD = re.compile(
    r"(?:(?:마감|기한|\bdue\b|\bdeadline\b|no later than)[^\d]{0,12}"
    r"|\bby[\s,]+(?:the\s+)?(?:end\s+of\s+(?:the\s+)?(?:day\s+)?)?)"
    rf"(?:on[\s,]+)?(?:(?:{_EN_WEEKDAY_RE})[\s,]+)?$",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?\n]")
_RANGE_START = re.compile(r"부터|~|\bfrom\b", re.IGNORECASE)


def _future_md(month: int, day: int, ref: date) -> date:
    """연도 없는 월·일은 ref 기준 가장 가까운 미래(당일 포함)로 본다."""
    candidate = date(ref.year, month, day)
    return candidate if candidate >= ref else date(ref.year + 1, month, day)


def _future_day(day: int, ref: date) -> date:
    """월 없는 일자는 이번 달, 이미 지났으면 다음 달."""
    if day >= ref.day:
        return date(ref.year, ref.month, day)
    year, month = (ref.year + 1, 1) if ref.month == 12 else (ref.year, ref.month + 1)
    return date(year, month, day)


def _week_day(which: str, weekday: int, ref: date) -> date:
    """'이번 주/this'는 ref가 속한 주(월요일 시작), '다음 주/next'는 그다음 주.

    '이번 주' 요일이 ref보다 앞서면(일요일에 받은 '이번 주 금요일') 다가오는 해당 요일로 본다.
    """
    if which in ("다음", "담", "next"):
        monday = ref - timedelta(days=ref.weekday())
        return monday + timedelta(days=7 + weekday)
    return _upcoming_weekday(weekday, ref)


def _upcoming_weekday(weekday: int, ref: date) -> date:
    return ref + timedelta(days=(weekday - ref.weekday()) % 7)


def _ymd(m: re.Match, ref: date) -> date:
    return date(int(m[1]), int(m[2]), int(m[3]))


def _ko_md(m: re.Match, ref: date) -> date:
    if m[1]:
        return date(int(m[1]), int(m[2]), int(m[3]))
    return _future_md(int(m[2]), int(m[3]), ref)


def _en_md(m: re.Match, ref: date) -> date:
    month = _MONTHS[m[1].lower()]
    if m[3]:
        return date(int(m[3]), month, int(m[2]))
    return _future_md(month, int(m[2]), ref)


def _slash_md(m: re.Match, ref: date) -> date:
    return _future_md(int(m[1]), int(m[2]), ref)


def _ko_week(m: re.Match, ref: date) -> date:
    return _week_day(m[1], _KO_WEEKDAYS.index(m[2]), ref)


def _en_week(m: re.Match, ref: date) -> date:
    return _week_day(m[1].lower(), _EN_WEEKDAYS.index(m[2].lower()), ref)


def _ko_weekday(m: re.Match, ref: date) -> date:
    return _upcoming_weekday(_KO_WEEKDAYS.index(m[1]), ref)


def _en_weekday(m: re.Match, ref: date) -> date:
    return _upcoming_weekday(_EN_WEEKDAYS.index(m[1].lower()), ref)


_RELATIVE = {"오늘": 0, "내일": 1, "모레": 2, "today": 0, "tonight": 0, "tomorrow": 1}


def _relative(m: re.Match, ref: date) -> date:
    return ref + timedelta(days=_RELATIVE[m[1].lower()])


def _day_only(m: re.Match, ref: date) -> date:
    return _future_day(int(m[1]), ref)


# 순서가 곧 우선순위다. 앞 패턴이 차지한 구간은 뒤 패턴이 다시 잡지 않는다.
_PATTERNS: tuple[tuple[re.Pattern, Callable[[re.Match, date], date]], ...] = (
    (re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)"), _ymd),
    (re.compile(r"(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일"), _ko_md),
    (
        re.compile(
            rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s*(\d{{4}}))?",
            re.IGNORECASE,
        ),
        _en_md,
    ),
    (re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])"), _slash_md),
    (re.compile(r"(이번|다음|담)\s*주\s*([월화수목금토일])요일"), _ko_week),
    (re.compile(rf"\b(this|next)\s+({_EN_WEEKDAY_RE})\b", re.IGNORECASE), _en_week),
    (re.compile(r"(?<![가-힣])([월화수목금토일])요일"), _ko_weekday),
    # "Monday, December 7"처럼 바로 뒤에 날짜가 붙은 요일은 그 날짜에 맡긴다.
    (
        re.compile(rf"\b({_EN_WEEKDAY_RE})\b(?![\s,]+(?:(?:{_MONTH_RE})\.?\s+)?\d)", re.IGNORECASE),
        _en_weekday,
    ),
    (re.compile(r"(오늘|내일|모레)"), _relative),
    (re.compile(r"\b(today|tonight|tomorrow)\b", re.IGNORECASE), _relative),
    (re.compile(r"(?<![\d/])(\d{1,2})일"), _day_only),
)


def _has_deadline_context(text: str, start: int, end: int) -> bool:
    """날짜 바로 뒤에 '까지/마감/due…', 또는 바로 앞에 '마감/기한/by/due…'가 있어야 마감으로 본다.

    시각 표현은 지우고 보며, 사이에 다른 숫자(다른 날짜)가 끼면 인정하지 않는다.
    "~부터 …까지" 범위의 시작 날짜는 마감이 아니다(끝 날짜는 따로 판정된다).
    """
    tail = _SENTENCE_END.split(_TIME.sub(" ", text[end : end + 30]), maxsplit=1)[0]
    post = _POST_KEYWORD.match(tail)
    if post and not _RANGE_START.search(post.group()):
        return True
    head = _SENTENCE_END.split(_TIME.sub(" ", text[max(0, start - 30) : start]))[-1]
    return bool(_PRE_KEYWORD.search(head))


def extract_deadline(text: str, ref_date: date) -> str | None:
    """마감 맥락의 날짜 중 가장 이른 것을 ISO(YYYY-MM-DD)로 돌려준다."""
    taken: list[tuple[int, int]] = []
    found: list[date] = []
    for pattern, resolve in _PATTERNS:
        for m in pattern.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append(m.span())
            if not _has_deadline_context(text, m.start(), m.end()):
                continue
            try:
                day = resolve(m, ref_date)
            except ValueError:  # 11월 31일, 13/40 같은 없는 날짜는 후보에서 뺀다
                continue
            if day >= ref_date:  # 수신일보다 과거인 날짜는 마감으로 쓰지 않는다(당일은 허용)
                found.append(day)
    return min(found).isoformat() if found else None


# --- 신호 감지 --------------------------------------------------------------

_AUTO_SENDER = re.compile(
    r"^(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|newsletters?|news|notifications?|notify"
    r"|alerts?|mailer(?:-daemon)?|marketing|promo(?:tions?)?)\b",
    re.IGNORECASE,
)
_AUTO_BODY = re.compile(
    r"회신하지\s*마|답장하지\s*마|발신\s*전용|자동\s*발송|자동으로\s*발송"
    r"|do\s+not\s+reply|don't\s+reply|automated\s+(?:message|email|notification)",
    re.IGNORECASE,
)
_PROMO = re.compile(
    r"수신\s*거부|unsubscribe|[(\[]광고[)\]]|프로모션|promotion",
    re.IGNORECASE,
)
# 실제 조치가 필요한 알림. 계획된 점검 안내는 넣지 않는다(점검은 조치 불필요 알림).
_CRITICAL = re.compile(
    r"장애|서비스\s*중단(?!\s*예정)|결제\s*(?:실패|오류|거절)|결제가\s*(?:실패|거절)|미납|연체"
    r"|비정상\s*로그인|새로운\s*로그인|로그인\s*시도|비밀번호\s*(?:변경|재설정)|계정\s*(?:잠금|정지)"
    r"|빌드\s*실패|실패|오류\s*발생|\bfail(?:ed|ure)\b|payment\s+(?:failed|declined)|failed\s+payment|past\s+due|overdue|outage"
    r"|service\s+(?:interruption|disruption)|account\s+(?:suspended|locked)"
    r"|(?:unusual|suspicious|new)\s+sign-?in|security\s+alert|build\s+failed",
    re.IGNORECASE,
)
_MAINTENANCE = re.compile(r"정기\s*점검|점검\s*안내|중단\s*예정|scheduled\s+maintenance", re.I)
_NO_ACTION = re.compile(
    r"no\s+action\s+(?:is\s+)?(?:required|needed)|별도(?:의)?\s*조치\s*없이"
    r"|조치(?:가|는)?\s*필요\s*(?:하지\s*않|없)"
    r"|(?:회신|답장|답변)(?:은|는|이|가)?\s*(?:필요\s*(?:하지\s*않|없)|하지\s*않으셔도|안\s*하셔도)"
    r"|no\s+(?:reply|response)\s+(?:is\s+)?(?:needed|required|necessary)"
    r"|(?:do\s+not|don't)\s+need\s+to\s+(?:reply|respond)",
    re.IGNORECASE,
)
_ACTION = re.compile(
    r"회신|답장|답변|제출|확인\s*부탁|확인해\s*주|확인\s*바랍|검토\s*부탁|검토해\s*주|결제|서명"
    r"|알려\s*주|참석\s*여부|부탁드립|요청드립|please\s+(?:reply|respond|confirm|review|sign|submit)"
    r"|let\s+me\s+know|\bsubmit|\bconfirm|action\s+required|\brsvp\b|get\s+back\s+to\s+me"
    r"|reply\s+by|respond\s+by|could\s+you|can\s+you|would\s+you"
    r"|주실\s*수\s*있|가능하(?:신가요|실까요|신지)|가능할까요|괜찮(?:을까요|으신가요|으실까요|은지)"
    r"|의견\s*(?:주세요|주시|부탁)|여쭤|여쭙",
    re.IGNORECASE,
)
_QUESTION = re.compile(r"\?(?=\s|$)")
# 회신이 아니라 행동(제출·결제·서명)만 요구하는 표현. 이것뿐이면 회신 초안을 만들지 않는다.
_ACTION_ONLY = re.compile(r"제출|결제|서명|submit|sign", re.IGNORECASE)
_URGENT = re.compile(r"긴급|급히|급합니다|시급|asap|urgent|immediately|오늘\s*중", re.IGNORECASE)
_TITLE = re.compile(
    r"교수|prof\.?|professor|팀장|부장|과장|차장|실장|본부장|담당자|매니저|manager|director|dean",
    re.IGNORECASE,
)


def _is_auto(mail: Mail) -> bool:
    local = mail.sender.split("@", 1)[0]
    return bool(_AUTO_SENDER.search(local) or _AUTO_BODY.search(mail.body))


def _has_title(mail: Mail) -> bool:
    lines = [ln for ln in mail.body.splitlines() if ln.strip()]
    return bool(_TITLE.search(" ".join([mail.sender_name, *lines[-3:]])))


def _wants_action(text: str) -> bool:
    return bool(_ACTION.search(text) or _QUESTION.search(text)) and not _NO_ACTION.search(text)


def _wants_reply(text: str) -> bool:
    """조치 요구 중 회신을 기대하는 것(질문, 회신·확인 요청)이 있는지. 제출·결제만이면 False."""
    if _NO_ACTION.search(text):
        return False
    asks = (m.group() for m in _ACTION.finditer(text))
    return bool(_QUESTION.search(text)) or any(not _ACTION_ONLY.search(a) for a in asks)


_TIME_ONLY = re.compile(
    r"(?:(?:오전|오후|저녁|밤|낮|새벽)\s*)?\d{1,2}\s*시(?:\s*\d{1,2}\s*분|\s*반)?\s*(?:전)?까지"
    r"|(?:정오|자정)\s*(?:전)?까지"
)


def _time_only_deadline(text: str, ref: date) -> str | None:
    """날짜 없이 시각만 적은 요청 기한('오후 3시까지 보내 줄래?')은 수신일 당일 마감으로 본다.

    같은 문장에 요청(조치 요구·질문)이 있을 때만 인정하고, '~부터 …까지' 범위의 끝은 뺀다.
    """
    for m in _TIME_ONLY.finditer(text):
        if _RANGE_START.search(text[max(0, m.start() - 8) : m.start()]):
            continue
        start = max(text.rfind(c, 0, m.start()) for c in ".!?\n") + 1
        ends = [i for i in (text.find(c, m.end()) for c in ".!?\n") if i != -1]
        if _wants_action(text[start : min(ends) + 1 if ends else len(text)]):
            return ref.isoformat()
    return None


def _priority(mail: Mail, text: str, days_left: int | None) -> Priority:
    """규칙 순서 기반 판정.

    광고 신호가 있으면 자극적 표현·로그인/결제 단어가 있어도 LOW(낚시 방지).
    자동발송은 실제 조치 알림(장애·결제 실패·이상 로그인)일 때만 올리고, 사람이 보낸 메일은
    마감 0~2일이면 단어와 무관하게 HIGH, 그 밖에 마감·회신 요구·직함 단서가 있으면 MEDIUM.
    """
    imminent = days_left is not None and days_left <= 2
    if _PROMO.search(text):
        return Priority.LOW
    if _is_auto(mail):
        if not _CRITICAL.search(text) or _MAINTENANCE.search(text):
            return Priority.LOW
        return Priority.HIGH if imminent else Priority.MEDIUM
    action = _wants_action(text)
    if imminent:
        return Priority.HIGH
    if _URGENT.search(text) and (action or _has_title(mail)):
        return Priority.HIGH
    if days_left is not None or action or _has_title(mail):
        return Priority.MEDIUM
    return Priority.LOW


# --- 요약 -------------------------------------------------------------------

_SUBJECT_PREFIX = re.compile(r"^\s*(?:(?:re|fw|fwd|답장|전달)\s*:\s*)+", re.IGNORECASE)
_GREETING = re.compile(
    r"^(?:안녕하세요|안녕하십니까|수고\s*많으십니다|수고하십니다|좋은\s*아침"
    r"|hi\b|hello\b|dear\b|hey\b|greetings\b|good\s+(?:morning|afternoon|evening))",
    re.IGNORECASE,
)
_SIGNOFF = re.compile(
    r"^(?:감사합니다|고맙습니다|드림|올림|best\b|regards\b|thanks\b|thank\s+you\b|sincerely\b"
    r"|cheers\b|--)",
    re.IGNORECASE,
)


def _is_filler(sentence: str) -> bool:
    """인사말·자기소개·서명·호칭 줄이면 True."""
    s = sentence.strip()
    if not s or _GREETING.match(s) or _SIGNOFF.match(s):
        return True
    if len(s) <= 20 and re.search(r"(?:입니다|이에요|예요)\.?$", s):
        return True  # "홍길동입니다." 같은 자기소개
    if len(s) <= 30 and re.search(r"(?:께|님|여러분|,)$", s):
        return True  # "OO님께", "Hi Alex," 같은 호칭 줄
    return len(s) <= 15 and re.search(r"(?:드림|올림|배상)$", s) is not None


def _first_sentence(body: str) -> str:
    for line in body.splitlines():
        if len(line.strip()) <= 20 and _SIGNOFF.match(line.strip()):
            break  # 짧은 맺음말 줄 아래는 서명(이름·연락처)이다
        for sentence in re.split(r"(?<=[.!?。])\s+", line.strip()):
            if not _is_filler(sentence):
                return sentence.strip()
    return ""


def _is_korean(text: str) -> bool:
    hangul = len(re.findall(r"[가-힣]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return hangul > 0 and hangul >= latin * 0.3


def _summarize(mail: Mail, deadline: date | None) -> str:
    subject = _SUBJECT_PREFIX.sub("", mail.subject).strip()
    sentence = _first_sentence(mail.body)
    core = sentence or subject  # 리포트가 제목을 따로 보여 주므로 본문 문장이 없을 때만 제목
    suffix = ""
    if deadline is not None:
        label = "마감" if _is_korean(mail.subject + mail.body) else "due"
        suffix = f" ({label} {deadline:%m/%d})"
    room = SUMMARY_LIMIT - len(suffix)
    if len(core) > room:
        core = core[: room - 1].rstrip() + "…"
    return core + suffix


# --- 회신 초안 --------------------------------------------------------------


def _display_name(mail: Mail, korean: bool) -> str:
    name = mail.sender_name.strip() or mail.sender.split("@", 1)[0]
    if korean:
        return name if name.endswith("님") else f"{name}님"
    return name


def _reply_draft(mail: Mail, deadline: date | None) -> str:
    """사람이 고쳐 쓸 출발점. 참석·금액 같은 구체적 약속은 넣지 않고 접수·확인 수준으로만."""
    subject = _SUBJECT_PREFIX.sub("", mail.subject).strip()
    if _is_korean(mail.body):
        when = f"{deadline.month}월 {deadline.day}일까지" if deadline else "확인되는 대로"
        return "\n".join([
            f"{_display_name(mail, True)}, 안녕하세요.",
            f"보내 주신 '{subject}' 메일 잘 받았습니다.",
            f"내용을 확인해 {when} 회신드리겠습니다.",
            "감사합니다.",
        ])  # fmt: skip
    when = f"by {deadline:%b} {deadline.day}" if deadline else "as soon as I can"
    return "\n".join([
        f"Hi {_display_name(mail, False)},",
        f'Thank you for your email about "{subject}".',
        f"I will review it and get back to you {when}.",
        "Best regards,",
    ])  # fmt: skip


# --- 백엔드 -----------------------------------------------------------------


class RulesBackend:
    """정규식·날짜 계산만으로 중요도·요약·회신 초안·마감일을 만든다."""

    name = "rules"

    def analyze(self, mail: Mail) -> Result:
        ref = datetime.fromisoformat(mail.received_at).date()
        text = f"{mail.subject}\n{mail.body}"
        iso = extract_deadline(text, ref) or _time_only_deadline(text, ref)
        deadline = date.fromisoformat(iso) if iso else None
        days_left = (deadline - ref).days if deadline else None
        priority = _priority(mail, text, days_left)
        needs_reply = (
            priority is not Priority.LOW
            and not _is_auto(mail)
            and _wants_reply(text)
        )
        return Result(
            mail_id=mail.id,
            priority=priority,
            summary=_summarize(mail, deadline),
            reply_draft=_reply_draft(mail, deadline) if needs_reply else None,
            deadline=iso,
            backend=self.name,
        )
