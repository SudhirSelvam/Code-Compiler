"""Parser and validation for the one-paste CodePractice question format."""

from __future__ import annotations

import re
from typing import Any


HEADER_RE = re.compile(
    r"^\[(TITLE|DIFFICULTY|TOPICS|PROBLEM|CONSTRAINTS|INPUT_FORMAT|OUTPUT_FORMAT|"
    r"SAMPLE_TESTS|HIDDEN_TESTS|STARTER_CODE_JAVA|STARTER_CODE_C|STARTER_CODE_PYTHON)\]\s*$",
    re.MULTILINE,
)
TEST_RE = re.compile(r"\[TEST\]\s*(.*?)\s*\[/TEST\]", re.DOTALL | re.IGNORECASE)
LANGUAGE_TAGS = {
    "JAVA": "Java",
    "C": "C",
    "PYTHON": "Python",
}


class PackageFormatError(ValueError):
    pass


def _sections(package: str) -> dict[str, str]:
    matches = list(HEADER_RE.finditer(package))
    result: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(package)
        result[match.group(1)] = package[match.end():end].strip()
    return result


def _parse_tests(text: str, label: str) -> list[dict[str, str]]:
    tests: list[dict[str, str]] = []
    for match in TEST_RE.finditer(text):
        body = match.group(1)
        input_match = re.search(r"(?ms)^Input:\s*\n?(.*?)(?=^Output:\s*$)", body)
        output_match = re.search(r"(?ms)^Output:\s*\n?(.*)$", body)
        if not input_match or not output_match:
            raise PackageFormatError(
                f"A {label} test is missing an Input: or Output: label."
            )
        tests.append({
            "input": input_match.group(1).strip("\r\n"),
            "output": output_match.group(1).strip("\r\n"),
        })
    if "[TEST]" in text and not tests:
        raise PackageFormatError(f"Could not read the {label} test blocks. Check the [TEST] tags.")
    return tests


def parse_package(package: str) -> dict[str, Any]:
    """Parse tagged text and return a validated question dictionary."""
    sections = _sections(package)
    required = [
        "TITLE", "DIFFICULTY", "TOPICS", "PROBLEM", "INPUT_FORMAT", "OUTPUT_FORMAT",
        "SAMPLE_TESTS", "HIDDEN_TESTS",
    ]
    missing = [name for name in required if not sections.get(name, "").strip()]
    if missing:
        raise PackageFormatError("Missing required sections: " + ", ".join(f"[{name}]" for name in missing))

    samples = _parse_tests(sections["SAMPLE_TESTS"], "sample")
    hidden = _parse_tests(sections["HIDDEN_TESTS"], "hidden")
    if not samples:
        raise PackageFormatError("Add at least one sample test using [TEST] and [/TEST].")
    if not hidden:
        raise PackageFormatError("Add at least one hidden test using [TEST] and [/TEST].")

    starter: dict[str, str] = {}
    for tag, language in LANGUAGE_TAGS.items():
        code = sections.get(f"STARTER_CODE_{tag}", "").strip()
        if code:
            code = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", code, flags=re.IGNORECASE).strip()
            starter[language] = code
    if not starter:
        raise PackageFormatError("Add at least one starter-code section, such as [STARTER_CODE_JAVA].")

    difficulty = sections["DIFFICULTY"].strip().capitalize()
    if difficulty not in {"Easy", "Medium", "Hard"}:
        raise PackageFormatError("[DIFFICULTY] must be Easy, Medium, or Hard.")

    return {
        "title": sections["TITLE"].strip(),
        "difficulty": difficulty,
        "topics": [topic.strip() for topic in sections["TOPICS"].split(",") if topic.strip()],
        "problem": sections["PROBLEM"].strip(),
        "constraints": sections.get("CONSTRAINTS", "").strip(),
        "input_format": sections["INPUT_FORMAT"].strip(),
        "output_format": sections["OUTPUT_FORMAT"].strip(),
        "samples": samples,
        "hidden_tests": hidden,
        "starter_code": starter,
    }


def format_prompt() -> str:
    """Instructions users can paste into GPT to request a compatible package."""
    return """Create one complete programming practice question package for a beginner.
Return ONLY the package, using every tag exactly as written below (no Markdown fences).
The problem must use standard input and standard output so Java, C, and Python can run it.
Use a clear input format, deterministic expected outputs, at least 2 sample tests, and at least 5 hidden tests. Make each test's complete input and output unambiguous. Starter code must be complete runnable programs that read stdin and print stdout. In Java, use `public class Main`.

[TITLE]
Question title
[DIFFICULTY]
Easy, Medium, or Hard
[TOPICS]
Topic one, Topic two
[PROBLEM]
Full problem statement
[CONSTRAINTS]
Constraints, one per line
[INPUT_FORMAT]
Describe each input line and value
[OUTPUT_FORMAT]
Describe exactly what to print
[SAMPLE_TESTS]
[TEST]
Input:
sample input
Output:
expected output
[/TEST]
[TEST]
Input:
second sample input
Output:
second expected output
[/TEST]
[/SAMPLE_TESTS]
[HIDDEN_TESTS]
[TEST]
Input:
hidden input 1
Output:
expected output 1
[/TEST]
[TEST]
Input:
hidden input 2
Output:
expected output 2
[/TEST]
[/HIDDEN_TESTS]
[STARTER_CODE_JAVA]
Complete Java program with a TODO for the learner's solution
[STARTER_CODE_C]
Complete C program with a TODO for the learner's solution
[STARTER_CODE_PYTHON]
Complete Python program with a TODO for the learner's solution
"""
