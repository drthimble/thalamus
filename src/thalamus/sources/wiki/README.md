# Source: Wiki

Adapter for a Markdown wiki in a git repository on a forge (Forgejo, GitLab or GitHub). A source
`[sources.<name>]` names its connection with `wiki = "<connection>"`; the `[wikis.<connection>]` block holds `web_url`, `forge`, `branch` and
the token (see [docs/configuration.md](../../../../docs/configuration.md)). Each wiki of an included file becomes a
source of its own. Read tools always; `<name>_write` whenever the source has a token, for those with the source in
`write`, and it writes only agent pages of a wiki whose `_meta/wiki.toml` sets `agents = true` (see "Write tools").

The connection's `web_url` and `forge` give the forge API address and the page links (`thalamus.forges.forge_urls`):
Forgejo `http(s)://<host>/<owner>/<repo>` → API `http(s)://<host>/api/v1/repos/<owner>/<repo>`, page links
`<web_url>/src/branch/<branch>/<path>`; GitLab `http(s)://<host>/<group>[/<subgroup>…]/<project>` → API
`http(s)://<host>/api/v4/projects/<group%2F…%2Fproject>`, page links `<web_url>/-/blob/<branch>/<path>`. A wiki
repository on GitLab (a normal project, not GitLab's built-in wiki) is read the same way: `forge = "gitlab"`, a token
with `read_repository`; it is cloned from `<web_url>.git` like every wiki (tried against gitlab.com, 2026-11-24).
GitHub `http(s)://<host>/<owner>/<repo>` → API `https://api.github.com/repos/<owner>/<repo>` on github.com,
`http(s)://<host>/api/v3/repos/<owner>/<repo>` on GitHub Enterprise Server, page links
`<web_url>/blob/<branch>/<path>`; a fine-grained token limited to the repository, with Contents: Read (and write, for
agents to write; tried against github.com, 2026-11-29: check, push).

| Facade tool | Returns |
|---|---|
| `<name>_search(query, limit=10)` | one hit per page: path, title, snippet of the best section, URL, `author`/`status`/`updated`/`section`, commit |
| `<name>_read(path, at="")` | the whole file including its front matter, scalar front matter fields, `author` (an assumed one too), `facts` (structured content only), `updated`, commit, URL; follows renames (`moved`). `at` (a date `YYYY-MM-DD` or a commit id) reads the page as it was then: no URL, `meta.version_date`, warning `historical` (the current page differs, is the same, or no longer exists at this path) |
| `<name>_list(prefix="", author="")` | path, title and `author`, `updated`, `status`, `sources`, `description` of every page (sorted); `author` keeps only pages of exactly this author, or of all authors starting with it when it ends with `:` (`spine:`, `agent:`) |
| `<name>_check()` | the validator findings of the whole wiki at the current commit: errors, warnings, hints, errors first, at most 50 (then "… and N more"; see "Wiki check") |
| `<name>_history(path="", text="", since="", until="", limit=10)` | the changes of a page (`path`) or the commits that added or removed a text (`text`, optionally only on `path`), newest first: per entry commit, title, date, author, `Client`, pages, merged commits and the changed lines; see "History" |
| `<name>_write(message, changes, base="")` | with a token, only for those with the source in `write`; agent pages only, and only while `_meta/wiki.toml` sets `agents = true`: commit, changed paths, validator issues |

Every wiki needs `_meta/wiki.toml` (`settings.py`, owned by Spine) with a valid `maintainer` (not empty, no
surrounding whitespace, no `:`, not `spine`, no control characters); `accepts`, `pages` (default true) and `agents`
(default false) are optional, unknown keys are errors. Without a valid file `<name>_check` reports the error
`SETTINGS` (fix: the maintainer adds it, with `spine wiki init`/`settings`, or by hand in a wiki without a Spine
sink) and no agent writes. With `pages = true` Spine's fixed files count as `spine`'s without an `author`: the
root `README.md`, `INDEX.md` and `SCHEMA.md`, and `chats/<year>/README.md`; agents may not write these paths there,
not even to create one (the next sink run would overwrite it). Fail-open: while the file is invalid, also when a
newer Spine adds a key this version does not know, the fixed files fall back to the wiki's trust like any page
without `author`, until the file is one this version reads again. Each read judges by the settings of the current commit, an
old version (`at`) too. Spine's topic pages (`author: spine`)
sit in free folders, found by their front matter, not by path; on conflict their "Contradictions" ("Widersprüche"
in the German pack) section lists what the sources say, ranked person > chat > agent, and ✓ marks a quote that
stands verbatim on a person's page.

A page's trust follows its `author` (front matter, one line, trimmed, case-sensitive): a name (a person) keeps the
wiki's trust; `spine:<name>` (a chat
file) is `conversational` (`trust_reason: "written by spine"`), `spine` (a topic page) `unverified` (`"topic page by spine"`:
a summary of its sources nobody checked), `agent:<client>` `unverified` (`"written by an agent"`); a page with
`status: draft` is `unverified` (`"draft"`) whoever wrote it, and a page without `author` keeps the wiki's trust. A
page is never upgraded above its wiki's trust, in `list` too. A wiki from Spine's file is `curated`: the upper bound
its pages downgrade from. An answer's envelope has no trust (`trust=None`): every page item carries the trust it is
delivered with (`authors.delivered`), an item that is no page (a check report, a history entry, a write's commit) none. Pages matching `ignore` are neither indexed nor listed and never written, but can be read by path.
The default (`["**/_*", "**/_*/**"]`) is a convention: a path segment starting with `_` is infrastructure, not a
page (`_template.md`, `_meta/review.md` that Spine writes, a forge's `_Sidebar.md`); `SCHEMA.md` stays searchable,
since agents need the schema to search and to write. A set `ignore` replaces the default: keep `"**/_*", "**/_*/**"`
in your own list. With them, `_…` paths of an agent wiki are neither listed nor writable. A page path (`read` and the
write tools, `pages.page_path`)
is a `.md` file inside the wiki: no `..`, no backslash, no drive (`C:`), no `.git` in any letter case (on a case-insensitive file system `.Git` is the
repository's own directory) nor in a spelling Windows may take for it (`.git.`, `git~1`), no control or format characters (Unicode Cc, Cf, Cs, Zl, Zp); `./`, `//` and a
leading `/` are normalized away.

## Sync

`$THALAMUS_DATA_DIR` is the data directory: `./data` by default under `thalamus serve`, `<instance>/data` under
`thalamus app` (the app sets `THALAMUS_DATA_DIR` to it for its own config).

- Full clone into `$THALAMUS_DATA_DIR/wikis/<name>` (git `HOME` is `$THALAMUS_DATA_DIR/git-home`): cloned into
  `<name>.clone` first and then moved into place, so a killed clone is never adopted. The first
  sync of a process adopts an existing clone only if `HEAD` and `origin/<branch>` resolve and
  `remote.origin.url` equals `<web_url>.git`; otherwise it is deleted and cloned again. `last_sync` of an
  adopted clone is the time of our marker `.git/thalamus-synced` (last successful sync).
- Before a tool call: if the last attempt is older than `pull_ttl`, `git fetch` (15 s; a clone gets
  120 s) and `git reset --hard refs/remotes/origin/<branch>` under a lock; concurrent calls wait for
  that one pull. A sync runs to its end even if the tool call that started it is cancelled; only
  git's own timeouts stop it.
- A failed pull serves the last good state with `stale: true` and the warning `sync_failed`; the
  next attempt follows after `pull_ttl`. Without any successful clone the tools fail with
  "<name> is unavailable".
- Git runs isolated: no system/global config, no prompts, `-c credential.helper=`, no redirects
  (`http.followRedirects=false`), `GIT_CEILING_DIRECTORIES` (git never searches above the mirror).
  The token (`token_env`/`token_file` of the source or else of its connection; optional, without one no `<name>_write`)
  travels only as `http.extraHeader` (`Authorization: Basic base64("thalamus:" + token)`, see `repo.auth_header`;
  the forges take the user from the token, not from the name), never in a URL, `.git/config` or the process
  list.
- A missing or wrong token shows in the log as `could not read Username … terminal prompts disabled`
  (git has no prompt to fall back to), not as 401.
- Run `thalamus smoke` only after the server logged `<name>: indexed N pages …`: two processes working on
  one mirror disturb each other (e.g. a smoke run during the server's first clone). The locks are per process, so
  overlapping syncs fail with `cannot lock ref …` (the server's answers then carry `sync_failed`) and a smoke
  reset can change the tree under the server's wiki check. A scheduled `thalamus smoke` therefore gets its own data
  directory: `THALAMUS_DATA_DIR=/data/smoke thalamus smoke` (one extra clone per wiki on the first run).
- Stopping the server during a sync kills git at shutdown, which can (rarely) leave a git lock file
  (e.g. `index.lock`); every later sync then fails with `sync_failed` until you remove the lock under
  `$THALAMUS_DATA_DIR/wikis/<name>/.git/` by hand (for the write clone: `<name>.write/.git/`, and writes fail
  with "cannot update the write clone"). A killed clone is harmless (see above).

## Search

- Lexical: SQLite FTS5 (trigram, diacritics folded) over the H2 sections; BM25 weights path 1,
  title 5, heading 3, tags 2, body 1. Rebuilt in memory on every new HEAD. The query becomes up to
  32 distinct words of at least 3 characters, edge punctuation stripped, each cut to 64 characters,
  quoted, joined with `OR`.
- Semantic (only with `[semantic]`): section vectors from the OpenAI embeddings API,
  `POST {embed_url}` with the full endpoint (TEI or LiteLLM `.../v1/embeddings`), each text cut to
  `embed_max_chars` (the API cannot ask the server to truncate; default 8000 for 8k-token models
  such as bge-m3, about 1000 for a 512-token model). `embed_model` is sent as `model` (LiteLLM
  routes by it); an optional Bearer key from `embed_token_env`/`embed_token_file` goes to
  `embed_url` only. Vectors are cached in
  `$THALAMUS_DATA_DIR/wikis/<name>.embeddings.sqlite` (key = model + text, so only changed sections are
  embedded again). One background task fills them after a new HEAD, in chunks of
  `batch_size × max_concurrent`, each chunk cached at once (`index_timeout` per request); a search
  never waits for it and uses the vectors that are there. A fill that fails starts again by itself,
  after `pull_ttl` (at least a minute), and more rarely, down to once an hour, while no attempt gets
  further.
- A search takes the FTS top `rerank_candidates/2` pages (their best section) plus the vector top
  `rerank_candidates/2` sections, cuts query and candidate texts to `rerank_max_chars` and lets the
  reranker order them; the best section per page is kept. The reranker is llama-server (llama.cpp)
  `POST {rerank_url}` (Cohere/Jina API); `rerank_url` is the full endpoint (`.../v1/rerank`),
  nothing is appended. An optional Bearer key from `rerank_token_env`/`rerank_token_file` is sent
  to `rerank_url` only. Any server with that API works (e.g. vLLM behind LiteLLM); if it serves
  several models, set `rerank_model` (sent as `model`).
- llama-server needs `--rerank --embedding --pooling rank` and a physical batch that holds one
  query + document pair: `-ub 1024 -b 1024` (llama.cpp does not truncate; both texts are cut to
  `rerank_max_chars`, default 1000 characters, about 600-700 tokens; raise `-ub`/`-b` with it).
- Rerank cost grows with candidates × text length; the defaults 20 × 1000 characters were sized for a
  CPU reranker. If embedding or rerank fails or is too slow (`query_timeout`), the order is lexical
  and the warning `semantic_unavailable` is added.
- Each wiki has its own client: `max_concurrent` applies per wiki and endpoint.
- The model in the cache key is `embed_model`, else the `model` the server reports for a probe
  (TEI: its model id), read once per process: after a model change in TEI restart Thalamus.

## History

`<name>_history` and `<name>_read(at=...)` read the wiki's git history from the mirror's objects. Like every read
tool they first sync the mirror when it is due; the history itself fetches and stores nothing.

- Time axis: the first-parent line of the commit the mirror serves, so a merged pull request counts as one entry at
  its merge (its merged commits are named in the entry). An entry's date is its committer date. A date
  `YYYY-MM-DD` means the end of that day in the time zone of the process (the zone the write tools take `updated`
  from); `since` starts at the beginning of its day.
- Every call reads the served commit `head` once and runs its git queries against that commit: a sync meanwhile does
  not change the entries or versions it returns. Only the lookup of an old path's later name (`moved`) uses the
  mirror's newest rename table and working tree.
- `path`: the changes of that page, with renames followed backwards; an old path that no longer exists is followed to
  its new name (warning `moved`), also when the page was deleted later (then to its last name); a deleted page that
  was never renamed keeps its name. A page's history ends at its creation (or a copy git sees): if an earlier page had
  the same name, the warning `earlier_page` names that creation and the call that lists the earlier page
  (`until=<commit>`); not when the page was created under another name and renamed later (that call would find
  nothing). Each entry carries the commit message, the `Client` trailer of agent writes and the changed
  lines (at most 60 per entry).
- `text`: the commits that added or removed the text (3 to 200 characters, one line, case-insensitive, fixed text, no
  regex), on all pages outside `ignore` or only on `path` (an ignored page too); the diff shows the hunks that hold
  the text.
- Budget, in both modes: about 600 diff lines per answer. The entry that crosses it comes whole; the entries after it
  come without their diff and name the call that returns one of them with its diff (the same arguments,
  `until=<the newer entry>`, `limit=1`), and `<name>_read` with `at` for a whole page.
- Paging: at most `limit` entries (1 to 50); if there are more, the warning `more` names the commit to pass as
  `until`. `until` must be the commit of an entry (main line), not a merged commit. `nothing_found` says that an
  empty answer is empty, and for which path, text and bounds.
- `read(at=...)` marks an old version with `historical` and says whether the current page differs or no longer
  exists. An old path is read under the name the page had then (warning `moved`): later renames are followed
  forwards, for a deleted page to its last name ("the page no longer exists (last at <name>)").
- Slow searches end with an error that asks to narrow the search with `since`; a git failure is a generic error (git's
  own text goes to the log).

The text search ignores case for non-ASCII letters too ("äpfel" finds "Äpfel", "Maße" finds "MAẞE"): git's `-i` folds
ASCII letters only, and a UTF-8 locale did not help in the Alpine container, so a text with such letters is searched
as an escaped extended regex (`--pickaxe-regex`) in which each of them is an alternation of its forms, e.g. `(ä|Ä)`,
`(ß|ẞ)`; a letter whose other case is ASCII (dotless `ı`) stays as it is. The hunks shown are picked with the same
rule in Python (not `casefold`, so "Maße" does not show "Masse"). All git calls run with `LC_ALL=C`.

Known limits: a rename with less than 50% similarity shows as delete plus create. A page that is very similar to an
existing page when it is created can be labelled "copied from <page>". The earlier page of a reused name needs the
second call that `earlier_page` names; an earlier page of the name a page had before a rename gets no warning. When no
page has a name at the current commit, a name reused after its page was renamed away leads `history` and a current
`read` to the old page's last name (warning `moved`), even when the newer page of that name is the one meant; `read`
with `at` a date of the newer page reads that page and says it no longer exists.

## Format v2

Search, read and list use front matter (`author`, `updated`, `status` as meta fields; the trust by `author` and
`status: draft`, see the top) but not `wiki-schema.toml` (the wiki check reads it, see below), and they do not judge
age: the source's `purpose` tells agents how to read `updated` and `stale_after`. The write tool loads
`wiki-schema.toml` from the write clone (see "Write tools"). `thalamus validate <repo>` checks the format; its rules
(`base = 2`, one function per code) are in `schema/rules.py`. The validator refuses a symlinked
`wiki-schema.toml` and `$ref`, `$dynamicRef` or `$recursiveRef` in its front matter schemas, so it never reads
outside the clone or the network. Heading anchors are checked the way the forge builds them: `anchors =
"forgejo"` (default), `"gitlab"` or `"github"` (each forge's rule: its class's `slug`). A page's kind follows its
`author` (`human`, `chat`, `topic`, `agent`, see the top); `[kinds.<kind>]` adds a front matter schema (`frontmatter`,
combined with `[frontmatter]`) and `skip_rules`, issue codes not reported for pages of that kind (an unknown code is a
schema error; index pages have no kind; Spine's schema skips `FRESH` for chat files). A human page with `template: <name>` is checked against
`_templates/<name>.md`: its `##` headings are required sections (`SECTION`), its `- **Key**:` lines expected keys
(`KEYS`); a template that does not exist (exact spelling) is the error `TEMPLATE`. `FRESH` (a hint) marks a page
whose `updated` is more than its `stale_after` days old (whole days of at least 1, or `never`); without it
`max_age_days` of `wiki-schema.toml` counts (default 365). `ignore` in `wiki-schema.toml` affects the validator and
the write tool (those paths are never written); for search, read and list only the source's own `ignore` (config)
counts.

Facts are list items with a bold key: `- **Key**: Value` (or `* `), optionally as a task item with `[ ]`, `[x]` or
`[X]` before the key. Spine's chat files carry no hard facts. The key is the bold text without a trailing colon, the
value the rest of the line as written (backticks and the
group in parentheses included); the first item with a key wins, items in fenced code do not count. `read` returns
them as `meta.facts`; the keys of a page's template warn (`KEYS`, case ignored) when one is missing.

## Wiki check

`check.py` (V1 spec §9.7). On a new HEAD of the read mirror `refresh()` starts one background run of
`validate_repo` over the whole wiki (only after `start()`; `<name>_check` and `thalamus smoke` run it on demand). The
run holds the mirror's lock (`WikiMirror.examine`, a worker thread) and reads the HEAD under it: no sync resets
the working tree midway, and the result belongs to exactly that HEAD. Search, read and list calls whose mirror is
not due and whose index is of the current HEAD never touch the lock; a due sync and `invalidate()` (around a write)
wait for what holds it: at most the index build of a new HEAD, which takes the same lock (measured: about 5 s for
3,700 pages of 7 KB), and the check run after it (41 ms for 74 pages, 0.94 s for 3,700). A result counts only for its
own HEAD: until the run for a new HEAD is done no answer carries the notice. Hints (`FRESH`) are as of the run: a wiki without new commits keeps the hints of its
last run.

- Notice `wiki_issues` on search, read and list answers whose HEAD has validator errors: "<E> errors and <W>
  warnings in this wiki (background check, not caused by this call): list them with <name>_check; fix them with
  <name>_write if you have it (agent pages only), otherwise tell the user"; with a `SETTINGS` error it ends "…; tell
  the user" (no agent writes then). Warnings and hints alone give none.
- An invalid `wiki-schema.toml` gives the notice "the wiki check could not run: … (only a human may change
  wiki-schema.toml); not caused by this call", without server paths; a `SETTINGS` error found before it stays
  ("…; also 1 errors: list them with <name>_check, tell the user; …", and in `<name>_check`'s refusal). Any other exception is logged with its
  traceback and reported as "unexpected error, see the server log", with no new run until the next HEAD. Without
  `wiki-schema.toml` the wiki is not checked and gets no notice.
- The write clone never feeds the check: after a write the read mirror is due at once, and the next read starts the
  run for the new commit.
- `thalamus smoke` waits for the run: errors → warning "check: <E> errors, <W> warnings; list them with <name>_check",
  an invalid schema or an unexpected error → "check could not run: …" (exit 2). A scheduled smoke run needs its
  own `THALAMUS_DATA_DIR` (see "Sync").

## Write tools

`write.py` (V1 spec §9.6). A source with a token (its own or its connection's) has a `WikiWriter` and the tool
`<name>_write`, offered to those with the source in `write`; whether agents may write at all, the wiki says
(`settings.why_not` is None: valid `_meta/wiki.toml` with a maintainer and `agents = true`; a missing, invalid or
symlinked file, or one without `agents = true`, counts as no, and `why_not` says why).
Agents write agent pages only: they create pages and change, move or delete pages whose `author` starts with
`agent:` (`authors.kind_of`). The writer works in its own clone `$THALAMUS_DATA_DIR/wikis/<name>.write` (a second
`WikiMirror` with TTL 0 and a `Git` runner whose commits are by `Thalamus`), one write at a time per wiki
(`asyncio.Lock`), shielded like the sync. Per call:

1. Check the input without git: the caller's user (`core.access.CLIENT`, which the MCP interface sets to the
   token's user; under `serve` the client's name); `message` one line of at most 200 characters without control
   or format characters (Unicode Cc, Cf, Cs, Zl, Zp, e.g. NUL, soft hyphen, zero-width joiner, bidi marks; a
   no-break space is fine); `max_changes`; page paths as for `read` (`page_path`, normalized; an error names
   `changes[i]`); no NUL in the text of `content`/`new`; `base` as 7–40 hex characters.
2. `ensure()` (fetch, `reset --hard origin/<branch>`). If the read mirror stands on another commit than
   `origin/<branch>`, it is due at once: an agent told to read the pages again sees what this write saw. Then `clean -fdx`;
   `_meta/wiki.toml` of that commit must be valid and set `agents = true` ("<name> does not allow agents to write
   (_meta/wiki.toml); nothing was written", per write, as a pull may change it; the tool stays registered); then load
   `wiki-schema.toml`: missing or invalid → refused.
3. With `base`: refuse if a touched path (`path`, `to`) differs between `base` and `origin/<branch>`.
4. `apply_changes`: first, before anything is written, every existing page a change finds (a `put` onto it, `edit`,
   `delete`, either end of a `move`) must be an agent page; a page that cannot be read counts as a human's. One
   that is not refuses the whole call ("… is not an agent page (a <kind> page) …; nothing was written"); so does
   any path of Spine's fixed files in a wiki with `pages = true`, existing or not ("… is one of Spine's fixed files
   in this wiki (pages = true) …"). Then, in
   order, it refuses paths not in normalized form, ignored paths (source `ignore` plus `wiki-schema.toml`
   `ignore`), symlinks on the way and pages written by `put`/`edit` above `max_page_kb` (a `move` or `delete` of a
   larger page is fine). `edit` needs `old` exactly once; overlapping matches count (`aa` in `aaa` is ambiguous).
   Reads and writes bytes (line endings stay). A file system refusal (a name over 255 bytes, missing permission)
   comes back as "cannot apply (…)"; every error names `changes[i] (<op> <path>)`. After the last change every
   page whose bytes a `put` or `edit` changed (followed through later moves) gets `author: agent:<user>` and
   `updated: <today>` (`page.with_author`, `page.with_updated`, the validator's `date.today()`): the top-level line
   replaced, else added before the closing marker, or a front matter block added. Each must then read as an agent
   page with exactly one `author` line in its front matter (a second one would make it a human's, an indented one
   in a block scalar Spine's own, which reads every `key: value` line; broken YAML a human's) or the call is refused
   before any of them is stamped. Last, so an `edit` may still quote the old lines; a `move` alone changes neither.
5. `git add --all`; a file the repository's `.gitignore` leaves out → refused (it would be validated but
   not committed); nothing staged → "nothing to change". Commit with the trailer `Client: <user>`.
6. The changed paths in git's spelling: with `base` the check of step 3 again (on a case-insensitive file
   system `HOST.md` is `host.md`), then no match with an ignore glob (`schema.md` is `SCHEMA.md`). Then
   `validate_repo(clone, changed_since=<origin/<branch>>)`; errors → `SourceError` with up to 50 issue
   lines, then "… and N more" (pages outside the change marked "(not in your change)").
7. Push `HEAD:refs/heads/<branch>`; afterwards the read mirror is due at once (`invalidate` waits for a sync in
   flight). On a failed push one fetch decides: the commit is an ancestor of `origin/<branch>` → landed (e.g. a
   timeout after the remote took it, or someone pushed on top since); `<branch>` moved otherwise → "moved while
   writing; nothing was written, call again"; else "rejected (write permission or branch protection?)"; the fetch
   fails → "could not check whether the push … landed; read … before calling again".
   Every confirmed push is logged with branch and commit, an unconfirmed one as a warning.

Error texts carry no absolute server paths: `schema.without_root` cuts the write clone's path from schema and
validator errors, and why the clone could not be updated goes to the log only. Paths in messages are cut
to 200 characters. No force push, no ref deletion; every refspec is built in `write.py`.

The forges live in `src/thalamus/forges/`, one file per forge (`forgejo.py`, `gitlab.py`, `github.py`), their
protocol and shared parts in `base.py`, the registry `FORGES` in `__init__.py`. Each class has its name on the pages
(`NAME`), its address rules (`api_of`, `page_prefix`), its anchor rule (`slug`) and `check`; only `thalamus smoke`
calls the forge's API. `check` reads the rights of the token's user, not the token's scope: Forgejo and GitHub
`GET {api_url}` → `permissions`; GitLab the user's role (`GET /user`, `GET {api_url}/members/all/<id>`: Developer may
push, Maintainer counts as admin). Both are warnings in `thalamus smoke`, never errors (the reads decide whether the
source works): no push right → "forge: … cannot push …; <name>_write will fail", only if the wiki allows agents
(`_meta/wiki.toml`; else a read-only token is enough), admin rights → "forge: … use a bot user without admin" (on
GitHub the owner of a personal repository is always admin: give the agent an account of its own). The token goes
in `Authorization: token …` (Forgejo), `PRIVATE-TOKEN` (GitLab) or `Authorization: Bearer …` (GitHub), with no
redirects and 15 s for the whole request (`asyncio.timeout`). Adding a forge: one file there, one entry in
`ForgeName` and `FORGES`. `api_url` is no config key: it is the API address derived from the connection's
`web_url` (see the top), handed to the source in the internal `forge` field of its resolved section (`ForgeConfig`),
which also requires a host and no query or fragment (it is logged on every failure). A failing API call becomes the
smoke warning "forge: forge API not usable (<exception type>); …"; the details, with up to 300 characters of the
forge's answer, go to the log.
