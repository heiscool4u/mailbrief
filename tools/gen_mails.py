"""합성 메일 40통과 정답 라벨을 시드 고정으로 생성한다.

사용: python tools/gen_mails.py [--seed 42] [--out-dir samples]
표준 라이브러리만 쓰며 LLM·네트워크 호출은 없다. 같은 시드면 항상 같은 결과가 나온다.

기준 시각은 2026-11-16(월) 아침이다. 본문의 "오늘/내일" 같은 상대 표현은 쓰지 않고
날짜를 명시하되, "오늘"이 들어가는 메일은 11-16 00:00 이후 수신으로 제한한다(window=today).
"""

import argparse
import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
WINDOWS = {
    "any": (datetime(2026, 11, 15, 18, 0, tzinfo=KST), datetime(2026, 11, 16, 7, 50, tzinfo=KST)),
    "today": (datetime(2026, 11, 16, 0, 0, tzinfo=KST), datetime(2026, 11, 16, 7, 50, tzinfo=KST)),
}

# (표기 이름, 주소 로컬파트). 전부 흔한 이름의 가상 조합이다.
NAMES = {
    "ko": [
        ("김서연", "seoyeon.kim"), ("박지훈", "jihoon.park"), ("이도윤", "doyoon.lee"),
        ("최민서", "minseo.choi"), ("정하은", "haeun.jung"), ("강태현", "taehyun.kang"),
        ("윤서준", "seojun.yoon"), ("한지우", "jiwoo.han"), ("오세린", "serin.oh"),
        ("임재원", "jaewon.lim"), ("송유나", "yuna.song"), ("배준호", "junho.bae"),
        ("조민지", "minji.jo"), ("신우진", "woojin.shin"), ("문가은", "gaeun.moon"),
        ("권이안", "ian.kwon"),
    ],
    "en": [
        ("Daniel Moore", "daniel.moore"), ("Emily Carter", "emily.carter"),
        ("Sarah Bennett", "sarah.bennett"), ("Michael Turner", "michael.turner"),
        ("Olivia Hayes", "olivia.hayes"), ("Kevin Brooks", "kevin.brooks"),
        ("Laura Mitchell", "laura.mitchell"), ("Andrew Collins", "andrew.collins"),
        ("Grace Parker", "grace.parker"), ("Nathan Reed", "nathan.reed"),
        ("Hannah Price", "hannah.price"), ("Tom Fischer", "tom.fischer"),
    ],
}

# 시나리오. sender: ("person", 도메인, 표시이름 템플릿) 또는 ("org", 이름, 주소).
# x: 무작위로 고를 값 후보. tags: 난이도 장치(a~d)와 마감 표기(c:*) 표시.
S = []


def add(key, lang, prio, deadline, reply, sender, subjects, body, x=None,
        unread=True, window="any", tags=()):
    S.append(dict(key=key, lang=lang, prio=prio, deadline=deadline, reply=reply,
                  sender=sender, subjects=subjects, body=body, x=x or {},
                  unread=unread, window=window, tags=list(tags)))


# ---------------------------------------------------------------- HIGH
add("h_prof_revision", "ko", "HIGH", "2026-11-17", True,
    ("person", "univ.example.org", "{p} 교수"),
    ["논문 수정본 송부 요청", "수정본 확인 부탁드립니다"],
    "안녕하세요, {p}입니다.\n\n지난 면담에서 말씀드린 {sec} 부분을 반영한 논문 수정본을 "
    "11월 17일(화) 오전 10시까지 보내 주시면 감사하겠습니다. 학과 심사 위원께 전달하기 전에 "
    "제가 한 번 읽어 보려고 합니다.\n\n그림 번호와 참고문헌 형식도 함께 확인해 주세요. "
    "받는 대로 연구실에서 짧게 의견 드리겠습니다.\n\n{p} 드림",
    x={"sec": ["3장 실험 설계", "4장 결과 분석", "2장 관련 연구"]}, tags=["b", "c:한글 날짜"])

add("h_assignment_due", "ko", "HIGH", "2026-11-16", False,
    ("person", "univ.example.org", "조교 {p}"),
    ["[{course}] 과제 2 제출 마감 안내", "{course} 과제 2 (11/16 23:59 마감)"],
    "{course} 수강생 여러분께,\n\n과제 2의 제출 마감은 11/16(월) 23:59입니다. 학습관리시스템에 "
    "PDF 보고서와 소스코드 압축 파일을 함께 올려 주세요. 마감 이후 제출은 하루 단위로 20%씩 "
    "감점되며 지연 제출 사유서는 받지 않습니다.\n\n제출 후에는 업로드 확인 화면을 저장해 "
    "두시기 바랍니다.\n\n조교 {p}",
    x={"course": ["데이터마이닝 특론", "기계학습 응용", "소프트웨어 공학 특론"]}, tags=["c:11/16 슬래시"])

add("h_gpu_disk", "ko", "HIGH", "2026-11-16", False,
    ("org", "서버 모니터링", "alert@monitor.example.net"),
    ["[장애] gpu-node-{n} 디스크 사용률 {pct}%"],
    "모니터링 시스템이 자동으로 발송한 알림입니다.\n\n- 대상: gpu-node-{n} (연구실 학습 서버)\n"
    "- 항목: /data 디스크 사용률 {pct}%\n- 임계값: 95%\n\n사용률이 100%에 도달하면 실행 중인 학습 "
    "작업이 모두 중단됩니다. 오늘 {t}에 예정된 재학습 작업이 있으니 그 전에 불필요한 "
    "체크포인트를 정리해 주세요.\n\n연구실 서버 관리 담당",
    x={"n": ["02", "03", "05"], "pct": ["97", "98", "99"], "t": ["오전 10시", "오전 11시"]},
    unread=False, window="today")

add("h_senior_slides", "ko", "HIGH", "2026-11-16", True,
    ("person", "lab.example.org", "{p}"),
    ["랩미팅 발표 자료 공유 부탁", "오늘 랩미팅 순서 변경"],
    "안녕,\n\n교수님이 오늘 랩미팅 앞부분에서 네 결과를 먼저 보고 싶다고 하셔서 발표 순서를 "
    "바꿨어. 오후 2시까지 발표 자료를 공유 폴더에 올려 줄 수 있을까? 미완성이어도 괜찮으니 "
    "현재 실험 결과 그래프만 들어 있으면 돼.\n\n올리고 나서 답장으로 한 줄만 남겨 줘.\n\n{p}",
    window="today")

add("h_bill_due", "ko", "HIGH", "2026-11-17", False,
    ("org", "Cloud Provider Inc. 청구팀", "billing@cloudprovider.example.com"),
    ["11월 청구서 납부 안내"],
    "안녕하세요, 고객님.\n\n11월 이용분 청구서의 자동 결제가 승인되지 않았습니다.\n\n- 청구 금액: {amt}원\n"
    "- 납부 기한: 2026-11-17\n- 결제 수단: 등록된 카드 (한도 초과 또는 유효기간 만료)\n\n"
    "납부 기한까지 결제 수단을 변경하거나 다시 결제해 주시기 바랍니다. "
    "기한 내 납부되지 않으면 11월 18일부터 일부 서비스 이용이 제한될 수 있습니다.\n\n"
    "감사합니다.\nCloud Provider Inc. 청구팀",
    x={"amt": ["38,400", "52,900", "127,000"]}, tags=["b", "c:ISO"])

add("h_build_fail", "en", "HIGH", "2026-11-17", False,
    ("org", "Build Notifier", "ci-bot@builds.example.net"),
    ["[FAILED] release/{ver} pipeline #{n} - deploy-staging"],
    "Pipeline #{n} for branch release/{ver} failed at stage deploy-staging.\n\n"
    "Failed jobs: integration-tests (3 failed), deploy-staging (skipped)\nTriggered by: nightly schedule\n\n"
    "The release branch is frozen at 09:00 on 2026-11-17, and the release cannot be tagged while the "
    "pipeline is red. Please check the failing tests and push a fix before then.\n\n"
    "This is an automated message from the build system. Replies are not monitored.",
    x={"ver": ["1.8", "2.1", "0.9"], "n": ["4172", "4188", "4203"]}, tags=["c:ISO"])

add("h_form_polite", "en", "HIGH", "2026-11-17", True,
    ("person", "dept.example.org", "{p}"),
    ["Signed form for the lab access renewal"],
    "Hello,\n\nI'm following up on the lab access renewal. Could you send me the signed form by "
    "12:00 on Tuesday, November 17? The department office submits the whole batch to building "
    "security that afternoon, and forms that arrive after that go into the next cycle in January.\n\n"
    "A scanned copy is fine. Thank you very much for your help.\n\nBest regards,\n{p}\nDepartment Office",
    tags=["b"])

add("h_review_due", "en", "HIGH", "2026-11-17", False,
    ("person", "workshop.example.org", "{p} (Program Chair)"),
    ["Review for submission #{n} due Nov 17"],
    "Dear reviewer,\n\nThank you for agreeing to review submission #{n}. Reviews are due by "
    "2026-11-17 23:59 AoE, and decisions go out to the authors on November 19. Please submit "
    "through the review system.\n\nNo reply is needed if you will submit on time. If you cannot "
    "finish, please tell me as early as you can so that I can reassign the paper.\n\nBest,\n{p}\nProgram Chair",
    x={"n": ["57", "112", "204"]}, tags=["c:ISO"])

add("h_camera_ready", "ko", "HIGH", "2026-11-17", False,
    ("org", "학회 사무국", "office@society.example.org"),
    ["[마감 안내] 최종본(camera-ready) 제출"],
    "발표 논문 저자 여러분께\n\n채택 논문의 최종본(camera-ready)은 11월 17일 오후 5시까지 제출 "
    "시스템에 업로드해 주셔야 논문집에 수록됩니다. 저작권 이양 동의서도 같은 시스템에서 "
    "서명해 주세요.\n\n마감 이후에는 수정이 어려우니 기한을 지켜 주시고, 파일명과 저자 정보를 "
    "다시 확인해 주시기 바랍니다.\n\n학회 사무국", tags=["c:한글 날짜"])

# ---------------------------------------------------------------- MEDIUM
add("m_prof_meeting", "ko", "MEDIUM", "2026-11-20", True,
    ("person", "univ.example.org", "{p} 교수"),
    ["다음 면담 일정 문의"],
    "안녕하세요, {p}입니다.\n\n다음 개별 면담을 다음 주 화요일이나 수요일 오후로 잡으려고 합니다. "
    "가능한 시간대를 이번 주 금요일까지 알려 주세요. 연구 진행 상황과 학위논문 일정을 "
    "함께 이야기하면 좋겠습니다.\n\n{p} 드림", tags=["c:이번 주 금요일"])

add("m_team_meeting", "ko", "MEDIUM", "2026-11-18", True,
    ("person", "team.example.net", "{p}"),
    ["팀 프로젝트 중간 점검 회의 (11/19 목)"],
    "안녕하세요, 팀원 여러분.\n\n중간 발표 전에 역할 분담을 맞춰 보려고 11/19(목) 저녁 {t}에 회의를 "
    "잡았습니다. 장소는 {room} 스터디룸이고, 온라인으로 참여하고 싶으신 분은 알려 주세요.\n\n"
    "참석 가능 여부를 11/18(수)까지 이 메일에 답장으로 남겨 주시면 확정하겠습니다.\n\n{p}",
    x={"t": ["7시", "8시"], "room": ["B-304", "A-212", "C-101"]}, tags=["c:11/18 슬래시"])

add("m_seminar_swap", "ko", "MEDIUM", None, True,
    ("person", "lab.example.org", "{p}"),
    ["랩 세미나 발표 순서 조율"],
    "안녕하세요, {p}입니다.\n\n다음 주 월요일 랩 세미나 발표자를 정하고 있어요. {q} 님이 학회 준비 "
    "때문에 어렵다고 해서, 혹시 대신 발표해 주실 수 있는지 여쭤봅니다. 어려우시면 편하게 "
    "말씀해 주세요. 다른 분께 부탁드려 볼게요.\n\n감사합니다.\n{p}")

add("m_question_hw", "ko", "MEDIUM", None, True,
    ("person", "univ.example.org", "{p}"),
    ["과제 3번 질문"],
    "선배님, 안녕하세요. {p}입니다.\n\n과제 3번에서 검증 데이터를 따로 나누라는 건지 교차검증을 "
    "쓰라는 건지 헷갈려서요. 선배님은 어떻게 이해하셨는지 알려 주실 수 있을까요? "
    "시간 나실 때 답장 주시면 됩니다.", unread=False)

add("m_reviewer_request", "ko", "MEDIUM", "2026-11-18", True,
    ("person", "journal.example.org", "{p} 편집위원"),
    ["논문 심사 의뢰드립니다"],
    "안녕하세요, 편집위원 {p}입니다.\n\n투고 논문 1편(주제: {topic})의 심사를 부탁드리고자 "
    "연락드립니다. 수락 여부를 2026-11-18까지 알려 주시면 일정에 맞춰 원고를 보내 드리겠습니다. "
    "심사 기간은 수락 후 3주입니다.\n\n바쁘신 중에 죄송합니다. 검토 부탁드립니다.\n\n{p} 드림",
    x={"topic": ["차량 CAN 통신 이상 탐지", "전기차 배터리 열화 예측", "정비 기록 텍스트 분류"]},
    tags=["c:ISO"])

add("m_project_topic", "ko", "MEDIUM", "2026-11-18", True,
    ("person", "univ.example.org", "{p} 교수"),
    ["[{course}] 기말 프로젝트 주제 등록"],
    "{course} 수강생 여러분께,\n\n기말 프로젝트 주제는 학과 시스템에 등록하기 전에 저의 확인을 받아야 "
    "합니다. 주제와 한 줄 개요를 11월 18일 오후 5시까지 이 메일로 보내 주세요. 확인한 뒤 "
    "등록해도 되는지 답장으로 알려 드리겠습니다.\n\n{p}",
    x={"course": ["데이터마이닝 특론", "기계학습 응용", "소프트웨어 공학 특론"]}, tags=["c:한글 날짜"])

add("m_study_place", "ko", "MEDIUM", None, True,
    ("person", "team.example.net", "{p}"),
    ["이번 주 스터디 장소 변경"],
    "안녕하세요, {p}입니다.\n\n이번 주 스터디를 {room}에서 하려고 하는데 괜찮으신가요? 참석 가능하신 "
    "분은 답장 부탁드려요. 간식은 제가 준비할게요.",
    x={"room": ["도서관 3층 스터디룸", "학생회관 2층 라운지", "공학관 B-204"]})

add("m_equipment", "ko", "MEDIUM", None, True,
    ("person", "lab.example.org", "{p}"),
    ["장비 예약 시간 겹침 문의"],
    "선배님, 다음 주 수요일 오후에 3D 프린터 예약이 겹쳐서요. 제가 오전으로 옮겨도 괜찮은지 "
    "의견 주세요. 출력물이 많이 큰 건 아니라서 오전에 끝낼 수 있을 것 같아요.\n\n{p} 올림")

add("m_parcel_ask", "ko", "MEDIUM", None, True,
    ("person", "univ.example.org", "행정실 {p}"),
    ["연구동 택배 수령 문의"],
    "안녕하세요, 행정실 {p}입니다.\n\n연구실 앞으로 큰 상자가 하나 도착했는데 받으실 분이 계신지 "
    "확인 부탁드립니다. 본인 물품이 맞으면 언제 찾으러 오실 수 있는지 회신 주세요. "
    "보관 공간이 좁아서 다음 주까지만 보관할 수 있습니다.")

add("e_project_sync", "en", "MEDIUM", None, True,
    ("person", "team.example.net", "{p}"),
    ["Project sync - Thursday 3 PM?"],
    "Hi all,\n\nI'd like to set up a project sync on Thursday, November 19 at 3 PM in room {room}. "
    "We'll go over the pilot results and decide who takes which section of the report.\n\n"
    "Could you reply to let me know whether you can make it? If Thursday doesn't work, "
    "please suggest another slot.\n\nThanks,\n{p}", x={"room": ["B-304", "A-212", "C-101"]})

add("e_abstract_review", "en", "MEDIUM", "2026-11-18", True,
    ("person", "lab.example.org", "{p}"),
    ["Draft abstract - could you take a look?"],
    "Hi,\n\nI've finished a first draft of the abstract for the workshop and put it in our shared "
    "folder. Could you review it and send comments by Nov 18? Nothing is happening before that, "
    "so take your time. I mostly want to check the framing of the second paragraph.\n\nThanks,\n{p}",
    tags=["c:by Nov 18"])

add("e_labmeeting_slot", "en", "MEDIUM", None, True,
    ("person", "lab.example.org", "{p}"),
    ["Lab meeting schedule for next week"],
    "Hi everyone,\n\nWhich slot works best for you next week: Mon 10:00, Tue 14:00, or Wed 16:00? "
    "I'll go with whatever the majority picks and send the invite afterwards.\n\n{p}")

add("e_dataset_license", "en", "MEDIUM", None, True,
    ("person", "univ.example.org", "{p}"),
    ["Question about the dataset license"],
    "Hi,\n\nI'm reading the terms of the benchmark dataset we plan to use, and I can't tell whether "
    "redistributing derived annotations is allowed. Have you dealt with this before? Any pointers "
    "would help.\n\nThanks,\n{p}")

add("e_checkin", "en", "MEDIUM", None, True,
    ("person", "univ.example.org", "Prof. {p}"),
    ["How is the experiment going?"],
    "Hello,\n\nJust checking in. Did the second run finish? If you have a short update, send it when "
    "you can. We can go through the details at our next meeting.\n\nBest,\n{p}")

add("e_dinner_rsvp", "en", "MEDIUM", "2026-11-20", True,
    ("person", "workshop.example.org", "{p}"),
    ["Workshop dinner - RSVP"],
    "Dear participants,\n\nThe workshop dinner will be held on Saturday, November 21 at 7 PM at a "
    "restaurant near the venue. Please let us know by Friday (Nov 20) whether you will join, and "
    "tell us about any dietary restrictions.\n\nBest regards,\n{p}\nOrganizing Committee",
    tags=["c:by Friday"])

# ---------------------------------------------------------------- LOW
add("l_ad_urgent_ko", "ko", "LOW", None, False,
    ("org", "알뜰장터", "event@shop.example.com"),
    ["[긴급] 오늘 자정 마감! 겨울 아우터 최대 70% 특가"],
    "오늘 자정까지만 진행되는 마지막 특가!\n마감 임박 상품은 재고가 소진되면 바로 종료됩니다.\n\n"
    "▶ 패딩 · 코트 최대 70% 할인\n▶ 쿠폰 코드: WINTER{n}\n▶ 오늘까지 결제 시 무료배송\n\n"
    "지금 바로 확인하세요.\n\n※ 본 메일은 광고성 정보입니다. 수신을 원하지 않으시면 하단의 "
    "수신거부를 눌러 주세요.", x={"n": ["20", "30", "50"]}, window="today", tags=["a"])

add("l_ad_lastchance_en", "en", "LOW", None, False,
    ("org", "Online Shop", "deals@onlineshop.example.com"),
    ["Last chance: early access ends tonight"],
    "Hi there,\n\nYour early access to our winter sale ends tonight at midnight. Don't miss out on up to "
    "60% off coats, boots and home essentials. Act now before everything sells out!\n\n"
    "You are receiving this email because you subscribed to Online Shop updates. Unsubscribe anytime.",
    window="today", tags=["a"])

add("l_webinar_ko", "ko", "LOW", None, False,
    ("org", "데이터 커뮤니티 뉴스", "news@datacommunity.example.org"),
    ["[마감 임박] 얼리버드 웨비나 신청, 이번 주 금요일까지"],
    "안녕하세요, 데이터 커뮤니티입니다.\n\n12월 온라인 웨비나의 얼리버드 신청이 이번 주 금요일에 "
    "마감됩니다. 마감 후에는 정가로 안내되며 선착순으로 자리가 정해집니다.\n\n"
    "- 주제: 현장 데이터 라벨링 실무\n- 시간: 12월 3일 저녁 8시\n\n"
    "※ 본 메일은 구독자에게 발송되는 뉴스레터입니다.", tags=["a"])

add("l_trial_en", "en", "LOW", None, False,
    ("org", "Notes App Team", "no-reply@notesapp.example.com"),
    ["URGENT: Your free trial ends today"],
    "Your free trial of Notes App Premium ends today. Upgrade now to keep unlimited notebooks, "
    "offline sync and priority support. This offer expires today, so don't wait.\n\n"
    "If you do nothing, your account will switch to the free plan automatically.\n\n"
    "Notes App Team", window="today", tags=["a"])

add("l_fyi_schedule_ko", "ko", "LOW", None, False,
    ("org", "연구실 행정", "admin@lab.example.org"),
    ["[참고] 11월 랩미팅 일정 변경 안내"],
    "안녕하세요. 연구실 행정입니다.\n\n11월 {day} 랩미팅 시간이 오후 3시에서 4시로 변경되었습니다. "
    "장소는 동일합니다. 이미 공용 캘린더에 반영해 두었으니 별도 회신은 필요하지 않습니다. "
    "참고만 부탁드립니다.", x={"day": ["19일", "20일"]}, tags=["d"])

add("l_fyi_notes_en", "en", "LOW", None, False,
    ("person", "team.example.net", "{p}"),
    ["Meeting notes from Friday (FYI)"],
    "Hi all,\n\nAttaching the notes from Friday's meeting for your records. Nothing needs to be done "
    "from your side, and no reply is necessary. The action items are already assigned in the tracker.\n\n{p}",
    tags=["d"])

add("l_ship_start_ko", "ko", "LOW", None, False,
    ("org", "Parcel Delivery Service", "notify@parcel.example.net"),
    ["[배송 시작] 주문하신 상품이 출발했습니다"],
    "고객님의 상품이 배송 중입니다.\n\n- 운송장 번호: {trk}\n- 배송 예정: 11월 17일\n- 수령 장소: 문 앞\n\n"
    "배송 현황은 앱에서 확인할 수 있습니다. 본 메일은 발신 전용입니다.",
    x={"trk": ["5821 3390 4417", "5821 3391 0285", "5821 3392 7746"]})

add("l_ship_done_en", "en", "LOW", None, False,
    ("org", "Parcel Delivery Service", "notify@parcel.example.net"),
    ["Your package was delivered"],
    "Your package (tracking no. {trk}) was delivered on November 15 at 14:32 and left at the front "
    "door. You can see the delivery photo in the app.\n\nThis is an automated message. Please do not reply.",
    x={"trk": ["QP48210937", "QP48215502", "QP48219966"]})

add("l_bank_stmt_ko", "ko", "LOW", None, False,
    ("org", "Example Bank 알림", "statement@bank.example.com"),
    ["11월 입출금 거래 명세서 발급 안내"],
    "11월 거래 명세서가 발급되었습니다. 인터넷뱅킹 > 명세서 메뉴에서 확인하실 수 있습니다.\n"
    "보안을 위해 이 메일에는 거래 내역이 포함되어 있지 않습니다.\n\n본 메일은 발신 전용입니다.")

add("l_card_stmt_en", "en", "LOW", None, False,
    ("org", "Example Card Services", "statements@card.example.com"),
    ["Your November statement is ready"],
    "Your statement is now available online.\n\nStatement balance: ${amt}\nAutopay date: December 5\n\n"
    "Your balance will be paid in full by autopay, so no action is required. You can review the "
    "transactions after signing in.\n\nExample Card Services",
    x={"amt": ["412.60", "238.15", "689.00"]}, unread=False)

add("l_dept_news_ko", "ko", "LOW", None, False,
    ("org", "학과 소식지", "newsletter@dept.example.org"),
    ["[학과 소식] 11월 셋째 주"],
    "이번 주 학과 소식을 전해 드립니다.\n\n1. 대학원 간담회: 11월 25일 오후 4시, 세미나실\n"
    "2. 장학금 수혜자 명단이 게시판에 공지되었습니다.\n3. 겨울학기 수강 신청 안내는 다음 호에 싣겠습니다.\n\n"
    "수신을 원하지 않으시면 회신 대신 하단의 수신거부를 눌러 주세요.", unread=False)

add("l_digest_en", "en", "LOW", None, False,
    ("org", "Weekly Newsletter", "hello@newsletter.example.com"),
    ["This week's top reads"],
    "Good morning,\n\nHere are this week's most-read stories:\n\n1. Why small teams ship faster\n"
    "2. A beginner's guide to reading research papers\n3. Ten keyboard shortcuts worth learning\n\n"
    "You're receiving this because you subscribed to the Weekly Newsletter. Unsubscribe anytime.")

add("l_ad_new_ko", "ko", "LOW", None, False,
    ("org", "온라인 쇼핑몰", "hello@shop.example.com"),
    ["겨울 신상 입고! 회원님을 위한 추천"],
    "안녕하세요, 온라인 쇼핑몰입니다.\n\n새로 들어온 겨울 신상품을 소개해 드립니다. 최근 본 상품과 비슷한 "
    "스타일을 모았어요.\n\n- 기모 후드 집업\n- 울 블렌드 머플러\n- 방수 러닝화\n\n"
    "※ 광고성 정보 수신에 동의하신 분께 발송되었습니다.")

add("l_usage_en", "en", "LOW", None, False,
    ("org", "Cloud Provider Inc.", "reports@cloudprovider.example.com"),
    ["Your October usage summary"],
    "Hello,\n\nHere is your monthly usage summary.\n\nCompute hours: 214\nStorage: 85 GB\n"
    "Total charge: ${amt}\n\nThis amount was already charged to your card on November 1. No action "
    "is required.\n\nCloud Provider Inc.", x={"amt": ["18.40", "23.75", "31.20"]})

add("l_sub_renewed_ko", "ko", "LOW", None, False,
    ("org", "스트리밍 서비스 구독 안내", "billing@streaming.example.com"),
    ["구독이 자동 갱신되었습니다"],
    "월간 이용권이 갱신되었습니다.\n\n- 결제 금액: {amt}원\n- 다음 결제일: 12월 15일\n\n"
    "해지하시려면 설정 > 구독 관리에서 변경하실 수 있습니다. 본 메일은 발신 전용입니다.",
    x={"amt": ["9,900", "11,900", "13,500"]})

add("l_library_ko", "ko", "LOW", None, False,
    ("org", "대학원 도서관", "library@univ.example.org"),
    ["기말 기간 열람실 연장 운영 안내"],
    "대학원 도서관입니다.\n\n기말 시험 기간 동안 열람실을 연장 운영합니다.\n\n- 기간: 12월 7일 ~ 12월 18일\n"
    "- 운영 시간: 오전 8시 ~ 밤 12시\n\n이용에 참고해 주시기 바랍니다.")


def build(seed):
    rng = random.Random(seed)
    pools = {lang: rng.sample(names, len(names)) for lang, names in NAMES.items()}
    mails, labels, meta = [], {}, []
    for s in S:
        lang = s["lang"]
        ctx = {k: rng.choice(v) for k, v in sorted(s["x"].items())}
        kind = s["sender"]
        if kind[0] == "person":
            name, local = pools[lang].pop()
            sender_name = kind[2].format(p=name)
            sender = f"{local}@{kind[1]}"
            ctx["p"] = name
        else:
            sender_name, sender = kind[1], kind[2]
        q = rng.choice([n for n, _ in NAMES[lang] if n != ctx.get("p")])
        ctx["q"] = q
        subject = rng.choice(s["subjects"]).format(**ctx)
        start, end = WINDOWS[s["window"]]
        when = start + timedelta(minutes=rng.randrange(int((end - start).total_seconds() // 60) + 1))
        mails.append(dict(sender=sender, sender_name=sender_name, subject=subject,
                          body=s["body"].format(**ctx), received_at=when.isoformat(),
                          is_unread=s["unread"]))
        meta.append(dict(s, when=when))
    order = sorted(range(len(mails)), key=lambda i: (meta[i]["when"], meta[i]["key"]))
    out, tag_log = [], []
    for n, i in enumerate(order, 1):
        mid = f"m{n:03d}"
        out.append({"id": mid, **mails[i]})
        s = meta[i]
        labels[mid] = {"priority": s["prio"], "deadline": s["deadline"], "needs_reply": s["reply"]}
        tag_log.append((s["lang"], s["prio"], s["unread"], s["tags"]))
    return out, labels, tag_log


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def print_summary(mails, labels, tag_log):
    prio = Counter(v["priority"] for v in labels.values())
    lang = Counter(t[0] for t in tag_log)
    print(f"총 {len(mails)}통 (읽음 {sum(1 for m in mails if not m['is_unread'])}통)")
    print(f"{'':8}{'ko':>5}{'en':>5}{'합계':>6}")
    for p in ("HIGH", "MEDIUM", "LOW"):
        ko = sum(1 for t in tag_log if t[1] == p and t[0] == "ko")
        en = sum(1 for t in tag_log if t[1] == p and t[0] == "en")
        print(f"{p:8}{ko:>5}{en:>5}{prio[p]:>6}")
    print(f"{'합계':8}{lang['ko']:>5}{lang['en']:>5}{len(mails):>6}")
    tags = Counter(g for t in tag_log for g in t[3])
    print("난이도 장치:", ", ".join(f"{k}={v}" for k, v in sorted(tags.items())))


def main():
    ap = argparse.ArgumentParser(description="합성 메일과 정답 라벨 생성")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out-dir", default="samples")
    args = ap.parse_args()
    mails, labels, tag_log = build(args.seed)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "mails.json", mails)
    write_json(out / "labels.json", labels)
    print_summary(mails, labels, tag_log)


if __name__ == "__main__":
    main()
