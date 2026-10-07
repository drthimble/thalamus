"""Lexical index: SQLite FTS5 with the trigram tokenizer over the H2 sections of all pages."""

from __future__ import annotations

import sqlite3

from knowledge_proxy.sources.wiki.page import Page, Section


def fts_query(text: str) -> str:
    """User text -> FTS5 expression: every word (>= 3 chars, the trigram minimum) quoted, joined by OR.

    Quoting turns FTS syntax (AND, OR, NOT, parentheses, quotes, column filters) into plain text.
    """
    words = [w.replace('"', '""') for w in text.split() if len(w) >= 3]
    return " OR ".join(f'"{w}"' for w in words)


class SectionIndex:
    """In-memory and rebuilt per HEAD (milliseconds for a few hundred pages). Ids index `sections`."""

    def __init__(self, pages: dict[str, Page]):
        self.pages = pages
        self.sections: list[tuple[Page, Section]] = [(page, s) for page in pages.values() for s in page.sections]
        self._db = sqlite3.connect(":memory:")
        self._db.execute(
            "CREATE VIRTUAL TABLE sections USING fts5(path, title, heading, tags, body, "
            "tokenize='trigram remove_diacritics 1')"
        )
        self._db.executemany(
            "INSERT INTO sections (rowid, path, title, heading, tags, body) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (i, page.path, page.title or "", s.heading, " ".join(page.tags), s.text)
                for i, (page, s) in enumerate(self.sections)
            ],
        )

    def search(self, query: str, limit: int) -> list[int]:
        """Section ids, best first (BM25 with weights path 1, title 5, heading 3, tags 2, body 1)."""
        expr = fts_query(query)
        if not expr:
            return []
        rows = self._db.execute(
            "SELECT rowid FROM sections WHERE sections MATCH ? "
            "ORDER BY bm25(sections, 1.0, 5.0, 3.0, 2.0, 1.0) LIMIT ?",
            (expr, limit),
        ).fetchall()
        return [row[0] for row in rows]
