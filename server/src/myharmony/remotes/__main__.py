"""python -m myharmony.remotes check [folder ...]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from myharmony.remotes import HERE
from myharmony.remotes.check import check_folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m myharmony.remotes")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="say what is wrong with a remote's folder")
    check.add_argument("folder", nargs="*", type=Path, help="default: every remote of myharmony")
    args = parser.parse_args(argv)
    folders = args.folder or sorted(p.parent for p in HERE.glob("*/remote.json"))
    bad = False
    for folder in folders:
        problems = check_folder(folder)
        bad = bad or bool(problems)
        print(f"{folder.name}: {'good' if not problems else f'{len(problems)} problem(s)'}")
        for problem in problems:
            print(f"  - {problem}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
