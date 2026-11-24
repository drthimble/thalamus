"""wiki-schema.toml: base rule set, ignore globs, front matter JSON Schema and page types."""

from __future__ import annotations

import tomllib
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import Field, ValidationError, field_validator

from knowledge_proxy.core.config import StrictModel
from knowledge_proxy.sources.wiki.schema.rules import RULE_CODES

SCHEMA_FILE = "wiki-schema.toml"
REFERENCES = {"$ref", "$dynamicRef", "$recursiveRef"}  # jsonschema would fetch URLs or read files for these


class ValidateError(ValueError):
    """The repository cannot be validated: wiki-schema.toml is missing or invalid, or git failed."""


class TypeRule(StrictModel):
    paths: list[str] = Field(min_length=1)  # globs (PurePosixPath.full_match)
    sections: list[str] = []  # required H2 sections
    keys: list[str] = []  # expected "- **Key**: Value" facts
    max_age_days: int | None = Field(None, ge=1)  # overrides the top-level value
    frontmatter: dict[str, Any] | None = None  # JSON Schema fragment, combined with [frontmatter] via allOf
    skip_rules: list[str] = []  # issue codes not reported for pages of this type (index pages have no type)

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
    max_age_days: int | None = Field(None, ge=1)
    frontmatter: dict[str, Any] = {}  # JSON Schema (Draft 2020-12) for every page
    types: dict[str, TypeRule] = {}
    anchors: Literal["forgejo", "gitlab"] = "forgejo"  # how the forge builds heading anchors (LINK)
    managed_by: Literal["spine"] | None = None  # the knowledge-pipeline (Spine) writes this wiki

    def type_for(self, path: str) -> str | None:
        """The type with the most specific matching glob: most literal characters, then the longer glob."""
        pure = PurePosixPath(path)
        ranked = sorted(
            (-sum(c not in "*?[]" for c in glob), -len(glob), name)
            for name, rule in self.types.items()
            for glob in rule.paths
            if pure.full_match(glob)
        )
        return ranked[0][2] if ranked else None

    def max_age(self, type_name: str | None) -> int | None:
        rule = self.types.get(type_name) if type_name else None
        return rule.max_age_days if rule and rule.max_age_days else self.max_age_days

    def frontmatter_schema(self, type_name: str | None) -> dict[str, Any]:
        rule = self.types.get(type_name) if type_name else None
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
            f"types.{name}.frontmatter": rule.frontmatter for name, rule in schema.types.items() if rule.frontmatter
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
