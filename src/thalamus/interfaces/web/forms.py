"""What the pages' forms share (_forms.html shows them): a form's values and its refusal (Form, Refusal), the exception
a check raises to refuse a form (Refused), and the refusal's message in the request's language (translated). The page
modules import these from here, never from each other."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from starlette.requests import Request

from thalamus.interfaces.web.language import current_language
from thalamus.interfaces.web.render import core_text, text

AT = "edit"  # the place of a form page's message: one form per page


@dataclass(frozen=True)
class Refusal:
    """Why a form was not saved: `message`, a key of the catalogs with `params` (translated makes its text in the
    request's language), or with `core` a message of the core, shown as it is; the field it is about ("" for none),
    the errors of the "Advanced" fields by key, and `at`, the place of the form it is about (its anchor). Never holds
    a value of the form."""

    message: str
    field: str = ""
    errors: Mapping[str, str] = dataclasses.field(default_factory=dict)
    params: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    core: bool = False
    at: str = AT


class Refused(Exception):
    def __init__(self, key: str, field: str = "", errors: Mapping[str, str] | None = None, **params: Any) -> None:
        super().__init__(key)
        self.refusal = Refusal(key, field, errors or {}, params)


@dataclass
class Form:
    """The values a form shows (the entry as it is, or a refused form's inputs) and its refusal; `form[name]` is
    the value of the field `name`, "" if it has none (_forms.html)."""

    values: dict[str, str]
    refusal: Refusal | None = None
    at: str = AT

    def __getitem__(self, name: str) -> str:
        return self.values.get(name, "")


def translated(request: Request, refusal: Refusal | None) -> Refusal | None:
    """`refusal` with its message in the request's language; a core message stays as it is, unless it is coded
    (core_text)."""
    if refusal is None:
        return refusal
    if refusal.core:
        return replace(refusal, message=core_text(current_language(request), refusal.message))
    return replace(refusal, message=text(current_language(request), refusal.message, **refusal.params))
