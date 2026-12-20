"""Record bounded, real Python/Java execution for dry-run playback."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
import io
import json
import os
from pathlib import Path
import runpy
import re
import shutil
import subprocess
import sys

from code_runner import python_command


MAX_STEPS = 400
MAX_OUTPUT = 16_000


@dataclass
class TraceResult:
    steps: list[dict] = field(default_factory=list)
    output: str = ""
    error: str = ""
    limited: bool = False


class TraceLimit(RuntimeError):
    pass


def preview(value, depth=0) -> str:
    """Show values without invoking learner-defined repr methods."""
    kind = type(value)
    if kind is str:
        return repr(value[:160]) + ("…" if len(value) > 160 else "")
    if kind in (int, float, bool, type(None)):
        try:
            return repr(value)[:180]
        except ValueError:
            return "<large number>"
    if depth < 2 and kind in (list, tuple, dict, set, frozenset):
        items = []
        for index, item in enumerate(value.items() if kind is dict else value):
            if index == 8:
                items.append("…")
                break
            if kind is dict:
                text = preview(item[0], depth + 1) + ": " + preview(item[1], depth + 1)
            else:
                text = preview(item, depth + 1)
            items.append(text)
        left, right = ("[", "]") if kind is list else ("(", ")") if kind is tuple else ("{", "}")
        return left + ", ".join(items) + right
    return f"<{kind.__name__}>"


def trace_python(solution: Path, report: Path) -> int:
    result = TraceResult()

    class Output(io.StringIO):
        def write(self, text):
            if self.tell() + len(text) > MAX_OUTPUT:
                super().write(text[:max(0, MAX_OUTPUT - self.tell())])
                raise TraceLimit("Output limit reached (16,000 characters).")
            return super().write(text)

    output = Output()
    filename = str(solution.resolve())

    def trace(frame, event, arg):
        if frame.f_code.co_filename != filename:
            return None
        if event in ("line", "return"):
            if len(result.steps) >= MAX_STEPS:
                raise TraceLimit(f"Step limit reached ({MAX_STEPS} steps).")
            variables = {}
            for name, value in frame.f_locals.copy().items():
                if name.startswith("__") or callable(value):
                    continue
                variables[name] = {"type": type(value).__name__, "value": preview(value)[:500]}
                if len(variables) == 40:
                    break
            result.steps.append({"line": frame.f_lineno, "event": event, "function": frame.f_code.co_name,
                                 "locals": variables, "output": output.getvalue()})
        return trace

    try:
        with redirect_stdout(output), redirect_stderr(output):
            sys.settrace(trace)
            runpy.run_path(filename, run_name="__main__")
    except TraceLimit as exc:
        result.error = str(exc)
        result.limited = True
    except SystemExit as exc:
        if exc.code not in (None, 0):
            result.error = f"Program exited: {exc.code}"
    except BaseException as exc:
        result.error = f"{type(exc).__name__}: {exc}"[:2000]
    finally:
        sys.settrace(None)
    result.output = output.getvalue()
    report.write_text(json.dumps(vars(result), ensure_ascii=False), encoding="utf-8")
    return 0


def run_trace(language: str, source: str, stdin: str) -> TraceResult:
    if language not in ("Python", "Java", "C"):
        return TraceResult(error="Dry run supports Python, Java, and C.")
    if not source.strip() or len(source) > 60_000:
        return TraceResult(error="Enter code between 1 and 60,000 characters.")
    if len(stdin) > 16_000:
        return TraceResult(error="Dry-run input is limited to 16,000 characters.")
    import tempfile
    with tempfile.TemporaryDirectory(prefix="codepractice-trace-") as temp:
        work = Path(temp)
        report = work / "trace.json"
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            if language == "C":
                return trace_c(work, source, stdin)
            if language == "Python":
                solution = work / "solution.py"
                solution.write_text(source, encoding="utf-8")
                command = python_command(solution)
                if getattr(sys, "frozen", False) and Path(command[0]).name == "python_exec_runner.exe":
                    command = [command[0], "--trace", str(solution), str(report)]
                else:
                    command = [command[0], str(Path(__file__).resolve().parent / "python_exec_runner.py"), "--trace", str(solution), str(report)]
            else:
                javac, java = shutil.which("javac"), shutil.which("java")
                if not javac or not java:
                    return TraceResult(error="Java dry run requires a JDK with java and javac on PATH.")
                (work / "Main.java").write_text(source, encoding="utf-8")
                resources = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
                shutil.copyfile(resources / "runners/TraceRunner.java", work / "TraceRunner.java")
                compiled = subprocess.run([javac, "-g", "-encoding", "UTF-8", "--add-modules", "jdk.jdi", "Main.java", "TraceRunner.java"], cwd=work, capture_output=True, text=True, timeout=15, creationflags=flags)
                if compiled.returncode:
                    return TraceResult(error=(compiled.stderr or compiled.stdout)[-4000:])
                (work / "input.txt").write_text(stdin, encoding="utf-8")
                command = [java, "--add-modules", "jdk.jdi", "-cp", str(work), "TraceRunner", "input.txt", str(report)]
            completed = subprocess.run(command, cwd=work, input=stdin if language == "Python" else "", capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8, creationflags=flags)
            if report.is_file():
                return TraceResult(**json.loads(report.read_text(encoding="utf-8")))
            return TraceResult(error=(completed.stderr or completed.stdout or "The trace runner did not produce a report.")[-2000:])
        except subprocess.TimeoutExpired:
            return TraceResult(error="Dry-run time limit exceeded.", limited=True)
        except (OSError, ValueError) as exc:
            return TraceResult(error=str(exc))


def trace_c(work: Path, source: str, stdin: str) -> TraceResult:
    compiler = shutil.which("gcc") or shutil.which("clang")
    debugger = shutil.which("gdb")
    if not compiler or not debugger:
        return TraceResult(error="C dry run requires GCC or Clang and GDB on PATH. Install both, then restart the app.")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    (work / "solution.c").write_text(source, encoding="utf-8")
    (work / "input.txt").write_text(stdin, encoding="utf-8")
    executable = work / ("solution.exe" if os.name == "nt" else "solution")
    compiled = subprocess.run([compiler, "-g", "-gdwarf-4", "-O0", "solution.c", "-o", str(executable)], cwd=work, capture_output=True, text=True, timeout=15, creationflags=flags)
    if compiled.returncode:
        return TraceResult(error=(compiled.stderr or compiled.stdout)[-4000:])
    script = r'''set pagination off
set confirm off
set print pretty off
set print elements 8
set breakpoint pending on
break main
run < input.txt > program.out 2> program.err
set $trace_count = 0
while $_isvoid($_exitcode) && $_isvoid($_exitsignal) && $trace_count < 400
echo @@CSTEP@@\n
frame
info locals
info args
echo @@CEND@@\n
set $trace_count = $trace_count + 1
step
end
if $trace_count >= 400
echo @@CLIMIT@@\n
kill
end
if !$_isvoid($_exitcode)
printf "@@CEXIT@@ %d\n", $_exitcode
end
quit
'''
    (work / "trace.gdb").write_text(script, encoding="utf-8")
    result = TraceResult()
    with subprocess.Popen([debugger, "-nx", "-q", "--batch", "-x", "trace.gdb", str(executable)], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=flags, start_new_session=os.name != "nt") as process:
        try:
            log, errors = process.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"), "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=flags, timeout=5)
            else:
                import signal
                os.killpg(process.pid, signal.SIGKILL)
            log, errors = process.communicate(timeout=3)
            result.error = "Dry-run time limit exceeded."
            result.limited = True
    for match in re.finditer(r"@@CSTEP@@\r?\n(.*?)@@CEND@@", log, re.DOTALL):
        snapshot = match.group(1)
        frame = re.search(r"#0\s+(?:0x[\da-fA-F]+\s+in\s+)?([^\s(]+).*? at .*?solution\.c:(\d+)", snapshot)
        if not frame:
            continue
        values = {}
        for name, value in re.findall(r"(?m)^([A-Za-z_]\w*) = (.*)$", snapshot):
            values[name] = {"type": "C local", "value": value[:200]}
            if len(values) == 40:
                break
        # shortcut: GDB CLI snapshots use textual C values; use MI for richer type metadata.
        result.steps.append({"line": int(frame.group(2)), "event": "line", "function": frame.group(1), "locals": values, "output": ""})
    program_error = ""
    for name in ("program.out", "program.err"):
        path = work / name
        if path.is_file():
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                text = stream.read(MAX_OUTPUT)
            if name == "program.out":
                result.output = text
            else:
                program_error = text
    if "@@CLIMIT@@" in log:
        result.limited, result.error = True, "Step limit reached (400 steps)."
    exit_code = re.search(r"@@CEXIT@@ (-?\d+)", log)
    signal_error = re.search(r"Program (?:received|terminated with) signal [^\r\n]+", log)
    if not result.error and (signal_error or exit_code and int(exit_code.group(1)) != 0):
        result.error = signal_error.group() if signal_error else f"Program exited with code {exit_code.group(1)}."
        if program_error:
            result.error += "\n" + program_error[:2000]
    if not result.steps and not result.error:
        result.error = (errors or log or "GDB did not record any source lines.")[-2000:]
    return result
