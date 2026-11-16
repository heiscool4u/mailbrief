import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import pytest

from mailbrief.models import Mail, Priority, Result
from mailbrief.report import render_reports

DAY = date(2026, 11, 16)
XSS = "<script>alert(1)</script>"


def make(
    mail_id: str,
    priority: Priority,
    *,
    subject: str = "제목",
    body: str = "본문",
    received_at: str = "2026-11-16T08:00:00+09:00",
    deadline: str | None = None,
    draft: str | None = None,
    summary: str = "요약",
    unread: bool = True,
) -> tuple[Mail, Result]:
    mail = Mail(
        id=mail_id,
        sender=f"{mail_id}@example.com",
        sender_name="홍길동",
        subject=subject,
        body=body,
        received_at=received_at,
        is_unread=unread,
    )
    result = Result(
        mail_id=mail_id,
        priority=priority,
        summary=summary,
        reply_draft=draft,
        deadline=deadline,
        backend="rules",
    )
    return mail, result


def render(pairs, tmp_path: Path):
    md, html = render_reports(pairs, tmp_path / "out", DAY, "mock(합성 데이터)", "rules")
    return md.read_text(encoding="utf-8"), html.read_text(encoding="utf-8")


def test_creates_both_files(tmp_path):
    md, html = render_reports([make("a", Priority.HIGH)], tmp_path / "new" / "dir", DAY, "s", "b")
    assert md.name == "report_2026-11-16.md"
    assert html.name == "report_2026-11-16.html"
    assert md.parent == html.parent == tmp_path / "new" / "dir"
    assert md.is_file() and html.is_file()


def test_header_counts_and_labels(tmp_path):
    pairs = [
        make("a", Priority.HIGH),
        make("b", Priority.MEDIUM, unread=False),
        make("c", Priority.LOW),
    ]
    md, html = render(pairs, tmp_path)
    for text in (md, html):
        assert "아침 메일 브리핑 — 2026-11-16" in text
        assert "미확인 2통" in text
        assert "높음 1건" in text and "보통 1건" in text and "낮음 1건" in text
        assert "mock(합성 데이터)" in text
        assert "발송 전 사람이 확인해야 한다" in text


def test_sort_priority_deadline_received(tmp_path):
    pairs = [
        make("low", Priority.LOW, subject="S-low"),
        make("h-late", Priority.HIGH, subject="S-h-late", deadline="2026-11-20"),
        make("h-none-early", Priority.HIGH, subject="S-h-none-early",
              received_at="2026-11-16T06:00:00+09:00"),
        make("h-soon", Priority.HIGH, subject="S-h-soon", deadline="2026-11-17"),
        make("m2", Priority.MEDIUM, subject="S-m2", received_at="2026-11-16T09:00:00+09:00"),
        make("m1", Priority.MEDIUM, subject="S-m1", received_at="2026-11-15T22:00:00+09:00"),
        make("h-none-late", Priority.HIGH, subject="S-h-none-late",
              received_at="2026-11-16T07:00:00+09:00"),
    ]
    md, _ = render(pairs, tmp_path)
    body = md.split("## 높음")[1]
    order = re.findall(r"^### (S-\S+)", body, flags=re.M)
    assert order == [
        "S-h-soon", "S-h-late", "S-h-none-early", "S-h-none-late", "S-m1", "S-m2", "S-low",
    ]


def test_sort_compares_timezones_correctly(tmp_path):
    pairs = [
        make("a", Priority.LOW, subject="S-a", received_at="2026-11-16T10:00:00+09:00"),
        make("b", Priority.LOW, subject="S-b", received_at="2026-11-16T00:30:00+00:00"),
    ]
    md, _ = render(pairs, tmp_path)
    assert md.index("S-b") < md.index("S-a")


def test_empty_list(tmp_path):
    md, html = render([], tmp_path)
    for text in (md, html):
        assert "미확인 0통" in text
        assert "급한 메일 없음" in text
    assert '<p class="empty">메일 없음</p>' in html
    assert "\n메일 없음\n" in md


def test_no_high_says_no_urgent(tmp_path):
    md, html = render([make("a", Priority.MEDIUM)], tmp_path)
    assert "급한 메일 없음" in md and "급한 메일 없음" in html


def test_urgent_block_lists_high_with_deadline(tmp_path):
    pairs = [make("a", Priority.HIGH, subject="S-a", summary="제출 요청", deadline="2026-11-17")]
    md, html = render(pairs, tmp_path)
    assert "급한 메일 없음" not in md
    assert "S-a** — 제출 요청 (마감 2026-11-17)" in md
    assert "(마감 2026-11-17)" in html


def test_reply_draft_md_quote_html_details(tmp_path):
    pairs = [make("a", Priority.HIGH, draft="안녕하세요.\n\n확인했습니다.")]
    md, html = render(pairs, tmp_path)
    assert "> 안녕하세요.\n>\n> 확인했습니다." in md
    assert "<details>" in html and "확인했습니다." in html
    md2, html2 = render([make("b", Priority.HIGH)], tmp_path)
    assert "회신 초안" not in md2 and "<details>" not in html2


def test_html_escapes_untrusted_input(tmp_path):
    pairs = [
        make(
            "a",
            Priority.HIGH,
            subject=XSS,
            body=XSS,
            summary=XSS,
            draft=XSS,
            deadline=XSS,
        )
    ]
    pairs[0] = (
        Mail(**{**pairs[0][0].__dict__, "sender_name": XSS}),
        pairs[0][1],
    )
    _, html = render(pairs, tmp_path)
    assert "<script>" not in html
    assert "alert(1)" in html  # 텍스트로는 남는다
    assert "&lt;script&gt;" in html


def test_html_has_no_script_elements(tmp_path):
    _, html = render([make("a", Priority.HIGH, subject=XSS, draft=XSS)], tmp_path)

    class Tags(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tags = []

        def handle_starttag(self, tag, attrs):
            self.tags.append(tag)

    parser = Tags()
    parser.feed(html)
    assert "script" not in parser.tags


def test_md_structure_protected(tmp_path):
    subject = "분기 | 보고\n# 가짜 제목\n- 항목"
    md, _ = render([make("a", Priority.HIGH, subject=subject, summary="a|b\nc")], tmp_path)
    assert "### 분기 \\| 보고 # 가짜 제목 - 항목" in md
    assert "\n# 가짜 제목" not in md
    assert "핵심 용건: a\\|b c" in md
    assert len(re.findall(r"^# ", md, flags=re.M)) == 1
    md2, _ = render([make("b", Priority.LOW, subject=XSS, draft=XSS)], tmp_path)
    assert not re.search(r"(?<!\\)<", md2.replace("\\\\", ""))


def test_deterministic(tmp_path):
    pairs = [
        make("a", Priority.HIGH, deadline="2026-11-17", draft="초안"),
        make("b", Priority.LOW),
    ]
    first = render(pairs, tmp_path / "one")
    second = render(pairs, tmp_path / "two")
    assert first == second


def test_html_no_external_references(tmp_path):
    pairs = [
        make("a", Priority.HIGH, body="https://evil.example.com/x", subject="http://example.com"),
    ]
    _, html = render(pairs, tmp_path)
    assert not re.search(r"""(?:href|src|action)\s*=\s*["']?\s*(?:https?:)?//""", html, re.I)
    assert not re.search(r"@import|url\(\s*[\"']?(?:https?:)?//", html, re.I)
    assert "<link" not in html and "<img" not in html and "<iframe" not in html


def test_mismatched_pair_rejected(tmp_path):
    mail, _ = make("a", Priority.HIGH)
    _, other = make("b", Priority.HIGH)
    with pytest.raises(ValueError):
        render_reports([(mail, other)], tmp_path, DAY, "s", "b")


def test_works_from_other_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    md, html = render_reports([make("a", Priority.HIGH)], tmp_path / "o", DAY, "s", "b")
    assert md.is_file() and html.is_file()


def test_html_print_shows_draft_outside_details(tmp_path):
    _, html = render([make("a", Priority.HIGH, draft="초안 본문")], tmp_path)
    outside = re.sub(r"<details>.*?</details>", "", html, flags=re.S)
    assert re.search(r'<div class="print-draft">.*초안 본문.*</div>', outside, flags=re.S)
    assert "details { display: none; }" in html
