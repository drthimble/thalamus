"""Lexical index: SQLite FTS5 with the trigram tokenizer over the H2 sections of all pages."""

from __future__ import annotations

import sqlite3

from thalamus.sources.wiki.page import Page, Section

_EDGE_PUNCTUATION = "\"'.,;:!?()[]{}<>“”‘’„«»"  # stripped around a word, kept inside ("192.0.2.10")
_MAX_WORDS = 32  # every word is an OR term; thousands of them would block the event loop for seconds
_MAX_WORD = 64  # a word is a phrase of all its trigrams: a 30,000-character word took seconds and 300 MB


def query_words(text: str) -> list[str]:
    """The first 32 distinct words of user text (>= 3 chars, the trigram minimum), edge punctuation stripped,
    each cut to 64 characters (its first 64 still find it).

    One list for the FTS query and the snippet, so both look at the same words.
    """
    text = text.replace("\x00", " ").encode("utf-8", "ignore").decode()  # NUL and lone surrogates break SQLite
    words = (w.strip(_EDGE_PUNCTUATION)[:_MAX_WORD] for w in text.split())
    return list(dict.fromkeys(w for w in words if len(w) >= 3))[:_MAX_WORDS]


def fts_query(text: str) -> str:
    """User text -> FTS5 expression: its `query_words`, quoted, OR-joined.

    Quoting turns FTS syntax (AND, OR, NOT, parentheses, quotes, column filters) into plain text.
    """
    return " OR ".join('"' + w.replace('"', '""') + '"' for w in query_words(text))


class SectionIndex:
    """In-memory and rebuilt per HEAD (milliseconds for a few hundred pages). Ids index `sections`."""

    def __init__(self, pages: dict[str, Page], spine: bool):
        self.pages = pages
        self.spine = spine  # pages.spine_files at this HEAD: pages read outside the index take their author by it
        self.sections: list[tuple[Page, Section]] = [(page, s) for page in pages.values() for s in page.sections]
        # Built in a worker thread, then queried from the event loop only: never in two threads at once. __del__ may
        # run in any thread as well (the cyclic garbage collector). Hence check_same_thread=False.
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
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

    def __del__(self):
        if db := getattr(self, "_db", None):  # __init__ may have failed before the connection existed
            db.close()  # a dropped in-memory connection is not freed otherwise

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
