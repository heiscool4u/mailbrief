"""명령행 진입점: python -m mailbrief {run,eval}."""

import argparse
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone

from mailbrief.backends.llm import LLMBackend
from mailbrief.backends.rules import RulesBackend
from mailbrief.models import Mail, Priority, Result
from mailbrief.report import render_reports
from mailbrief.sources.mock import MockSource

_DATE_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}")
SOURCE_LABELS = {"mock": "mock(합성 데이터)", "gmail": "Gmail(읽기 전용)"}


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"정수가 아니다: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("1 이상이어야 한다")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mailbrief", description="지능형 메일 분류·요약 CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="미확인 메일로 아침 요약 리포트를 만든다")
    run.add_argument("--source", choices=["mock", "gmail"], default="mock")
    run.add_argument("--mock-file", metavar="PATH", help="mock 소스 JSON 경로")
    run.add_argument("--backend", choices=["rules", "gemini", "local"], default="rules")
    run.add_argument("--limit", type=_positive_int, metavar="N", help="처리할 최대 메일 수")
    run.add_argument("--out", default="out", metavar="DIR", help="리포트 출력 폴더")
    run.add_argument("--date", metavar="YYYY-MM-DD", help="리포트 날짜")
    run.add_argument(
        "--allow-cloud-llm",
        action="store_true",
        help="Gmail 메일 내용을 외부 클라우드 LLM(gemini)으로 보내는 것을 허용한다",
    )
    sub.add_parser("eval", help="분류 결과를 정답과 비교해 평가한다")
    return parser


def _parse_date(text: str) -> date:
    try:
        if not _DATE_FORMAT.fullmatch(text):
            raise ValueError
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"--date는 YYYY-MM-DD 형식이어야 한다: {text!r}") from None


def _latest_received_date(mails: list[Mail]) -> date | None:
    parsed = []
    for mail in mails:
        try:
            moment = datetime.fromisoformat(mail.received_at)
        except ValueError:
            continue
        parsed.append((moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc), moment))
    return max(parsed, key=lambda p: p[0])[1].date() if parsed else None


def _backend_label(name: str, results: list[Result]) -> str:
    if name == "rules":
        return "rules"
    fallback = sum(1 for r in results if r.backend != name)
    if fallback == 0:
        return name
    if fallback == len(results):
        return f"{name}→rules 폴백"
    return f"{name} ({fallback}통은 rules 폴백)"


def _make_source(name: str, mock_file: str | None):
    if name == "gmail":
        from mailbrief.sources.gmail import GmailSource  # 지연 import: gmail일 때만

        return GmailSource()
    return MockSource(mock_file)


def _make_backend(name: str):
    if name == "rules":
        return RulesBackend()
    return LLMBackend(name, fallback=RulesBackend())


def _cmd_run(args: argparse.Namespace) -> int:
    if args.source == "gmail" and args.backend == "gemini" and not args.allow_cloud_llm:
        print(
            "mailbrief: 오류: --source gmail과 --backend gemini를 함께 쓰면 메일 내용이 "
            "외부 클라우드 API(Gemini)로 전송된다. 동의하면 --allow-cloud-llm을 붙이고, "
            "그렇지 않으면 --backend rules 또는 local을 쓴다.",
            file=sys.stderr,
        )
        return 2
    explicit_date = _parse_date(args.date) if args.date else None
    backend = _make_backend(args.backend)
    mails = _make_source(args.source, args.mock_file).fetch_unread(args.limit)
    results = [backend.analyze(mail) for mail in mails]
    if explicit_date:
        report_date = explicit_date
    elif args.source == "mock":
        report_date = _latest_received_date(mails) or date.today()
    else:
        report_date = date.today()
    backend_label = _backend_label(args.backend, results)
    md_path, html_path = render_reports(
        list(zip(mails, results, strict=True)),
        args.out,
        report_date,
        SOURCE_LABELS[args.source],
        backend_label,
    )
    counts = Counter(r.priority for r in results)
    print(
        f"처리한 메일: {len(mails)}통 "
        f"(HIGH {counts[Priority.HIGH]} / MEDIUM {counts[Priority.MEDIUM]}"
        f" / LOW {counts[Priority.LOW]})"
    )
    print(f"소스: {SOURCE_LABELS[args.source]}")
    print(f"백엔드: {backend_label}")
    reasons = Counter(getattr(backend, "last_errors", {}).values())
    if reasons:
        print("폴백 사유: " + ", ".join(f"{k} {v}건" for k, v in sorted(reasons.items())))
    print(f"리포트(md): {md_path}")
    print(f"리포트(html): {html_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        try:
            return _cmd_run(args)
        except (OSError, ValueError) as exc:
            print(f"mailbrief: 오류: {exc}", file=sys.stderr)
            return 1
    print(f"{args.command}: 아직 구현되지 않음")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
