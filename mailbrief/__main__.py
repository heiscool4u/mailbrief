"""명령행 진입점: python -m mailbrief {run,eval}."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from mailbrief import evaluate, feedback
from mailbrief.backends.llm import LOCAL_DEFAULT_URL, LLMBackend
from mailbrief.backends.rules import RulesBackend
from mailbrief.models import Mail, Priority, Result
from mailbrief.progress import Progress, path_for
from mailbrief.report import load_sidecar, render_reports, sidecar_paths
from mailbrief.sources.mock import DEFAULT_PATH, MockSource

_DATE_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}")
DEFAULT_LABELS = DEFAULT_PATH.with_name("labels.json")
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
    run.add_argument(
        "--days", type=_positive_int, metavar="N", help="최근 N일 안에 받은 메일만(gmail 전용)"
    )
    run.add_argument("--out", default="out", metavar="DIR", help="리포트 출력 폴더")
    run.add_argument("--date", metavar="YYYY-MM-DD", help="리포트 날짜")
    run.add_argument("--progress", action="store_true",
                     help="진행률을 출력 폴더의 .progress.json에 기록(앱 로딩 화면용)")
    run.add_argument(
        "--allow-cloud-llm",
        action="store_true",
        help="Gmail 메일 내용을 외부 클라우드 LLM(gemini)으로 보내는 것을 허용한다",
    )
    ev = sub.add_parser("eval", help="분류 결과를 정답과 비교해 평가한다(합성 데이터)")
    ev.add_argument("--backend", choices=["rules", "gemini", "local"], default="rules")
    ev.add_argument("--mock-file", metavar="PATH", help="평가할 메일 JSON 경로")
    ev.add_argument("--labels", metavar="PATH", help="정답 JSON 경로")
    ev.add_argument("--save", metavar="PATH", help="예측 레코드를 JSON으로 저장")
    ev.add_argument("--from-saved", metavar="PATH", help="저장본에서 지표만 재계산(호출 없음)")
    ev.add_argument("--out", metavar="FILE", help="마크다운 리포트를 파일로 저장")
    srv = sub.add_parser("serve", help="정정 버튼이 달린 리포트를 로컬(127.0.0.1)에서 연다")
    srv.add_argument("--out", default="out", metavar="DIR", help="run이 리포트를 쓴 폴더")
    srv.add_argument("--port", type=int, default=8765, metavar="N", help="포트(기본 8765)")
    srv.add_argument("--feedback", metavar="PATH", help="정정 기록 파일(기본: 개인 폴더)")
    wk = sub.add_parser("weekly", help="정정 기록으로 주간 통계를 낸다")
    wk.add_argument("--out", default="out", metavar="DIR", help="run이 리포트를 쓴 폴더")
    wk.add_argument("--days", type=_positive_int, default=7, metavar="N", help="기간(일, 기본 7)")
    wk.add_argument("--feedback", metavar="PATH", help="정정 기록 파일(기본: 개인 폴더)")
    sub.add_parser("connect-send", help="답장 바로 보내기용 Gmail 연결(읽기+발송 권한)을 만든다")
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


def _make_source(name: str, mock_file: str | None, days: int | None = None):
    if name == "gmail":
        from mailbrief.sources.gmail import GmailSource  # 지연 import: gmail일 때만

        return GmailSource(days=days)
    return MockSource(mock_file)


def _make_backend(name: str):
    if name == "rules":
        return RulesBackend()
    return LLMBackend(name, fallback=RulesBackend())


def _sends_off_machine(backend: str) -> bool:
    """이 백엔드가 메일 내용을 내 컴퓨터 밖으로 보내는가(gemini, 또는 localhost 아닌 local)."""
    if backend == "gemini":
        return True
    if backend == "local":
        url = os.environ.get("LOCAL_LLM_URL") or LOCAL_DEFAULT_URL
        return urlparse(url).hostname not in ("localhost", "127.0.0.1", "::1")
    return False


def _cmd_run(args: argparse.Namespace) -> int:
    progress = Progress(path_for(args.out) if args.progress else None)
    try:
        code = _run(args, progress)
    except Exception as exc:
        progress(100, f"메일을 가져오지 못했다: {str(exc)[:120]}", "error")
        raise
    if code:
        progress(100, "실행 조건 오류", "error")
    return code


def _run(args: argparse.Namespace, progress: Progress) -> int:
    if args.source == "gmail" and _sends_off_machine(args.backend) and not args.allow_cloud_llm:
        print(
            "mailbrief: 오류: --source gmail과 이 백엔드를 함께 쓰면 메일 내용이 "
            "외부(Gemini 또는 localhost가 아닌 LOCAL_LLM_URL)로 전송된다. "
            "동의하면 --allow-cloud-llm을 붙이고, 그렇지 않으면 --backend rules 또는 "
            "localhost의 local을 쓴다.",
            file=sys.stderr,
        )
        return 2
    if args.days and args.source != "gmail":
        print("mailbrief: 오류: --days는 --source gmail에서만 쓴다.", file=sys.stderr)
        return 2
    explicit_date = _parse_date(args.date) if args.date else None
    backend = _make_backend(args.backend)
    progress(3, "메일함에 연결하는 중")
    source = _make_source(args.source, args.mock_file, args.days)
    if args.progress:
        mails = source.fetch_unread(args.limit, progress=progress.span(5, 75, "메일 가져오는 중"))
    else:
        mails = source.fetch_unread(args.limit)
    classify = progress.span(75, 95, "중요도 분류 중")
    results = []
    for mail in mails:
        results.append(backend.analyze(mail))
        classify(len(results), len(mails))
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
    progress(100, f"완료: 메일 {len(mails)}통", "done")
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


def _cmd_eval(args: argparse.Namespace) -> int:
    source = MockSource(args.mock_file)
    mails = source.fetch_unread()  # 형식 검증을 겸한다
    all_ids = {item["id"] for item in json.loads(source.path.read_text(encoding="utf-8"))}
    labels = evaluate.load_labels(args.labels or DEFAULT_LABELS, all_ids)
    if args.from_saved:
        saved = evaluate.load_saved(args.from_saved)
    else:
        backend = _make_backend(args.backend)
        records = [evaluate.to_record(backend.analyze(mail)) for mail in mails]
        saved = evaluate.build_saved(
            date.today().isoformat(),
            args.backend,
            getattr(backend, "model", None),
            records,
            getattr(backend, "last_errors", {}),
        )
    unread_ids = {m.id for m in mails}
    predicted = {r["mail_id"] for r in saved["predictions"]}
    if predicted != unread_ids:
        raise ValueError(
            f"예측 대상이 미확인 메일과 다르다 ({len(predicted)}통 대 {len(unread_ids)}통)"
        )
    metrics = evaluate.evaluate(labels, saved["predictions"], saved["backend"])
    report = evaluate.render_markdown(metrics, saved, {m.id: m.subject for m in mails})
    if args.save:
        evaluate.save(args.save, saved)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(report, encoding="utf-8")
    print(report, end="")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from mailbrief.agent import LocalLLM
    from mailbrief.serve import make_server  # 지연 import: serve일 때만

    path = Path(args.feedback) if args.feedback else feedback.default_path()
    llm = LocalLLM.from_env()
    server = make_server(args.port, args.out, path, llm=llm)
    print(f"정정 화면: http://127.0.0.1:{server.server_port}/  (끝내려면 Ctrl+C)")
    active = server.llm
    mode = f"{'로컬' if active.local else '외부'} LLM {active.model}" if active else "규칙 모드"
    print(f"에이전트 화면: http://127.0.0.1:{server.server_port}/app  ({mode})")
    print(f"설정 화면: http://127.0.0.1:{server.server_port}/settings")
    print(f"정정 기록: {path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _processed_ids(out_dir: str, days: int, today: date) -> set[str]:
    since = today - timedelta(days=days)
    ids: set[str] = set()
    for path in sidecar_paths(out_dir):
        data = load_sidecar(path)
        if date.fromisoformat(data["date"]) > since:
            ids |= {m["id"] for s in data["context"]["sections"] for m in s["items"]}
    return ids


def _cmd_weekly(args: argparse.Namespace) -> int:
    path = Path(args.feedback) if args.feedback else feedback.default_path()
    total = len(_processed_ids(args.out, args.days, date.today()))
    print(feedback.render_weekly(feedback.load(path), total, args.days), end="")
    return 0


def _cmd_connect_send(args: argparse.Namespace) -> int:
    from mailbrief import reply

    path = reply.connect()
    print(f"답장 발송 연결을 저장했다: {path} (읽기 전용 token.json은 그대로)")
    print("설정 화면에서 '답장 바로 보내기'를 켜야 실제로 보낼 수 있다.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = {
        "run": _cmd_run,
        "eval": _cmd_eval,
        "serve": _cmd_serve,
        "weekly": _cmd_weekly,
        "connect-send": _cmd_connect_send,
    }[args.command]
    try:
        return handler(args)
    except (OSError, ValueError) as exc:
        print(f"mailbrief: 오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
