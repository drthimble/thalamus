"""wiki-schema.toml: base rule set, ignore globs, front matter JSON Schema and rules per kind of page."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import Field, ValidationError, field_validator, model_validator

from thalamus.core.config import StrictModel
from thalamus.forges import ForgeName
from thalamus.sources.wiki.authors import Kind
from thalamus.sources.wiki.schema.rules import RULE_CODES

SCHEMA_FILE = "wiki-schema.toml"
REFERENCES = {"$ref", "$dynamicRef", "$recursiveRef"}  # jsonschema would fetch URLs or read files for these


class ValidateError(ValueError):
    """The repository cannot be validated: wiki-schema.toml is missing or invalid, or git failed."""


class KindRule(StrictModel):
    """What pages of one kind (by their author, authors.Kind) have besides the base rules."""

    frontmatter: dict[str, Any] | None = None  # JSON Schema fragment, combined with [frontmatter] via allOf
    skip_rules: list[str] = []  # issue codes not reported for pages of this kind (index pages have no kind)

    @field_validator("skip_rules")
    @classmethod
    def _known_codes(cls, codes: list[str]) -> list[str]:
        if unknown := [code for code in codes if code not in RULE_CODES]:
            known = ", ".join(sorted(RULE_CODES))
            raise ValueError(f"unknown rule code {', '.join(map(repr, unknown))} (known: {known})")
        return codes


class WikiSchema(StrictModel):
    base: Literal[1]  # version of the base rules; only 1 exists
    ignore: list[str] = []  # globs: neither validated nor link sources
    max_age_days: int = Field(365, ge=1)  # FRESH for a page without stale_after
    frontmatter: dict[str, Any] = {}  # JSON Schema (Draft 2020-12) for every page
    kinds: dict[Kind, KindRule] = {}
    anchors: ForgeName = "forgejo"  # how the forge builds heading anchors (LINK)

    @model_validator(mode="before")
    @classmethod
    def _no_removed_keys(cls, data: Any) -> Any:
        if isinstance(data, dict) and "types" in data:
            raise ValueError("page types were replaced by [kinds.*] and _templates/; rewrite wiki-schema.toml")
        if isinstance(data, dict) and "managed_by" in data:
            raise ValueError(
                "managed_by was removed (who maintains the wiki is `maintainer` in _meta/wiki.toml); rewrite "
                "wiki-schema.toml"
            )
        return data

    def kind_rule(self, kind: Kind) -> KindRule | None:
        return self.kinds.get(kind)

    def frontmatter_schema(self, kind: Kind) -> dict[str, Any]:
        rule = self.kind_rule(kind)
        if rule and rule.frontmatter:
            return {"allOf": [self.frontmatter, rule.frontmatter]}
        return self.frontmatter


def keywords(node: Any) -> set[str]:
    """All dict keys anywhere in a JSON Schema fragment."""
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keywords(value)}
    if isinstance(node, list):
        return {key for value in node for key in keywords(value)}
    return set()


def load_schema(path: Path) -> WikiSchema:
    if path.is_symlink():  # like load_pages: never follow a link out of the clone
        raise ValidateError(f"{path}: must not be a symlink")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValidateError(f"{path.name} not found in {path.parent}") from None
    except OSError as exc:
        raise ValidateError(f"cannot read {path}: {exc.strerror}") from None
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValidateError(f"{path}: {exc}") from None
    except RecursionError:
        raise ValidateError(f"{path}: nested too deeply") from None
    try:
        schema = WikiSchema.model_validate(raw)
        fragments = {"frontmatter": schema.frontmatter} | {
            f"kinds.{name}.frontmatter": rule.frontmatter for name, rule in schema.kinds.items() if rule.frontmatter
        }
        for where, fragment in fragments.items():
            if found := keywords(fragment) & REFERENCES:
                raise ValidateError(f"{path}: [{where}] uses unsupported keywords: {', '.join(sorted(found))}")
            try:
                Draft202012Validator.check_schema(fragment)
            except SchemaError as exc:
                raise ValidateError(
                    f"{path}: invalid JSON Schema in [{where}] at {exc.json_path}: {exc.message}"
                ) from None
    except ValidationError as exc:
        raise ValidateError(f"{path}: {exc}") from None
    except RecursionError:
        raise ValidateError(f"{path}: nested too deeply") from None
    return schema
