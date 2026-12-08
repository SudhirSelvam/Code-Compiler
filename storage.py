"""Simple local JSON storage for questions and learner attempts."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodePracticeStudio"
else:
    DATA_DIR = ROOT / "data"
QUESTIONS_FILE = DATA_DIR / "questions.json"
ATTEMPTS_FILE = DATA_DIR / "attempts.json"


def _read_list(path: Path) -> list[dict[str, Any]]:
    DATA_DIR.mkdir(exist_ok=True)
    if not path.exists():
        return []
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _write_list(path: Path, value: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def list_questions() -> list[dict[str, Any]]:
    return _read_list(QUESTIONS_FILE)


def save_question(question: dict[str, Any]) -> dict[str, Any]:
    items = list_questions()
    question = dict(question)
    question.setdefault("id", uuid.uuid4().hex[:12])
    question["created_at"] = datetime.now().isoformat(timespec="seconds")
    items.insert(0, question)
    _write_list(QUESTIONS_FILE, items)
    return question


def delete_question(question_id: str) -> None:
    _write_list(QUESTIONS_FILE, [q for q in list_questions() if q.get("id") != question_id])


def list_attempts() -> list[dict[str, Any]]:
    return _read_list(ATTEMPTS_FILE)


def save_attempt(question: dict[str, Any], language: str, passed: int, total: int) -> None:
    attempts = list_attempts()
    attempts.append({
        "question_id": question.get("id"),
        "title": question.get("title", "Untitled"),
        "language": language,
        "passed": passed,
        "total": total,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    })
    _write_list(ATTEMPTS_FILE, attempts)


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "question"
