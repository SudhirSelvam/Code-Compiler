"""Local runner for Java, C, and Python standard-input/output solutions.

This is intended for one learner running the app on their own computer. It is
not a security sandbox and must not be exposed as a public code execution API.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class CaseResult:
    passed: bool
    actual: str = ""
    error: str = ""
    timed_out: bool = False


def tool_status() -> dict[str, str | None]:
    return {
        "Python": sys.executable,
        "Java": shutil.which("java"),
        "javac": shutil.which("javac"),
        "C compiler": shutil.which("gcc") or shutil.which("clang"),
        "C debugger (dry run)": shutil.which("gdb"),
    }


def _clean_output(value: str) -> str:
    return value.replace("\r\n", "\n").strip()


def python_command(source_path: Path) -> list[str]:
    if not getattr(sys, "frozen", False):
        return [sys.executable, str(source_path)]
    bundled = Path(sys.executable).resolve().parent / "python_exec_runner.exe"
    if bundled.is_file():
        return [str(bundled), str(source_path)]
    external = shutil.which("python") or shutil.which("py")
    if external:
        return [external, str(source_path)]
    raise FileNotFoundError("The packaged Python runner is missing. Rebuild the desktop application.")


def run_cases(language: str, source: str, cases: Iterable[dict[str, str]], timeout: int = 4, *, compile_only: bool = False) -> list[CaseResult]:
    """Compile once if needed, run each case, and compare normalized output."""
    cases = list(cases)

    def failed_for_all(message: str, timed_out: bool = False) -> list[CaseResult]:
        result = [CaseResult(False, error=message, timed_out=timed_out) for _ in cases]
        return result or [CaseResult(False, error=message, timed_out=timed_out)]

    if not source.strip():
        return failed_for_all("Add your code before running.")
    if len(source) > 60_000:
        return failed_for_all("Code is too large. Keep it under 60,000 characters.")
    if compile_only and language == "Python":
        try:
            compile(source, "solution.py", "exec")
        except SyntaxError as exc:
            return failed_for_all(str(exc))
        return [CaseResult(True)]

    with tempfile.TemporaryDirectory(prefix="codepractice-") as temp:
        work = Path(temp)
        if language == "Python":
            source_path = work / "solution.py"
            source_path.write_text(source, encoding="utf-8")
            try:
                run_command = python_command(source_path)
            except OSError as exc:
                return failed_for_all(str(exc))
            compile_command = None
        elif language == "Java":
            source_path = work / "Main.java"
            source_path.write_text(source, encoding="utf-8")
            javac, java = shutil.which("javac"), shutil.which("java")
            if not javac or not java:
                return failed_for_all("Java tools were not found. Install a JDK and add java/javac to PATH.")
            compile_command = [javac, "Main.java"]
            run_command = [java, "-cp", str(work), "Main"]
        elif language == "C":
            compiler = shutil.which("gcc") or shutil.which("clang")
            if not compiler:
                return failed_for_all("No C compiler found. Install GCC or Clang and add it to PATH.")
            source_path = work / "solution.c"
            source_path.write_text(source, encoding="utf-8")
            executable = work / ("solution.exe" if os.name == "nt" else "solution")
            compile_command = [compiler, str(source_path), "-O2", "-o", str(executable)]
            run_command = [str(executable)]
        else:
            return failed_for_all(f"Unsupported language: {language}")

        if compile_command:
            try:
                compiled = subprocess.run(
                    compile_command,
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            except subprocess.TimeoutExpired:
                return failed_for_all("Compilation took too long.", timed_out=True)
            except OSError as exc:
                return failed_for_all(str(exc))
            if compiled.returncode != 0:
                details = (compiled.stderr or compiled.stdout or "Compilation failed.").strip()
                return failed_for_all(details[-4000:])

        if compile_only:
            return [CaseResult(True)]

        results: list[CaseResult] = []
        for case in cases:
            try:
                completed = subprocess.run(
                    run_command,
                    input=case.get("input", ""),
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            except subprocess.TimeoutExpired:
                results.append(CaseResult(False, error=f"Time limit exceeded ({timeout}s).", timed_out=True))
                continue
            except OSError as exc:
                results.append(CaseResult(False, error=str(exc)))
                continue
            if completed.returncode != 0:
                details = (completed.stderr or "Program exited with an error.").strip()
                results.append(CaseResult(False, actual=completed.stdout, error=details[-2000:]))
                continue
            actual = completed.stdout
            expected = case.get("output", "")
            results.append(CaseResult(_clean_output(actual) == _clean_output(expected), actual=actual))
        return results
