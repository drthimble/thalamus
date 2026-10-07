# Source: Wiki

Read-only adapter for a Markdown wiki in a git repository (e.g. Forgejo). One `[sources.<name>]`
section with `type = "wiki"` per wiki.

| Facade tool | Returns |
|---|---|
| `<name>_search(query, limit=10)` | one hit per page: path, title, snippet of the best section, URL, `type`/`status`/`updated`/`section`, commit |
| `<name>_read(path)` | the page without front matter, scalar front matter fields, `facts` (structured content only), `updated`, commit, URL; follows renames (`moved`) |
| `<name>_list(prefix="")` | path, title and `type` of every page (sorted) |

Pages with `status: draft` are downgraded to `unverified` (`trust_reason: "draft"`; never upgraded), in
`list` too. Pages
matching `ignore` (default `_*.md`, `**/_*.md`) are neither indexed nor listed but can be read by path.

## Sync

- Full clone into `$KP_DATA_DIR/wikis/<name>` (git `HOME` is `$KP_DATA_DIR/git-home`): cloned into
  `<name>.clone` first and then moved into place, so a killed clone is never adopted. The first
  sync of a process adopts an existing clone only if `HEAD` and `origin/<branch>` resolve and
  `remote.origin.url` equals `repo_url`; otherwise it is deleted and cloned again. `last_sync` of an
  adopted clone is the time of our marker `.git/kp-synced` (last successful sync).
- Before a tool call: if the last attempt is older than `pull_ttl`, `git fetch` (15 s; a clone gets
  120 s) and `git reset --hard refs/remotes/origin/<branch>` under a lock; concurrent calls wait for
  that one pull. A sync runs to its end even if the tool call that started it is cancelled; only
  git's own timeouts stop it.
- A failed pull serves the last good state with `stale: true` and the warning `sync_failed`; the
  next attempt follows after `pull_ttl`. Without any successful clone the tools fail with
  "<name> is unavailable".
- Git runs isolated: no system/global config, no prompts, `-c credential.helper=`, no redirects
  (`http.followRedirects=false`), `GIT_CEILING_DIRECTORIES` (git never searches above the mirror).
  The token (`token_env`/`token_file`, optional) travels only as `http.extraHeader`
  (`Authorization: Basic base64("kp:" + token)`, see `repo.auth_header`), never in a URL,
  `.git/config` or the process list.
- A missing or wrong token shows in the log as `could not read Username … terminal prompts disabled`
  (git has no prompt to fall back to), not as 401.
- Run `kp smoke` only after the server logged `<name>: indexed N pages …`: two processes working on
  one mirror disturb each other (e.g. a smoke run during the server's first clone).
- Stopping the server during a sync kills git at shutdown, which can (rarely) leave a git lock file
  (e.g. `index.lock`); every later sync then fails with `sync_failed` until you remove the lock under
  `$KP_DATA_DIR/wikis/<name>/.git/` by hand. A killed clone is harmless (see above).

## Search

- Lexical: SQLite FTS5 (trigram, diacritics folded) over the H2 sections; BM25 weights path 1,
  title 5, heading 3, tags 2, body 1. Rebuilt in memory on every new HEAD. The query becomes up to
  32 distinct words of at least 3 characters, edge punctuation stripped, each quoted, joined with `OR`.
- Semantic (only with `[semantic]`): section vectors from TEI `/embed`, cached in
  `$KP_DATA_DIR/wikis/<name>.embeddings.sqlite` (key = model + text, so only changed sections are
  embedded again). One background task fills them after a new HEAD, in chunks of
  `batch_size × max_concurrent`, each chunk cached at once (`index_timeout` per chunk); a search
  never waits for it.
- A search takes the FTS top `rerank_candidates/2` pages (their best section) plus the vector top
  `rerank_candidates/2` sections, cuts query and candidate texts to `rerank_max_chars` and lets the
  reranker order them; the best section per page is kept. The reranker is llama-server (llama.cpp)
  `POST {rerank_url}/v1/rerank` (Cohere/Jina API), with an optional Bearer key from
  `rerank_token_env`/`rerank_token_file`, sent to `rerank_url` only.
- llama-server needs `--rerank --embedding --pooling rank` and a physical batch that holds one
  query + document pair: `-ub 1024 -b 1024` (llama.cpp does not truncate; both texts are cut to
  `rerank_max_chars`, default 1000 characters, about 600-700 tokens; raise `-ub`/`-b` with it).
- Rerank cost grows with candidates × text length; the defaults 20 × 1000 characters were sized for a
  CPU reranker. If embedding or rerank fails or is too slow (`query_timeout`), the order is lexical
  and the warning `semantic_unavailable` is added.
- Each wiki has its own TEI client: `max_concurrent` applies per wiki and endpoint.
- After a model change in TEI restart the proxy (the model id is read once per process).

## Format v2

The source reads front matter (`type`, `updated`, `status` as meta fields; `status: draft` → `unverified`)
but not `wiki-schema.toml`, and it does not judge age: the source's `purpose` tells agents how to read
`updated`. `kp validate <repo>` checks the format; its rules (`base = 1`, one function per code) are in
`schema/rules.py`. The validator refuses a symlinked `wiki-schema.toml` and `$ref`, `$dynamicRef` or
`$recursiveRef` in its front matter schemas, so it never reads outside the clone or the network. Heading
anchors are checked the way Forgejo builds them. `ignore` in `wiki-schema.toml` affects only the validator;
the source's own `ignore` (config) is separate.
