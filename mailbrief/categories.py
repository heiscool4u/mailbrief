"""메일 카테고리 분류(규칙 기반). 중요도 분류(backends/rules.py)와는 별개다."""

import re

CATEGORIES = ("학교·연구", "업무", "금융", "광고", "알림", "기타")

# 보낸이 주소 앞부분(local part)으로 먼저 판단한다.
_LOCAL = [
    ("금융", re.compile(r"^(billing|statements?|invoice|payment|receipt)", re.I)),
    ("광고", re.compile(r"^(deals?|event|promo|marketing|sale|offers?)", re.I)),
    ("알림", re.compile(
        r"(notify|alert|no-?reply|ci-bot|bot|news(letter)?|reports?|digest)", re.I)),
]
# 보낸이 도메인
_DOMAIN = [
    ("광고", re.compile(r"(^|\.)(shop|store|onlineshop|mall)\.", re.I)),
    ("금융", re.compile(r"(^|\.)(bank|card|pay)\.", re.I)),
    ("학교·연구", re.compile(
        r"(^|\.)(univ|ac|edu|lab|dept|journal|society|workshop|library)\.", re.I)),
    ("업무", re.compile(r"(^|\.)(team|corp|company|work)\.", re.I)),
    ("알림", re.compile(r"(^|\.)(newsletter|notify|alerts?)\.", re.I)),
]
# 제목·본문 키워드(마지막 수단)
_KEYWORD = [
    ("광고", re.compile(r"(특가|할인|쿠폰|세일|신상|프로모션|\bsale\b|\bdeal|% off)", re.I)),
    ("금융", re.compile(r"(청구서|명세서|결제|납부|카드|\binvoice\b|\bstatement\b)", re.I)),
    ("학교·연구", re.compile(r"(과제|논문|강의|학과|교수|세미나|연구|\bpaper\b|\bthesis\b)", re.I)),
    ("업무", re.compile(r"(회의|프로젝트|미팅|\bmeeting\b|\bproject\b)", re.I)),
    ("알림", re.compile(r"(배송|알림|자동 발송|\bdelivered\b|\bnotification\b)", re.I)),
]


def _address(sender: str) -> str:
    """'이름 <a@b.c>' 또는 'a@b.c'에서 주소만 꺼낸다."""
    match = re.search(r"<([^>]+)>", sender)
    return (match.group(1) if match else sender).strip().lower()


def classify(item: dict) -> str:
    """사이드카 항목(sender, subject, body)을 카테고리 하나로 분류한다."""
    address = _address(item.get("sender", ""))
    local, _, domain = address.partition("@")
    for name, pattern in _LOCAL:
        if pattern.search(local):
            return name
    for name, pattern in _DOMAIN:
        if pattern.search(domain + "."):
            return name
    text = f"{item.get('subject', '')}\n{item.get('body', '')[:500]}"
    for name, pattern in _KEYWORD:
        if pattern.search(text):
            return name
    return "기타"
