"""명령행 진입점: python -m mailbrief {run,eval,gen}."""

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mailbrief", description="지능형 메일 분류·요약 CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="미확인 메일로 아침 요약 리포트를 만든다")
    sub.add_parser("eval", help="분류 결과를 정답과 비교해 평가한다")
    sub.add_parser("gen", help="샘플 데이터를 생성한다")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"{args.command}: 아직 구현되지 않음")
    return 2


if __name__ == "__main__":
    sys.exit(main())
