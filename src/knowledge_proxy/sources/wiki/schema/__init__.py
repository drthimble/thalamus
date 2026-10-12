"""Wiki format v2: the wiki-schema.toml model, the base rules and the validator (spec §10)."""

from knowledge_proxy.sources.wiki.schema.model import SCHEMA_FILE, TypeRule, ValidateError, WikiSchema, load_schema
from knowledge_proxy.sources.wiki.schema.rules import Issue, link_target
from knowledge_proxy.sources.wiki.schema.validate import (
    MAX_REPORT,
    SEVERITIES,
    format_json,
    format_markdown,
    issue_lines,
    validate_repo,
    without_root,
)

__all__ = [
    "MAX_REPORT",
    "SCHEMA_FILE",
    "SEVERITIES",
    "Issue",
    "TypeRule",
    "ValidateError",
    "WikiSchema",
    "format_json",
    "format_markdown",
    "issue_lines",
    "link_target",
    "load_schema",
    "validate_repo",
    "without_root",
]
