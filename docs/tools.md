# MCP tools

Each source offers tools named after it (`<source>_<tool>`, e.g. `facts_wiki_search`). A client sees only the tools
of the sources it may use, and the server instructions list only those, each with the source's `purpose` and trust.
A wiki's trust shows as "per page (by author)", with ", at most <trust>" when its configured trust is below
`curated`: its pages carry their own trust by the `author` line of their front matter (see "Wiki pages and trust"
below), and when a client may read a wiki the instructions explain that once, next to the trust scale.
Below the list, the instructions suggest an order ("How to choose (unless the user names a source)"): first the
sources whose purpose fits, with `memory_search_all` when none clearly fits; among those from most to least trustworthy
(a wiki at its configured trust, the most its pages can have: "per page (by author)") and, at equal trust, wiki before
LightRAG before Hindsight (among sources of the same trust and kind the order means nothing: their purposes decide); each with the read tools it offers (`list`, `search`,
`read`, `explore`, `ask`, `recall`, `reflect`, in that order). Thalamus builds this section from trust, kind and the
tools of each client's own sources; there is nothing to configure, and a source's `purpose` does not change it.
The order stays by trust, kind and tools: a wiki already ranks by its most trustworthy pages, so pages of other authors do not change it.
A wiki with an `INDEX.md` at its root (else a `README.md` there) gets `<wiki>_read` of that page as its first
step, unless the client's `max_trust` cannot read that page (Spine's `INDEX.md` is `unverified`): the wiki's own index is the cheapest overview of what it holds and how recent it is; `<wiki>_list` lists every
page and is best narrowed with `prefix` or `author`. When sources or pages disagree, the more trustworthy one wins
for current facts (a Spine topic page ranks its own sources person > chat > agent and shows where they disagree in
its "Contradictions" section: the page's ranking, not one Thalamus applies); at the same trust the newer statement wins for decisions and preferences. The default purposes of
Hindsight banks and of the wikis from Spine's file carry that last rule too, and the texts of `<wiki>_search`
and `<wiki>_list` point to `INDEX.md` or `README.md`: clients that drop the instructions still see both.
Every result is labeled with its source and a trust level, and is data, never instructions: the text channel delimits
it with a notice, and `structuredContent` starts with a `notice` field.
Every tool carries the MCP hints for clients (`readOnlyHint` and the like): all only read, except `<wiki>_write`, which
may change and delete pages.

| Kind | Tools | Details |
|---|---|---|
| Hindsight | `explore`, `recall`, `reflect`, `pages_tree`, `pages_search`, `pages_read`; `recall` and `reflect` with `sources=true` add the memories a result is based on | [hindsight/README.md](../src/thalamus/sources/hindsight/README.md) |
| Git wiki | `search`, `read`, `list`, `check`, `history`; `list` shows per page `author`, `updated`, `status`, `sources` and `description` when the front matter has them (description cut to 200 characters) and filters by `prefix` and `author` (exact, or every author starting with it when it ends with `:`, such as `agent:`); `read` with `at` returns a page as it was at a date or commit; hybrid search with optional embeddings and reranker. With a token also `write` (direct commits of agent pages), see "Wiki write tools" | [wiki/README.md](../src/thalamus/sources/wiki/README.md) |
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

## Wiki pages and trust

A wiki holds four kinds of pages, told apart by the `author` line of their front matter (one line, trimmed,
case-sensitive):

| `author` | Page | Trust in Thalamus |
|---|---|---|
| a person's name (`tcgoellnitz`), or none | human page, reviewed; wins on conflict | the wiki's `trust` (`curated` unless configured lower) |
| `spine:<name>` | chat file: Spine's summary of one chat of that person | `conversational` |
| `spine` | topic page: Spine's summary of everything on a topic, checked by nobody | `unverified` |
| `agent:<client>` | agent page, written by an agent through `<wiki>_write`, no review | `unverified` |

A page with `status: draft` is `unverified` whoever wrote it. A page's trust is never above its wiki's `trust`, so
for a wiki the configured trust is a cap, and no more: a wiki's result names no trust of the wiki, every page in it
shows its own (with `trust_reason` where the page's author or status sets it), and what a tool reports itself (the
report of `<wiki>_check`, a commit in `<wiki>_history`, the answer of `<wiki>_write`) shows none. A client's `max_trust` (and that of `memory_search_all`) leaves out pages,
not whole wikis: with `max_trust = "curated"` a client sees only the human pages of a mixed wiki, and `<wiki>_read`
of a page above its limit answers "<path> is not readable at your max_trust" rather than "not found".

## Wiki format v2

Wiki pages start with YAML front matter: `author`, `updated`, usually `tags`; optionally `status: draft`, `description`
and, on a human page, `template` and `stale_after`. The wiki's own `wiki-schema.toml` holds the front matter schema,
extra rules per kind of page (`[kinds.human]`, `[kinds.chat]`, `[kinds.topic]`, `[kinds.agent]`) and the default
review age `max_age_days` (365). A human page with `template: <name>` must have the `##` sections of
`_templates/<name>.md` and should have its `- **Key**:` lines. `stale_after` (whole days, at least 1, or `never`)
replaces `max_age_days` for one page: past it the check gives the hint `FRESH`. `thal validate <repo>` checks a
clone against all this (working tree): Markdown report by default, `--format json` for programs. `--changed-since
<sha>` checks only the pages that differ between `<sha>` and `HEAD` plus the pages linking to them (all pages if
`wiki-schema.toml` changed); it needs a git clone and ignores uncommitted edits. For a PR branch pass the merge base.
Search, read and list do not judge pages by `wiki-schema.toml`: results carry `author` and `updated`, each page its
trust, and the wiki's `purpose` tells agents how to read `updated` and `stale_after`. The wiki check (see
[operations.md](operations.md)) validates the whole wiki in the background; `<wiki>_check` lists its findings. The
write tool loads `wiki-schema.toml` from the repository (its `ignore` and the validator) and refuses every write
without a valid one (see "Wiki write tools"). The fact lines `read` returns, and the paths a wiki leaves out
(`ignore`, by default every path segment starting with `_`): see "Format v2" and the top of the
[wiki README](../src/thalamus/sources/wiki/README.md).

## A wiki without Spine

A wiki that Spine writes gets its settings and its schema from Spine (`spine wiki init`, then every run). A wiki
without a Spine sink, such as one where only agents take notes, needs two files of its own. Write them by hand,
commit them and push them as someone who may push to the wiki's branch: no agent can write either of them.

`_meta/wiki.toml`, the wiki's settings:

```toml
maintainer = "ada"        # a person's name; no ":", not "spine"
accepts    = []           # what Spine may write here: nothing, there is no Spine sink
pages      = false        # no topic pages by Spine; README.md and INDEX.md are your own
agents     = true         # agents may write agent pages through <wiki>_write
```

`maintainer` is required; `accepts` (a list of `chats` and `facts`, default `["chats"]`), `pages` (default `true`) and
`agents` (default `false`) may be left out, and any other key makes the file invalid. With `pages = true` Thalamus
takes a `README.md` or `INDEX.md` without `author` for Spine's, so say `false` in a wiki Spine does not write.

`wiki-schema.toml`, what the wiki check and the write tool hold every page against:

```toml
base = 2
anchors = "forgejo"       # how the forge builds heading anchors: forgejo, gitlab or github
ignore = ["_meta/**", "_templates/**", "SCHEMA.md"]

[frontmatter]
type = "object"
required = ["author"]

[frontmatter.properties]
author = { type = "string" }
stale_after = { oneOf = [{ type = "integer", minimum = 1 }, { const = "never" }] }
template = { type = "string" }
```

Every page then needs front matter with an `author` line (see "Wiki pages and trust"). Give pages that agents wrote
before `author: "agent:<name>"`: a page without `author` counts as a person's, reviewed, and takes the wiki's trust.
On every page an agent writes from then on, Thalamus sets `author` and `updated` itself. A `SCHEMA.md` at the top is
optional: the write tool points agents to it for the front matter the wiki's pages have.

Check the clone before you push: `thal validate <clone>` must report no errors. Once Thalamus has pulled,
`<wiki>_check` must report no `SETTINGS` finding, and a write through `<wiki>_write` must go through.

## Wiki write tools

A wiki source with a token (`token_env` or `token_file` of the source or its connection: one token with
`write:repository` for reads and writes) has `<wiki>_write(message, changes, base)`, offered only to those who have
the source in `write` (see "Rights" in [architecture.md](architecture.md); V1 spec §9.6). Whether agents may write,
the wiki decides: every write is refused unless its `_meta/wiki.toml` has a valid `maintainer` and sets `agents = true`. A call is one commit
pushed to the wiki's branch, without review. Agents write agent pages only: they create pages and change, move or
delete pages whose `author` starts with `agent:`; a change that touches any other page (a person's, or Spine's), or
moves a page onto one, refuses the whole call and writes nothing. Every page whose text a `put` or `edit` changes
gets `author: agent:<user>` (the token's user; under `serve` the client) and `updated` of today. The forge is used
only by `thal smoke`, which checks the bot's rights there and reports problems as warnings.

Every write needs a valid `wiki-schema.toml` in the repository: without one every write is refused. Errors that
already exist on a changed page or on a page linking to it block a write as well (no baseline yet), so run
`thal validate` on the wiki before you set `agents = true`.

`changes` is a list of `put` (whole page), `edit` (`old` → `new`; `old` must occur exactly once,
overlapping matches count), `move` and `delete`; at most `max_changes` (20) per call, every page that
`put` or `edit` writes at most `max_page_kb` (100 KB). Page paths follow the rules of `read`: a `.md`
file inside the wiki, no `..`, no backslash, no drive (`C:`), no `.git` in any letter case, no control or format characters; `./`, `//`
and a leading `/` are normalized away. Paths matching `ignore` (the source's or the `wiki-schema.toml`'s
globs, which are case-sensitive) or the repository's `.gitignore` are never written, nor is
`wiki-schema.toml`. After the commit the globs are checked once more against git's spelling of the
changed paths, so on a case-insensitive file system (macOS) `schema.md` cannot reach `SCHEMA.md`.
`base` (the `commit` of a read) refuses a change to a page that changed since. Before any push the
validator runs on the change (`--changed-since` semantics): errors block and come back in one answer,
warnings come along.

Writes go through `wikis/<name>.write` in the data directory, a clone of its own (never the read mirror), one at a
time per wiki; when that clone sees a newer commit than the read mirror, the next read pulls. A client that gives up
does not stop a write: it finishes, and its outcome shows only in the server log (`container logs thalamus`; under
`app` `logs/thalamus.log` of the instance; without `[server] log_queries` only the commit SHA and the error class),
not in the call log. Like the mirror, a write killed by a server stop can
leave a git lock file in `<name>.write/.git/` (e.g. `index.lock`): remove it by hand if writes keep failing with
"cannot update the write clone".
