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

# The rule for client, source and connection names, part of the texts that state it (core.config.NAME_RULE).
NAME_RULE = "start with a lowercase letter, then lowercase letters, digits or '_', at most 40 characters"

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
    # The rules of the core beyond a section's model (core.config, core.resolve, core.search_all, core.access).
    "config.include_not_list": "include must be a list of paths (strings)",
    "config.cannot_expand": "{where} cannot expand ~",
    "config.unlock_not_list": "unlock must be a list of {valid}",
    "config.bad_connection_name": "invalid connection name {name!r} in [{kind}]: " + NAME_RULE,
    "config.bad_source_name": "invalid source name {name!r}: " + NAME_RULE,
    "config.bad_client_name": "invalid client name {name!r}: " + NAME_RULE,
    "config.bad_connection_ref": "{where}: '{key}' must name a [{kind}.*] connection: " + NAME_RULE,
    "config.one_connection": "{where}: name exactly one connection, not {keys}",
    "config.override_keys": (
        "{where}: without a connection key it overrides an included source and may only set {valid}, not {keys}"
    ),
    "config.from_connection": "{where}: the connection [{kind}.{connection}] sets {keys}",
    "config.search_all_needs_semantic": "[search_all] needs [semantic] (the common reranker)",
    "config.search_all_name": "no source may be named {name!r} with [search_all]: tool {tool}",
    "config.shared_token": "clients {first!r} and {second!r} share the same token",
    "config.tool_clash": "tool {tool!r} is offered by both {owner!r} and {name!r}",
    # Secrets (core.config.resolve_secret): `where` is "" or the section with ": ", e.g. "[semantic]: ". The value is
    # never named, only the variable or file that holds it.
    "config.secret_one_of": "{where}set exactly one of '{key}_env' or '{key}_file'",
    "config.secret_at_most_one": "{where}set at most one of '{key}_env' or '{key}_file'",
    "config.secret_env_name": "{where}'{key}_env' is not a valid environment variable name",
    "config.secret_env_unset": "{where}environment variable {name} (from '{key}_env') is unset or empty",
    "config.secret_env_not_printable": (
        "{where}environment variable {name} (from '{key}_env') must be printable ASCII (a BOM or line break in it?)"
    ),
    "config.secret_file_unreadable": "{where}cannot read {key}_file {file}: {why}",
    "config.secret_file_not_utf8": "{where}{key}_file {file} is not UTF-8 text",
    "config.secret_file_empty": "{where}{key}_file {file} is empty",
    "config.secret_file_not_printable": (
        "{where}{key}_file {file} must be printable ASCII (a BOM or line break in it?)"
    ),
    "config.pasted_not_printable": "the pasted value must be printable ASCII (a BOM or line break in it?)",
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
