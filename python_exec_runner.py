"""Small console executable used by the packaged desktop app to run Python answers."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

# PyInstaller needs explicit imports for modules loaded by learner programs.
# shortcut: bundle common practice modules; add imports here for other stdlib modules.
import bisect
import collections
import decimal
import fractions
import functools
import heapq
import itertools
import json
import math
import queue
import random
import re
import statistics
import string


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--trace":
        from dry_run import trace_python
        solution, report = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
        sys.stdin.reconfigure(encoding="utf-8")
        sys.argv = [str(solution)]
        return trace_python(solution, report)
    if len(sys.argv) != 2:
        print("Usage: python_exec_runner <solution.py>", file=sys.stderr)
        return 2
    solution = Path(sys.argv[1]).resolve()
    if not solution.is_file():
        print("Solution file was not found.", file=sys.stderr)
        return 2
    sys.argv = [str(solution)]
    runpy.run_path(str(solution), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
