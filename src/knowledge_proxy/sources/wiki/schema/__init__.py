"""Wiki format v2: the wiki-schema.toml model, the base rules and the validator (spec §10)."""

from knowledge_proxy.sources.wiki.schema.model import SCHEMA_FILE, TypeRule, ValidateError, WikiSchema, load_schema
from knowledge_proxy.sources.wiki.schema.rules import Issue, link_target
from knowledge_proxy.sources.wiki.schema.validate import format_json, format_markdown, validate_repo, without_root

__all__ = [
    "SCHEMA_FILE",
    "Issue",
    "TypeRule",
    "ValidateError",
    "WikiSchema",
    "format_json",
    "format_markdown",
    "link_target",
    "load_schema",
    "validate_repo",
    "without_root",
]
