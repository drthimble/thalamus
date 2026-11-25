"""The folded "Advanced" part of a source form, generated from the source's config model: every field the core form
or the connection does not set, with its kind, default and help text. A key a model gains appears on its own; a field
type the form cannot show raises TypeError (a test builds every form)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, get_args, get_origin

from pydantic import BaseModel, BeforeValidator, TypeAdapter, ValidationError

from thalamus.core.config import Duration, parse_duration
from thalamus.core.registry import source_models

Kind = Literal["text", "int", "duration", "bool", "choice", "lines"]
PREFIX = "adv."  # form names: adv.<key>

# Fields the core form or the connection sets, per source kind; the rest is "Advanced".
CORE_KEYS: dict[str, set[str]] = {
    "wiki": {"purpose", "repo_url", "page_url", "branch", "token_env", "token_file", "trust", "mode", "forge"},
    "hindsight": {"purpose", "url", "token_env", "token_file", "trust"},
    "lightrag": {"purpose", "url", "token_env", "token_file", "workspace", "trust"},
}

_BASE: dict[str, Any] = {"text": str, "int": int, "duration": Duration, "bool": bool, "lines": list[str]}
_HINTS = {  # error texts of the kinds whose own validators may quote the input
    "duration": "expected a duration such as 250ms, 30s, 5m or 1h",
}


@dataclass(frozen=True)
class FormField:
    key: str  # nested with a dot: "explore.timeout"
    kind: Kind
    default: Any
    choices: tuple[str, ...]
    help: str
    # The model field's type with its constraints; None (a hand-made field) checks the kind only.
    adapter: TypeAdapter[Any] | None = field(default=None, repr=False, compare=False)


def advanced_fields(kind: str) -> list[FormField]:
    """Every field of the source kind's model outside CORE_KEYS, in model order; a nested model becomes its fields
    with the prefix `<name>.`."""
    return _fields(source_models()[kind], CORE_KEYS[kind], "")


def _fields(model: type[BaseModel], skip: set[str], prefix: str) -> list[FormField]:
    found = []
    for name, info in model.model_fields.items():
        if name in skip:
            continue
        annotation = info.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            found += _fields(annotation, set(), f"{prefix}{name}.")
            continue
        key = f"{prefix}{name}"
        kind = _kind(key, annotation, info.metadata)
        choices = tuple(str(choice) for choice in get_args(annotation)) if kind == "choice" else ()
        adapter = TypeAdapter(Annotated[(annotation, *info.metadata)]) if info.metadata else TypeAdapter(annotation)
        default = info.get_default(call_default_factory=True)
        found.append(FormField(key, kind, default, choices, info.description or "", adapter))
    return found


def _kind(key: str, annotation: Any, metadata: Sequence[Any]) -> Kind:
    if any(isinstance(m, BeforeValidator) and m.func is parse_duration for m in metadata):
        return "duration"
    if annotation is bool:
        return "bool"
    if get_origin(annotation) is Literal:
        return "choice"
    if annotation is int:
        return "int"
    if annotation == list[str]:
        return "lines"
    if annotation is str:
        return "text"
    raise TypeError(f"the advanced form cannot show field {key!r} of type {annotation!r}")


def show(field: FormField, value: Any) -> str:
    """The value as the form shows it: durations as '5m', '1h', '90s', '250ms', '1.5s'; lines one per line; bools
    'true'/'false'."""
    if value is None:
        return ""
    if field.kind == "duration" and not isinstance(value, str):
        return _duration(float(value))
    if field.kind == "lines" and not isinstance(value, str):
        return "\n".join(value)
    if field.kind == "bool" and isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _duration(seconds: float) -> str:
    if seconds and seconds % 3600 == 0:
        return f"{seconds / 3600:g}h"
    if seconds and seconds % 60 == 0:
        return f"{seconds / 60:g}m"
    if 0 < seconds < 1 and round(seconds * 1000, 6).is_integer():
        return f"{round(seconds * 1000):d}ms"
    return f"{seconds:g}s"


def read_form(fields: Sequence[FormField], form: Mapping[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    """The values of the form names `adv.<key>`, flat, and the errors per key. An empty value or one equal to the
    default is left out (the default applies); a duration stays the typed text. Error texts never repeat the value:
    it could be a pasted secret."""
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for f in fields:
        raw = form.get(PREFIX + f.key, "")
        if f.kind == "lines":
            typed: Any = [line.strip() for line in raw.splitlines() if line.strip()]
        else:
            typed = raw.strip()
        if not typed:
            continue
        adapter = f.adapter or TypeAdapter(Literal[f.choices] if f.kind == "choice" else _BASE[f.kind])
        try:
            parsed = adapter.validate_python(typed)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            errors[f.key] = _HINTS.get(f.kind, "invalid value") if error["type"] == "value_error" else error["msg"]
            continue
        if parsed != f.default:
            values[f.key] = typed if f.kind == "duration" else parsed
    return values, errors


def nest(values: Mapping[str, Any]) -> dict[str, Any]:
    """Flat dotted keys -> nested tables: {"explore.timeout": x} -> {"explore": {"timeout": x}}."""
    nested: dict[str, Any] = {}
    for key, value in values.items():
        *parents, leaf = key.split(".")
        table = nested
        for parent in parents:
            table = table.setdefault(parent, {})
        table[leaf] = value
    return nested


def flatten(section: Mapping[str, Any]) -> dict[str, Any]:
    """The reverse of nest: nested tables -> flat dotted keys."""
    flat: dict[str, Any] = {}
    for key, value in section.items():
        if isinstance(value, Mapping):
            flat.update({f"{key}.{sub}": inner for sub, inner in flatten(value).items()})
        else:
            flat[key] = value
    return flat
