"""보고서(docx) 생성기: `python3 tools/build_report.py [출력.docx] [--author "이름 / 학번"]`.

docs/REPORT.md를 pandoc으로 변환하면서 그림 3장(구조도·정확도 비교·발송 흐름)을 만들고
글꼴·크기·표 모양을 정한 참조 문서(reference.docx)를 입힌다.
필요: pandoc, matplotlib, python-docx (requirements.txt에는 넣지 않았다. 보고서용 도구다).
수치는 docs/eval_results.md와 같아야 하며, 빌드 전에 문서에 들어 있는지 확인한다.
이름·학번은 공개 저장소에 남기지 않도록 파일에 쓰지 않고 --author로만 받는다.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

import matplotlib
import matplotlib.font_manager

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Pt, RGBColor  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
IMG = DOCS / "img"
FONT = "맑은 고딕"
INK, MUTED, LINE, PAPER = "#1a1a1a", "#52514e", "#c8ccd0", "#f4f5f6"
ACCENT = "#1b4f9c"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]  # dataviz 기본 범주색 1~3(검증된 순서)

# docs/eval_results.md 요약 표의 값(그림 2). 문서에 같은 문자열이 있는지 확인한다.
EVAL = {
    "규칙 v1\n(정답 없이 설계)": (26 / 36, 5 / 8, 0.706),
    "규칙 v2\n(표본 내 보정)": (33 / 36, 7 / 8, 0.904),
    "로컬 LLM\n(gemma 12B)": (33 / 36, 8 / 8, 0.914),
}
EXPECTED_IN_DOC = ["26/36 (72.2%)", "5/8 (0.625)", "0.706", "33/36 (91.7%)", "7/8 (0.875)",
                   "0.904", "8/8 (1.000)", "0.914"]

# 맑은 고딕을 직접 등록한다(matplotlib 캐시에 없으면 한글이 네모로 나온다).
for _f in (Path.home() / "Library/Fonts").glob("malgun*.ttf"):
    matplotlib.font_manager.fontManager.addfont(str(_f))
plt.rcParams.update({"font.family": "Malgun Gothic", "font.size": 10, "axes.unicode_minus": False,
                     "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED,
                     "ytick.color": MUTED})


def check_numbers() -> None:
    doc = (DOCS / "eval_results.md").read_text(encoding="utf-8")
    missing = [s for s in EXPECTED_IN_DOC if s not in doc]
    if missing:
        raise SystemExit(f"docs/eval_results.md에 없는 수치: {missing}")


# ---------------------------------------------------------------- 그림

def _box(ax, x, y, w, h, title, sub="", *, fill=PAPER, edge=LINE, bold_color=INK):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.12",
                                fc=fill, ec=edge, lw=1.2))
    ax.text(x + w / 2, y + h / 2 + (0.16 if sub else 0), title, ha="center", va="center",
            fontsize=10.5, fontweight="bold", color=bold_color)
    if sub:
        ax.text(x + w / 2, y + h / 2 - 0.2, sub, ha="center", va="center", fontsize=8.5,
                color=MUTED)


def _arrow(ax, x1, y1, x2, y2):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops={"arrowstyle": "-|>", "color": MUTED, "lw": 1.3})


def fig_architecture(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=200)
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 6.2)
    ax.axis("off")
    ax.text(0.1, 5.95, "python -m mailbrief run", fontsize=9, color=ACCENT, fontweight="bold")
    _box(ax, 0.1, 4.3, 2.8, 1.3, "메일 소스", "mock · Gmail(읽기 전용)")
    _box(ax, 4.2, 4.3, 3.2, 1.3, "분류 백엔드", "규칙 · 로컬 LLM · Gemini")
    _box(ax, 8.7, 4.3, 3.2, 1.3, "리포트", ".md · .html · .json")
    _arrow(ax, 2.9, 4.95, 4.2, 4.95)
    _arrow(ax, 7.4, 4.95, 8.7, 4.95)
    ax.add_patch(FancyBboxPatch((0.1, 0.25), 11.8, 3.45, boxstyle="round,pad=0,rounding_size=0.15",
                                fc="white", ec=ACCENT, lw=1.4, ls="--"))
    ax.text(0.35, 3.4, "python -m mailbrief serve  (127.0.0.1 전용 · 토큰·Host 검사)", fontsize=9,
            color=ACCENT, fontweight="bold")
    screens = [("/", "정정 버튼"), ("/app", "메일 목록 + 채팅"), ("/settings", "AI·서명·계정"),
               ("작성 창", "답장·새 메일·첨부")]
    for i, (t, s) in enumerate(screens):
        _box(ax, 0.4 + i * 2.9, 2.0, 2.6, 1.1, t, s)
    _box(ax, 0.4, 0.5, 5.4, 1.1, "에이전트 (도구 8개)",
         "로컬 LLM(oMLX) 또는 선택한 외부 API · 실패 시 규칙",
         fill="#e8eef8", edge=ACCENT)
    _box(ax, 6.2, 0.5, 5.4, 1.1, "Gmail 발송 (기본 꺼짐)",
         "확인 → 다시확인 · 1회용 nonce · 별도 토큰",
         fill="#fdeee8", edge="#eb6834")
    _arrow(ax, 10.3, 4.3, 10.3, 3.7)  # serve는 리포트 사이드카(.json)를 읽는다
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def fig_eval(out: Path) -> None:
    metrics = ["중요도 정확도", "HIGH recall", "macro-F1"]
    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=200)
    n, width = len(EVAL), 0.24
    for i, (name, vals) in enumerate(EVAL.items()):
        xs = [m + (i - (n - 1) / 2) * (width + 0.02) for m in range(len(metrics))]
        bars = ax.bar(xs, vals, width, color=SERIES[i], label=name.replace("\n", " "), zorder=3)
        for b, v in zip(bars, vals, strict=True):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.3f}",
                    ha="center", va="bottom", fontsize=8, color=INK)
    ax.set_xticks(range(len(metrics)), metrics)
    ax.set_ylim(0, 1.12)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
    ax.grid(axis="y", color="#e6e6e6", lw=0.8, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(LINE)
    ax.tick_params(length=0)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3, frameon=False, fontsize=9)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def fig_send_flow(out: Path) -> None:
    steps = [("답장 제안", "AI가 본문만 작성"), ("적용", "작성 창에서 수정"),
             ("보내기", "내용 확인 요청"), ("확인", "받는 사람 한 번 더"),
             ("다시확인", "서버가 실제 내용 반환"), ("Gmail 발송", "nonce 1회 · 한 번만")]
    fig, ax = plt.subplots(figsize=(9.5, 1.7), dpi=200)
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 1.6)
    ax.axis("off")
    w, gap = 1.75, 0.27
    for i, (t, s) in enumerate(steps):
        x = 0.05 + i * (w + gap)
        last = i == len(steps) - 1
        _box(ax, x, 0.25, w, 1.1, t, s, fill="#fdeee8" if last else PAPER,
             edge="#eb6834" if last else LINE)
        if not last:
            _arrow(ax, x + w + 0.02, 0.8, x + w + gap - 0.02, 0.8)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- 참조 문서(스타일)

def _font(style, size, *, bold=None, color=None, name=FONT):
    style.font.name = name
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for k in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(k), name)
    for k in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        fonts.attrib.pop(qn(k), None)
    style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    if color is not None:
        style.font.color.rgb = RGBColor.from_string(color.lstrip("#"))


def _table_borders(style) -> None:
    tblpr = style.element.find(qn("w:tblPr"))
    if tblpr is None:
        tblpr = OxmlElement("w:tblPr")
        style.element.append(tblpr)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "bottom", "insideH"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "8" if edge != "insideH" else "4")
        el.set(qn("w:color"), "1A1A1A" if edge != "insideH" else "C8CCD0")
        borders.append(el)
    old = tblpr.find(qn("w:tblBorders"))
    if old is not None:
        tblpr.remove(old)
    tblpr.append(borders)


def build_reference(path: Path) -> None:
    raw = subprocess.run(["pandoc", "--print-default-data-file", "reference.docx"],
                         check=True, capture_output=True).stdout
    path.write_bytes(raw)
    doc = Document(path)
    st = doc.styles
    for name in ("Normal", "Body Text", "First Paragraph", "Compact"):
        if name in [s.name for s in st]:
            _font(st[name], 10.5, color=INK)
            pf = st[name].paragraph_format
            pf.line_spacing = 1.45
            pf.space_after = Pt(6)
    _font(st["Title"], 26, bold=True, color=INK)
    _font(st["Subtitle"], 14, color=ACCENT)
    for name in ("Author", "Date"):
        _font(st[name], 11, color=MUTED)
        st[name].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for name, size, color, before in (("Heading 1", 17, ACCENT, 22), ("Heading 2", 13, INK, 14),
                                      ("Heading 3", 11.5, INK, 10)):
        _font(st[name], size, bold=True, color=color)
        st[name].paragraph_format.space_before = Pt(before)
        st[name].paragraph_format.space_after = Pt(6)
    st["Heading 1"].paragraph_format.page_break_before = True  # 장마다 새 쪽
    for name in ("Image Caption", "Table Caption", "Caption"):
        if name in [s.name for s in st]:
            _font(st[name], 9, bold=False, color=MUTED)
            st[name].font.italic = False
            st[name].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    names = {s.name for s in st}
    for name, size, font in (("Source Code", 8.5, "Menlo"), ("Verbatim Char", 9, "Menlo")):
        if name in names:  # pandoc 기본 참조 문서에는 코드 스타일이 없을 수 있다
            _font(st[name], size, name=font)
    if "Block Text" in names:
        _font(st["Block Text"], 10, color=MUTED)
    if "Table" in names:
        _table_borders(st["Table"])
    doc.save(path)


def ask_update_fields(path: Path) -> None:
    """Word가 열 때 목차 필드를 채우도록 한다(pandoc 목차는 빈 필드로 들어간다)."""
    doc = Document(path)
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        el = OxmlElement("w:updateFields")
        el.set(qn("w:val"), "true")
        settings.append(el)
    for table in doc.tables:  # 표는 본문 폭에 맞춘다
        tblpr = table._tbl.tblPr
        width = tblpr.find(qn("w:tblW"))
        if width is None:
            width = OxmlElement("w:tblW")
            tblpr.append(width)
        width.set(qn("w:type"), "pct")
        width.set(qn("w:w"), "5000")
    doc.save(path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(DOCS / "REPORT.docx"))
    ap.add_argument("--author", default="", help="표지에 넣을 이름·학번(파일에 저장하지 않음)")
    args = ap.parse_args()
    check_numbers()
    fig_architecture(IMG / "fig_architecture.png")
    fig_eval(IMG / "fig_eval.png")
    fig_send_flow(IMG / "fig_send_flow.png")
    with tempfile.TemporaryDirectory() as tmp:
        ref = Path(tmp) / "reference.docx"
        build_reference(ref)
        cmd = ["pandoc", str(DOCS / "REPORT.md"), "-o", args.out, f"--resource-path={DOCS}",
               f"--reference-doc={ref}", "--toc", "--toc-depth=2", "-M", "toc-title=목차"]
        if args.author:
            cmd += ["-M", f"author={args.author}"]
        subprocess.run(cmd, check=True)
    ask_update_fields(Path(args.out))
    print(f"저장: {args.out}")


if __name__ == "__main__":
    main()
