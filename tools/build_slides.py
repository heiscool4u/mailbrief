"""발표자료(PPTX) 생성기: `python tools/build_slides.py [출력경로]`.

수치는 docs/eval_results.md와 같아야 한다. 빌드 전에 핵심 수치 문자열이 그 문서에
실제로 들어 있는지 확인하고, 없으면 중단한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "docs" / "mailbrief_presentation.pptx"

FONT = "맑은 고딕"
INK = RGBColor(0x1A, 0x1A, 0x1A)
GRAY = RGBColor(0x5A, 0x5F, 0x66)
LINE = RGBColor(0xC8, 0xCC, 0xD0)
PAPER = RGBColor(0xF4, 0xF5, 0xF6)
ACCENT = RGBColor(0x1B, 0x4F, 0x9C)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

# docs/eval_results.md 요약 표의 값. 아래 EXPECTED_IN_DOC가 같은 문서에 있는지 확인한다.
EXPECTED_IN_DOC = [
    "26/36 (72.2%)",
    "5/8 (0.625)",
    "0.706",
    "33/36 (91.7%)",
    "7/8 (0.875)",
    "0.904",
    "8/8 (1.000)",
    "0.914",
    "11/14",
    "13/14",
    "36/36",
]
SW, SH = Inches(13.333), Inches(7.5)
MX = Inches(0.8)


def check_numbers() -> None:
    doc = (ROOT / "docs" / "eval_results.md").read_text(encoding="utf-8")
    missing = [s for s in EXPECTED_IN_DOC if s not in doc]
    if missing:
        raise SystemExit(f"docs/eval_results.md에 없는 수치: {missing}")


def text(slide, x, y, w, h, content, *, size=18, bold=False, color=INK, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, font=FONT, line_spacing=1.15):
    """content는 문자열 또는 문단 리스트. 문단은 문자열 또는 (문자열, 옵션 dict)."""
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Emu(0)
    tf.margin_top = tf.margin_bottom = Emu(0)
    paras = content if isinstance(content, list) else [content]
    for i, item in enumerate(paras):
        s, opt = (item, {}) if isinstance(item, str) else item
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = opt.get("align", align)
        p.line_spacing = line_spacing
        if i > 0:
            p.space_before = Pt(opt.get("gap", 8))
        r = p.add_run()
        r.text = s
        r.font.name = opt.get("font", font)
        r.font.size = Pt(opt.get("size", size))
        r.font.bold = opt.get("bold", bold)
        r.font.color.rgb = opt.get("color", color)
    return box


def rect(slide, x, y, w, h, *, fill=None, line=None, line_w=1.0, shape=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(shape, x, y, w, h)
    s.shadow.inherit = False
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(line_w)
    return s


def new_slide(prs, title, number, total):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, Inches(0.22), SH, fill=ACCENT)
    text(slide, MX, Inches(0.55), SW - 2 * MX, Inches(0.9), title, size=30, bold=True)
    text(slide, SW - MX - Inches(1.5), SH - Inches(0.5), Inches(1.5), Inches(0.3),
         f"{number} / {total}", size=11, color=GRAY, align=PP_ALIGN.RIGHT)
    text(slide, MX, SH - Inches(0.5), Inches(6), Inches(0.3),
         "mailbrief · 지능형 메일 분류·요약", size=11, color=GRAY)
    return slide


def add_notes(slide, note):
    slide.notes_slide.notes_text_frame.text = note


# ---------------------------------------------------------------- 슬라이드들

def slide_title(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    rect(slide, 0, 0, Inches(0.22), SH, fill=ACCENT)
    text(slide, MX, Inches(2.2), Inches(11), Inches(1.2), "mailbrief", size=60, bold=True)
    text(slide, MX, Inches(3.55), Inches(11), Inches(0.8),
         "지능형 메일 분류·요약 에이전트", size=30, color=ACCENT, bold=True)
    text(slide, MX, Inches(4.6), Inches(11), Inches(1.2),
         ["아침에 쌓인 미확인 메일을 중요도로 나누고, 한 줄로 요약하고,",
          "마감일과 회신 초안까지 붙여 주는 업무 자동화 도구"],
         size=20, color=GRAY)
    text(slide, MX, Inches(6.5), Inches(11), Inches(0.4),
         "LLM 코딩 에이전트로 만든 도구 · 기말 과제", size=14, color=GRAY)
    add_notes(slide,
              "도구 이름과 한 줄 소개. 실제 메일이 아닌 합성 데이터로 시연한다는 점을 먼저 밝힌다.")


def slide_problem(prs, n, total):
    s = new_slide(prs, "아침 메일 확인은 \"무엇부터 답할지\" 찾는 일입니다", n, total)
    text(s, MX, Inches(1.6), Inches(11.5), Inches(0.5),
         "키워드 검색만으로는 중요도를 가를 수 없는 메일이 있습니다", size=20, color=GRAY)
    cases = [
        ("\"긴급\"이라고 쓴 광고", "급하다는 말이 잔뜩 붙었지만 조치할 것이 없다 → LOW"),
        ("정중한 문장의 마감 임박", "\"확인해 주시면 감사하겠습니다\" 뒤에 내일 오전 마감 → HIGH"),
        ("행사 날짜와 회신 기한", "회의는 27일, 참석 여부 회신은 20일까지 → 마감은 20일"),
        ("회신이 필요 없는 알림", "조치는 필요하지만 답장은 필요 없다 → 초안을 만들지 않는다"),
    ]
    x0, y0, w, h, gap = MX, Inches(2.5), Inches(5.65), Inches(1.65), Inches(0.3)
    for i, (head, body) in enumerate(cases):
        x = x0 + (w + gap) * (i % 2)
        y = y0 + (h + gap) * (i // 2)
        rect(s, x, y, w, h, fill=PAPER)
        rect(s, x, y, Inches(0.07), h, fill=ACCENT)
        text(s, x + Inches(0.3), y + Inches(0.22), w - Inches(0.5), Inches(0.4),
             head, size=19, bold=True)
        text(s, x + Inches(0.3), y + Inches(0.75), w - Inches(0.5), Inches(0.8),
             body, size=15, color=GRAY)
    add_notes(s, "합성 샘플을 만들 때 이 네 가지 난이도 장치를 일부러 넣었다. "
                 "단어 유무만으로 갈리면 규칙 분류기도 만점이 나와 LLM과 비교할 의미가 없어진다.")


def slide_architecture(prs, n, total):
    s = new_slide(prs, "구조: 소스 → 분류 백엔드 → 리포트, 각 단계는 교체 가능", n, total)
    cols = [
        ("메일 소스", ["mock (합성 JSON 40통)", "gmail (읽기 전용 OAuth)", "답장 발송은 별도 토큰"],
         "fetch_unread(limit)"),
        ("분류 백엔드", ["rules (표준 라이브러리만)", "local (OpenAI 호환 서버)",
                    "gemini (REST)"], "analyze(mail) → Result"),
        ("리포트", ["Markdown", "단독 HTML (다크 모드·인쇄)"], "정렬 · 오늘 먼저 볼 것"),
    ]
    bw, bh, gap = Inches(3.45), Inches(3.0), Inches(0.9)
    y = Inches(2.0)
    for i, (head, items, iface) in enumerate(cols):
        x = MX + (bw + gap) * i
        rect(s, x, y, bw, bh, fill=WHITE, line=INK, line_w=1.5)
        rect(s, x, y, bw, Inches(0.6), fill=INK)
        text(s, x, y, bw, Inches(0.6), head, size=18, bold=True, color=WHITE,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        text(s, x + Inches(0.25), y + Inches(0.85), bw - Inches(0.5), Inches(1.5),
             [(it, {"gap": 10}) for it in items], size=16)
        text(s, x + Inches(0.25), y + bh - Inches(0.55), bw - Inches(0.5), Inches(0.4),
             iface, size=13, color=GRAY, font="Menlo")
        if i < 2:
            arrow = rect(s, x + bw + Inches(0.15), y + bh / 2 - Inches(0.22),
                         gap - Inches(0.3), Inches(0.44), fill=ACCENT,
                         shape=MSO_SHAPE.RIGHT_ARROW)
            arrow.name = "arrow"
    text(s, MX, Inches(5.5), Inches(11.7), Inches(1.0),
         [("LLM 호출이 실패하면(타임아웃·429·응답 형식 오류) 그 메일만 규칙 결과로 대체하고, "
           "몇 통이 왜 폴백됐는지 요약에 표시합니다.", {"size": 17}),
          ("API 키는 환경변수로만 받고, 로그·예외에 남기지 않습니다.", {"size": 17, "gap": 10})],
         color=INK)
    add_notes(s, "각 단계가 서로를 모르게 해서 소스나 백엔드를 바꿔도 나머지는 그대로 돈다. "
                 "테스트 197개는 네트워크·실제 계정 없이 가짜 객체로 돌아간다.")


def slide_output(prs, n, total):
    s = new_slide(prs, "결과물: 아침에 열어 보는 한 장짜리 브리핑", n, total)
    rect(s, MX, Inches(1.75), Inches(7.7), Inches(4.75), fill=PAPER, line=LINE)
    sample = [
        ("아침 메일 브리핑 — 2026-11-16", {"size": 18, "bold": True, "font": FONT}),
        ("미확인 36통 · 높음 9건 · 보통 13건 · 낮음 14건",
         {"size": 14, "color": GRAY, "gap": 4}),
        ("오늘 먼저 볼 것", {"size": 16, "bold": True, "gap": 16}),
        ("· 기계학습 응용 과제 2 (11/16 23:59 마감)", {"size": 14, "gap": 6}),
        ("· 오늘 랩미팅 순서 변경 — 11/16", {"size": 14, "gap": 4}),
        ("· [마감 안내] 최종본(camera-ready) 제출 — 11/17", {"size": 14, "gap": 4}),
        ("높음 (HIGH) · 9통", {"size": 16, "bold": True, "gap": 16}),
        ("보낸이 · 수신 시각 · 핵심 용건 · 마감", {"size": 14, "color": GRAY, "gap": 6}),
        ("회신 초안: \"…메일 잘 받았습니다. 내용을 확인해 11월 16일까지 회신드리겠습니다.\"",
         {"size": 14, "gap": 6}),
    ]
    text(s, MX + Inches(0.3), Inches(2.0), Inches(7.1), Inches(4.3), sample)
    feats = [
        "중요도 · 한 줄 요약 · 마감일 · 회신 초안",
        "정렬: 중요도 → 마감 빠른 순 → 수신 시각",
        "색뿐 아니라 글자 라벨 병기, 본문 대비 4.5:1 이상",
        "같은 입력이면 같은 파일 (생성 시각을 넣지 않음)",
        "회신 초안은 확인·접수 수준. 리포트는 메일을 보내지 않음",
    ]
    text(s, Inches(9.0), Inches(1.75), Inches(3.6), Inches(4.8),
         [(f, {"gap": 16}) for f in feats], size=17)
    add_notes(s, "실제 out/report_2026-11-16.md를 줄여서 옮긴 화면. 데이터는 전부 합성이다.")


def picture_slide(prs, n, total, title, image, points, note):
    """왼쪽에 화면 캡처, 오른쪽에 요점."""
    s = new_slide(prs, title, n, total)
    w = Inches(8.3)
    pic = s.shapes.add_picture(str(ROOT / "docs" / "img" / image), MX, Inches(1.8), width=w)
    if pic.height > Inches(4.7):  # 세로로 긴 캡처는 높이에 맞추고 가운데 둔다
        pic.width = int(pic.width * Inches(4.7) / pic.height)
        pic.height = Inches(4.7)
        pic.left = MX + (w - pic.width) // 2
    pic.line.color.rgb = LINE
    text(s, MX + w + Inches(0.4), Inches(1.8), SW - 2 * MX - w - Inches(0.4), Inches(4.6),
         [(t, {"gap": 14}) for t in points], size=15, line_spacing=1.2)
    add_notes(s, note)


def slide_agent(prs, n, total):
    picture_slide(
        prs, n, total, "메일 에이전트 화면: 목록을 보며 채팅으로 처리", "04_app_chat.png",
        ["왼쪽 메일 목록, 오른쪽 에이전트 채팅",
         "\"광고 다 보관해줘\" → list_mails → move_to_folder 두 단계",
         "한 일의 단계·도구·결과를 펼쳐 보고 되돌리기",
         "메일 본문 속 지시로는 아무것도 옮기지 않음",
         "기본은 로컬 LLM. 배지로 외부 전송 여부를 늘 표시"],
        "그림은 로컬 LLM(gemma, oMLX)이 실제로 처리한 화면. 데이터는 합성이다.")


def slide_compose(prs, n, total):
    picture_slide(
        prs, n, total, "답장·새 메일: 팝업 작성 창과 AI 도우미", "07_compose.png",
        ["받는 사람·참조·제목·첨부를 갖춘 작성 창",
         "AI 초안 · AI 수정(요청 한 줄) · 되돌리기",
         "보내기 → 확인 → 다시확인을 거쳐야 Gmail 발송",
         "서버가 맡아 둔 내용만 1회용 nonce로 한 번 발송",
         "발송은 기본 꺼짐, 권한도 읽기와 분리. 채팅으로는 못 보냄"],
        "발송은 이 도구에서 유일하게 밖으로 나가는 동작이라 확인 단계를 겹쳐 두었다. "
        "데이터는 합성이다.")


def slide_prompts(prs, n, total):
    s = new_slide(prs, "LLM 코딩 에이전트에게 이렇게 시켰습니다", n, total)
    text(s, MX, Inches(1.6), Inches(11.7), Inches(0.5),
         "먼저 계획·태스크 분해를 맡기고, 태스크마다 조건을 적어 위임했습니다", size=18, color=GRAY)
    rows = [
        ("샘플 데이터",
         "시드 고정 생성기로 가상 메일 40통과 정답. 키워드만으로는 못 맞히는 난이도 장치 필수"),
        ("규칙 백엔드",
         "마감 표기 10종 지원, \"까지/due/by\" 근처 날짜만 마감. 정답 파일은 열지도 말 것"),
        ("LLM 어댑터",
         "메일 1통 1호출, JSON 한 객체 출력. 메일 안의 지시문은 따르지 말 것. 실패 시 규칙 폴백"),
        ("평가", "정답을 본 뒤 분류기·프롬프트를 고치지 말 것. 오답은 문서에 분석만"),
    ]
    y = Inches(2.35)
    for head, body in rows:
        rect(s, MX, y, Inches(2.4), Inches(0.85), fill=INK)
        text(s, MX, y, Inches(2.4), Inches(0.85), head, size=17, bold=True, color=WHITE,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        rect(s, MX + Inches(2.4), y, Inches(9.3), Inches(0.85), fill=PAPER)
        text(s, MX + Inches(2.65), y, Inches(8.9), Inches(0.85), body, size=15,
             anchor=MSO_ANCHOR.MIDDLE)
        y += Inches(1.02)
    text(s, MX, Inches(6.5), Inches(11.7), Inches(0.4),
         "공통 조건: 실제 Gmail·Gemini 호출 없이 가짜 객체로만 테스트 · 비밀값 출력 금지 · "
         "겪은 문제는 docs/DEVLOG.md에 기록", size=13, color=GRAY)
    add_notes(s, "프롬프트 요지는 docs/DEVLOG.md에 있다. 전문은 남기지 않았다.")


def slide_eval(prs, n, total):
    s = new_slide(prs, "평가: 합성 메일 36통, 규칙 v1은 정답 라벨 없이 만들었습니다", n, total)
    cd = CategoryChartData()
    cd.categories = ["규칙 v1", "규칙 v2(표본 내)", "로컬 gemma 12B"]
    cd.add_series("중요도 정확도 (%)", (72.2, 91.7, 91.7))
    cd.add_series("HIGH recall (%)", (62.5, 87.5, 100.0))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, MX, Inches(1.65), Inches(7.0),
                            Inches(4.4), cd)
    ch = gf.chart
    ch.has_legend = True
    ch.legend.position = XL_LEGEND_POSITION.BOTTOM
    ch.legend.include_in_layout = False
    ch.legend.font.size = Pt(13)
    ch.legend.font.name = FONT
    ch.value_axis.maximum_scale = 100
    ch.value_axis.minimum_scale = 0
    ch.value_axis.has_major_gridlines = True
    ch.value_axis.major_gridlines.format.line.color.rgb = LINE
    ch.value_axis.tick_labels.font.size = Pt(12)
    ch.category_axis.tick_labels.font.size = Pt(13)
    ch.category_axis.tick_labels.font.name = FONT
    for ser, color in zip(ch.plots[0].series, (INK, ACCENT), strict=True):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = color
    plot = ch.plots[0]
    plot.gap_width = 70
    plot.has_data_labels = True
    plot.data_labels.font.size = Pt(12)
    plot.data_labels.number_format = '0.0'
    plot.data_labels.number_format_is_linked = False
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END

    notes = [
        ("읽는 법", {"size": 19, "bold": True}),
        ("v1 26/36, v2·로컬 33/36. HIGH 8통 중 v1은 5통, 로컬은 8통을 찾았습니다.",
         {"size": 16, "gap": 8}),
        ("v2는 오답을 분석한 뒤 고친 것이라 낙관적인 수치입니다. 대표 수치는 v1입니다.",
         {"size": 16, "gap": 10}),
        ("로컬은 마감 오탐이 10건(규칙 2건). 행사 날짜·광고 종료일을 마감으로 냈습니다.",
         {"size": 16, "gap": 10}),
        ("Gemini는 36/36이 429·503·타임아웃으로 폴백돼 측정 불가로 기록했습니다.",
         {"size": 16, "gap": 10}),
    ]
    text(s, Inches(8.2), Inches(1.7), Inches(4.4), Inches(4.5), notes)
    text(s, MX, Inches(6.3), Inches(11.7), Inches(0.5),
         "v1에도 표본 1통에서 비롯한 수정이 있어 그 전에는 25/36이었습니다. "
         "정답은 같은 에이전트가 정한 기준이고 표본이 작아 일반화할 수 없습니다. "
         "상세: docs/eval_results.md", size=12, color=GRAY)
    add_notes(s, "중요도 정확도: 규칙 v1 26/36(72.2%), v2 33/36(91.7%), 로컬 33/36(91.7%). "
                 "HIGH recall: 5/8, 7/8, 8/8. macro-F1: 0.706, 0.904, 0.914. "
                 "마감 일치: 11/14, 13/14, 13/14. 수치 출처는 docs/eval_results.md.")


def slide_issues(prs, n, total):
    s = new_slide(prs, "겪은 문제와 해결", n, total)
    cards = [
        ("행사일이 마감으로 잡힘",
         "\"25일 오후 2시부터 4시까지 세미나\"의 25일이 마감으로 나왔다. 시각 표현을 지운 뒤 "
         "\"까지\"를 찾아 보호 장치가 무력화된 것이 원인. "
         "\"부터·~\"가 끼면 범위의 시작으로 보고 제외."),
        ("아무것도 검증하지 않는 테스트",
         "키 비노출 테스트의 가짜 예외에 키가 없어 구현이 키를 노출해도 통과했다. "
         "가짜 키를 넣고, 일부러 노출시키면 실패하는 것까지 확인."),
        ("점수를 올리고 싶은 유혹",
         "규칙 v1이 72.2%였지만 정답을 보며 고치면 표본 내 튜닝. v1은 그대로 두고 "
         "v2를 \"낙관적 수치\"로 표시해 둘 다 공개."),
    ]
    cw, gap = Inches(3.7), Inches(0.3)
    for i, (head, body) in enumerate(cards):
        x = MX + (cw + gap) * i
        rect(s, x, Inches(1.8), cw, Inches(4.4), fill=PAPER)
        rect(s, x, Inches(1.8), cw, Inches(0.07), fill=ACCENT)
        text(s, x + Inches(0.3), Inches(2.15), cw - Inches(0.6), Inches(0.9),
             head, size=20, bold=True)
        text(s, x + Inches(0.3), Inches(3.15), cw - Inches(0.6), Inches(2.9),
             body, size=17, color=GRAY, line_spacing=1.3)
    text(s, MX, Inches(6.4), Inches(11.7), Inches(0.4),
         "그 밖에: 일요일 수신 메일의 \"이번 주 금요일\" 과거 날짜 버그, 날짜 검증 빈틈, "
         "Gemini 호출 실패(원인 미확인). 전체는 README·DEVLOG.", size=14, color=GRAY)
    add_notes(s, "세 가지만 골랐다. 나머지는 README의 문제 해결 기록에 8건이 있다.")


def slide_limits(prs, n, total):
    s = new_slide(prs, "한계와 다음 단계", n, total)
    left = [
        ("한계", {"size": 20, "bold": True, "color": ACCENT}),
        ("합성 메일 36통뿐입니다. 실제 메일 성능은 검증하지 않았습니다.", {"gap": 14}),
        ("정답을 같은 에이전트가 정했고, \"마감 2일 남은 요청\"의 경계는 기준에 따라 갈립니다.",
         {"gap": 12}),
        ("규칙은 행사 기간을 마감으로 잡거나, \"프로모션\" 단어만으로 광고로 보는 "
         "오판이 있습니다.", {"gap": 12}),
        ("Gemini는 이번에 측정하지 못했습니다.", {"gap": 12}),
    ]
    right = [
        ("다음 단계", {"size": 20, "bold": True, "color": ACCENT}),
        ("새로 만든 메일(또는 본인 동의를 받은 메일)로 v2를 다시 평가", {"gap": 14}),
        ("Gemini 쿼터가 풀리면 같은 36통으로 재측정", {"gap": 12}),
        ("마감 판단을 LLM과 규칙이 교차 확인하는 구조 검토", {"gap": 12}),
        ("답장 발송은 기본 꺼짐, 두 번 확인 후에만 보냅니다", {"gap": 12}),
    ]
    text(s, MX, Inches(1.8), Inches(5.6), Inches(4.5), left, size=16, line_spacing=1.25)
    text(s, Inches(7.1), Inches(1.8), Inches(5.5), Inches(4.5), right, size=16, line_spacing=1.25)
    rect(s, Inches(6.7), Inches(1.9), Emu(12700), Inches(4.0), fill=LINE)
    text(s, MX, Inches(6.4), Inches(11.7), Inches(0.4),
         "저장소: github.com/heiscool4u/mailbrief · 실행: python -m mailbrief run",
         size=14, color=GRAY)
    add_notes(s, "한계를 숨기지 않고 말한다. 다음 단계는 하지 않은 일의 목록이지 약속이 아니다.")


def build(out: Path) -> None:
    check_numbers()
    prs = Presentation()
    prs.slide_width, prs.slide_height = SW, SH
    slide_title(prs)
    builders = [slide_problem, slide_architecture, slide_output, slide_agent, slide_compose,
                slide_prompts,
                slide_eval, slide_issues, slide_limits]
    total = len(builders) + 1
    for i, fn in enumerate(builders, start=2):
        fn(prs, i, total)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    print(f"저장: {out} ({total}장)")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT)
