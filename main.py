#!/usr/bin/env python3
"""Quiet Harbor Crypto entrypoint for the make.fun sandbox.

The grader runs this file offline, twice, and expects byte-identical
output: PREDICTED.json copied from beside this file into the output
directory (/output, or MAKEFUN_OUTPUT_DIR when set). The live bot is
bot.py and is never started from here.
"""

import os
import shutil
import sys
from pathlib import Path


def main():
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    if not source.is_file():
        print("PREDICTED.json is missing beside main.py", file=sys.stderr)
        return 1
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, output_dir / "PREDICTED.json")
    print(f"Quiet Harbor Crypto: PREDICTED.json copied to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
