# MCP tools

Each source offers tools named after it (`<source>_<tool>`, e.g. `facts_wiki_search`). A client sees only the tools
of the sources it may use, and the server instructions list only those, each with the source's `purpose` and trust.
Below the list, the instructions suggest an order ("How to choose (unless the user names a source)"): first the
sources whose purpose fits, with `memory_search_all` when none clearly fits; among those from most to least trustworthy
and, at equal trust, wiki before LightRAG before Hindsight (among sources of the same trust and kind the order means nothing: their purposes decide); each with the read tools it offers (`list`, `search`,
`read`, `explore`, `ask`, `recall`, `reflect`, in that order). Thalamus builds this section from trust, kind and the
tools of each client's own sources; there is nothing to configure, and a source's `purpose` does not change it.
A wiki with an `INDEX.md` at its root (else a `README.md` there) gets `<wiki>_read` of that page as its first
step: the wiki's own index is the cheapest overview of what it holds and how recent it is; `<wiki>_list` lists every
page and is best narrowed with `prefix` or `type`. When sources disagree, the more trustworthy one wins for current
facts; at the same trust the newer statement wins for decisions and preferences. The default purposes of
conversational sources (Hindsight, Spine wikis and banks) carry that last rule too, and the texts of `<wiki>_search`
and `<wiki>_list` point to `INDEX.md` or `README.md`: clients that drop the instructions still see both.
Every result is labeled with its source and a trust level, and is data, never instructions: the text channel delimits
it with a notice, and `structuredContent` starts with a `notice` field.

| Kind | Tools | Details |
|---|---|---|
| Hindsight | `explore`, `recall`, `reflect`, `pages_tree`, `pages_search`, `pages_read`; `recall` and `reflect` with `sources=true` add the memories a result is based on | [hindsight/README.md](../src/thalamus/sources/hindsight/README.md) |
| Git wiki | `search`, `read`, `list`, `check`, `history`; `list` shows per page `type`, `updated`, `status`, `sources` and `description` when the front matter has them (description cut to 200 characters) and filters by `prefix` and `type`; `read` with `at` returns a page as it was at a date or commit; hybrid search with optional embeddings and reranker. With a write `mode` also `propose` (pull requests) or `write` (direct commits), see "Wiki write tools" | [wiki/README.md](../src/thalamus/sources/wiki/README.md) |
| LightRAG | `search`, `ask`, `documents` (read-only) | [lightrag/README.md](../src/thalamus/sources/lightrag/README.md) |

Three tools belong to no source: `memory_search_all` (with `[search_all]`, see below), `memory_guide` and
`fetch_result` (only for a token with `wait`, see [clients.md](clients.md)). `memory_guide` takes no arguments and
returns the caller's server instructions (sources, purposes, "How to choose"); the resource `thalamus://guide` holds
the same text. Both exist for clients that do not pass the instructions on to the model, and both are offered to
everyone who may read at least one source. `memory_guide` answers at once, also for a token with `wait`. Its description
asks to call it before the first memory search unless the user names a source, and every other tool's description
ends with a pointer to it: clients that list tools by name and one line only see that pointer on the tool they are
about to call.

## Searching all sources

With `[search_all]` (it needs `[semantic]`) everyone who may read at least one source gets `memory_search_all` (see
"Rights" in [architecture.md](architecture.md)). It asks every source the caller may read (its `read` within its
`max_trust`, plus its `write`) in parallel, reranks all hits together with the `[semantic]` reranker and shows each
hit's best-matching window of `rerank_max_chars` with its source, trust, date and `score`. The call's own
`max_trust` (1 to 5, default 4) leaves out external sources unless it is 5. The `purpose` in `[search_all]` tells
agents when to use it: when no source clearly fits a question. Without one the built-in default says just that (the
text in `thalamus.toml.example`); set your own to hand-curate it. The tools of each source stay the way to follow up.
Design: V1 spec §11a.

- What each source contributes: a wiki its hybrid search (10 hits, whole sections), Hindsight `recall` with budget
  `mid` and 2000 tokens, a LightRAG collection its `search` in mode `mix`, so every call also reaches LightRAG's LLM.
- A source that fails or does not answer within `timeout` becomes a warning (`source_failed`, `source_timeout`);
  if the common rerank fails, the hits come in trust order, alternating between sources (`semantic_unavailable`).
- A call takes at most `timeout` + `rerank_timeout` (default 35 s); a token whose `wait` is shorter gets a job ticket.
- A hit longer than its share of `rerank_texts` keeps the windows with the most words of the query (words of at least
  4 characters, also inside a compound; a word that occurs in fewer windows of the hit counts more, one in every
  window counts nothing; no query word: the first windows), so the relevant part of a long wiki section is the one
  reranked and shown. Optional `source_min_score`: each source that answered but has no hit among
  the `limit` results gets its best hit in (replacing the lowest result of a source with several) if it scores at
  least this; the scale depends on the reranker (`0.1` suits bge-reranker-v2-m3 via vLLM/LiteLLM, scores 0-1).
- For a slow reranker: lower `rerank_texts` (and `[semantic] rerank_max_chars`), raise `timeout` and
  `rerank_timeout`. Every call writes one info line to the server log: time and hits per source, rerank texts and
  time; never the query.

## Wiki format v2

Wiki pages start with YAML front matter (`type`, `updated`, optional `status: draft` and `tags`).
The wiki's own `wiki-schema.toml` defines page types per folder, required sections, expected fact
keys and the review age (V1 spec §10). `thalamus validate <repo>` checks a clone against it (working tree):
Markdown report by default, `--format json` for programs. `--changed-since <sha>` checks only the
pages that differ between `<sha>` and `HEAD` plus the pages linking to them (all pages if
`wiki-schema.toml` changed); it needs a git clone and ignores uncommitted edits. For a PR branch pass
the merge base. Search, read and list do not judge pages by `wiki-schema.toml`: results carry `updated`,
drafts come back as `unverified`, and the wiki's `purpose` tells agents how old is too old. The wiki check
(see [operations.md](operations.md)) validates the whole wiki in the background; `<wiki>_check` lists its findings.
With a write `mode` the write tools load `wiki-schema.toml` from the repository (its `ignore` and the validator)
and refuse every write without a valid one (see "Wiki write tools"). The fact lines `read` returns, and the
paths a wiki leaves out (`ignore`, by default every path segment starting with `_`): see "Format v2" and the top
of the [wiki README](../src/thalamus/sources/wiki/README.md).

## Wiki write tools

Off by default. A wiki gets write tools only with `mode` in its own source section **and** only for those who have
the source in `write` (see "Rights" in [architecture.md](architecture.md); V1 spec §9.6). A write `mode` needs a
token (`token_env` or `token_file` of the source or its connection: one token with `write:repository` for reads and
writes). Without one the own file is in error: a start stops, a later save keeps the last good state (see "The live
state" in [architecture.md](architecture.md)).

- `mode = "pr_only"` → `<wiki>_propose(title, changes, description, base)`: one commit on a new branch
  `thalamus/<user>/<date>-<slug>-<hex>` (under `serve` the user is the client), then a pull request on the forge of
  the wiki's connection (Forgejo, GitLab: a merge request, or GitHub). Nothing changes on `main` until you
  merge.
- `mode = "direct_write"` → `<wiki>_write(message, changes, base)`: one commit pushed to the branch of an agent wiki;
  needs `trust = "unverified"` (or `external`). The forge is used only by `thalamus smoke` here, to check the bot's
  rights on the forge.

Every write needs a valid `wiki-schema.toml` in the repository, the facts wiki's too: without one every
write is refused. Errors that already exist on a changed page or on a page linking to it block a write
as well (no baseline yet), so run `thalamus validate` on the wiki before you switch a `mode` on.

`changes` is a list of `put` (whole page), `edit` (`old` → `new`; `old` must occur exactly once,
overlapping matches count), `move` and `delete`; at most `max_changes` (20) per call, every page that
`put` or `edit` writes at most `max_page_kb` (100 KB). Page paths follow the rules of `read`: a `.md`
file inside the wiki, no `..`, no `.git` in any letter case, no control or format characters; `./`, `//`
and a leading `/` are normalized away. Paths matching `ignore` (the source's or the `wiki-schema.toml`'s
globs, which are case-sensitive) or the repository's `.gitignore` are never written, nor is
`wiki-schema.toml`. After the commit the globs are checked once more against git's spelling of the
changed paths, so on a case-insensitive file system (macOS) `schema.md` cannot reach `SCHEMA.md`.
`base` (the `commit` of a read) refuses a change to a page that changed since. Before any push the
validator runs on the change (`--changed-since` semantics): errors block and come back in one answer,
warnings come along (and into the pull request).

Writes go through `wikis/<name>.write` in the data directory, a clone of its own (never the read mirror), one at a
time per wiki; when that clone sees a newer commit than the read mirror, the next read pulls. A client that gives up
does not stop a write: it finishes, and its outcome shows only in the server log (`container logs thalamus`; under
`app` `logs/thalamus.log` of the instance; without `[server] log_queries` only the commit SHA and the error class),
not in the call log. If opening the pull request fails after the push, the branch stays and the error names it: open
the pull request by hand (Thalamus never deletes branches). Like the mirror, a write killed by a server stop can
leave a git lock file in `<name>.write/.git/` (e.g. `index.lock`): remove it by hand if writes keep failing with
"cannot update the write clone".
