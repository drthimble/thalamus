"""The rewriting of a System One body, without HTTP: flatten the questions whose `instructions` is an object, split
the questions into chunks, merge the chunks' answers.

Hindsight sends some decision questions with `instructions` as an object (`task`, `memory_a`, `memory_b`, ...), shaped
for its own decision model. Other models answer that close to inverted; the fields first and the task last, asked as
"Is this statement true: ...?", was measured to work (docs/experimental/systemone-proxy.md). Do not reword it."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

TASK = "task"


def label(key: str) -> str:
    """`memory_a` -> `Memory A`, `source_text` -> `Source Text`: each word's first letter upper case, the rest kept."""
    return " ".join(word[:1].upper() + word[1:] for word in key.split("_"))


def as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def as_question(task: str) -> str:
    """The task as a yes/no question: a statement becomes "Is this statement true: <it>?", a question stays."""
    task = task.strip()
    if task.endswith("?"):
        return task
    return f"Is this statement true: {task.removesuffix('.')}?"


def flatten_instructions(instructions: Mapping[str, Any]) -> str:
    """Every field but `task` as a labelled line in the order given, then the task as a question."""
    lines = [f"{label(key)}: {as_text(value)}" for key, value in instructions.items() if key != TASK]
    if TASK in instructions:
        lines.append(as_question(as_text(instructions[TASK])))
    return "\n".join(lines)


def flatten_questions(questions: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """The questions with every object `instructions` flattened (others untouched), and how many were flattened."""
    flattened = 0
    result: dict[str, Any] = {}
    for name, question in questions.items():
        if isinstance(question, dict) and isinstance(question.get("instructions"), dict):
            question = {**question, "instructions": flatten_instructions(question["instructions"])}
            flattened += 1
        result[name] = question
    return result, flattened


def split(questions: Mapping[str, Any], size: int) -> list[dict[str, Any]]:
    """The questions in chunks of at most `size`, in order; one chunk for an empty map."""
    items = list(questions.items())
    if not items:
        return [{}]
    return [dict(items[i : i + size]) for i in range(0, len(items), size)]


def input_tokens(answer: dict[str, Any]) -> int | None:
    usage = answer.get("usage")
    count = usage.get("input_tokens") if isinstance(usage, dict) else None
    return count if isinstance(count, int) and not isinstance(count, bool) else None


def merge(answers: list[dict[str, Any]]) -> dict[str, Any]:
    """One answer of the chunks' answers: `answers` united, every other top-level field from the first chunk, and
    `usage.input_tokens` the sum over the chunks; if a chunk has no such count, the sum would be too low, so
    `input_tokens` is left out. ValueError: an answer is not shaped like a System One answer."""
    if not answers or not all(isinstance(a, dict) and isinstance(a.get("answers", {}), dict) for a in answers):
        raise ValueError("unexpected System One answer")
    merged = dict(answers[0])
    merged["answers"] = {name: value for answer in answers for name, value in answer.get("answers", {}).items()}
    counts = [input_tokens(answer) for answer in answers]
    usage = merged.get("usage")
    usage = dict(usage) if isinstance(usage, dict) else {}
    usage.pop("input_tokens", None)
    if all(count is not None for count in counts):
        usage["input_tokens"] = sum(counts)
    if usage or "usage" in merged:
        merged["usage"] = usage
    return merged
