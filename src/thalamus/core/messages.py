"""Coded messages, as in Spine's spine/messages.py: a message of the core with a short, stable code
(`config.unknown_keys`) and its parameters, besides its English text. The terminal and the log get the English text;
the web app shows the text of the code in the request's language (its catalogs' `core.<code>`). A reason nested in a
message (an OS error, a TOML error, a validator's text) is a parameter and stays English.

A code and its English text are the same as in Spine wherever both say the same thing, so a config error reads alike in
spine.toml and thalamus.toml. A message about an unknown key lists the valid keys, never a hidden one (`unlock`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

# Code -> English text, with named placeholders only ({name}).
CODES: dict[str, str] = {
    # Reading the file (core.config.load_config).
    "config.not_found": "config file not found: {path}",
    "config.not_utf8": "{path} is not UTF-8 text",
    "config.unreadable": "cannot read {path}: {why}",
    "config.invalid_toml": "invalid TOML in {path}: {why}",
    # Unknown keys: `valid` names every key that may stand there, hidden ones left out.
    "config.unknown_top_keys": "unknown top-level key(s): {keys}; valid: {valid}",
    "config.unknown_keys": "{where} unknown key(s): {keys}; valid: {valid}",
    # A value of the wrong kind or out of its range (core.config.section_messages, from pydantic's errors).
    "config.not_a_table": "{where} must be a table",
    "config.missing_key": "{where} {key} is missing",
    "config.not_text": "{where} {key} must be a string",
    "config.not_a_string": "{where} {key} must be a non-empty string",
    "config.not_an_integer": "{where} {key} must be an integer",
    "config.integer_from_to": "{where} {key} must be an integer from {low} to {high}",
    "config.integer_at_least": "{where} {key} must be an integer of at least {low}",
    "config.not_a_number": "{where} {key} must be a number",
    "config.not_positive_duration": "{where} {key} must be a duration above 0 (e.g. '30s', '5m', '1h')",
    "config.not_a_boolean": "{where} {key} must be a boolean",
    "config.not_a_list": "{where} {key} must be a list",
    "config.not_one_of": "{where} {key} must be one of {valid}",
    "config.bad_form": "{where} {key} does not have the expected form",
    # What a validator of the core refuses, or anything else pydantic names: `why` is its English text.
    "config.invalid_value": "{where} {key}: {why}",
    "config.invalid_section": "{where}: {why}",
}


@dataclass(frozen=True)
class Message:
    """A coded message: its code (a key of CODES) and its parameters, each turned into a str."""

    code: str
    params: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", {key: str(value) for key, value in self.params.items()})

    @property
    def text(self) -> str:
        """The English text; a value's braces stay as they are."""
        return CODES[self.code].format_map(self.params)


class CodedText(str):
    """A text made of coded messages, one per line, that holds them besides its words (`messages`). str(), an f-string
    or a method of str gives a plain str: a longer text built around it holds no message, and the web app shows it as
    it is."""

    messages: tuple[Message, ...]

    def __new__(cls, messages: tuple[Message, ...]) -> Self:
        self = super().__new__(cls, "\n".join(message.text for message in messages))
        self.messages = tuple(messages)
        return self


def message(code: str, /, **params: object) -> Message:
    return Message(code, {key: str(value) for key, value in params.items()})


def messages_of(text: str) -> tuple[Message, ...]:
    """The messages `text` holds: a CodedText's, none for any other text."""
    return text.messages if isinstance(text, CodedText) else ()
