# The app

`thal app` serves `/mcp` and five pages in the browser, on `127.0.0.1` (see "Clients on other computers"), in
English or German. Its users, groups
and tokens live in the instance's database, so a client gets its token on a page, not from the config file.

## Starting and stopping

`thal app [--config PATH] [--include PATH] [--no-browser | --quit | --url | --backup-list]`:

- without options it serves the pages and `/mcp` on `127.0.0.1:<port>` and opens the browser; if the app of this
  instance runs already, it opens that one (not with `--no-browser`), prints its address and exits.
- `--config PATH`: the instance of that file (it must exist) instead of the user's instance folder.
- `--include PATH`: adds PATH to `include` of the instance's `thalamus.toml` unless it is there (a running app
  picks it up too).
- `--no-browser`: starts without opening the browser.
- `--quit`: stops the running app and waits until it has stopped (up to 15 s).
- `--url`: prints the start URL of the running app. `--quit` and `--url` create nothing. When an app runs whose key
  `secrets/app.secret` is gone, neither can reach it: exit 2; quit it on its page.
- `--backup-list`: prints what an update of Dr.Thimble must save of the instance, as one JSON object in ASCII:
  `{"version": 1, "build": …, "databases": […], "files": […], "folders": […]}`, with the absolute paths (links
  resolved) of `thalamus.db`, `thalamus.toml` and `secrets/`, only those that exist. `data/` and `logs/` are left
  out. `build` is the Dr.Thimble build of the installed version, `null` without one. It creates nothing and does not
  read the config file; if it cannot tell (such as a path it may not look at), it says why and exits with 2.

"Quit" in the sidebar stops Thalamus, the pages and `/mcp`. The browser opens a start URL with a key; a tab without
it shows "Locked": run `thal app` again.

### Clients on other computers

The app listens on `[server] host` of its `thalamus.toml`: `127.0.0.1` (the default, this computer only) or
`0.0.0.0` (every address, so that clients on other computers and in containers reach `/mcp`). The pages answer only
under `127.0.0.1` or `localhost` and only to this computer either way: a request under another address or from
another computer gets 403. What a reverse proxy on this computer passes on counts as from this computer
(`X-Forwarded-For` is ignored). `/mcp` needs a token anyway.
Another value of `host` stops the start with exit 2; the launcher, Spine and the pages need `127.0.0.1`. It is set
on the Server card (Sources → Search & server) or in the file and takes effect at the next start; until then the
card shows "restart needed". The snippets on Access name `[server] public_host` (e.g. `myhost.local` or the LAN
address), which takes effect at once; without it they keep `127.0.0.1`, and with `0.0.0.0` add a note that a client
elsewhere puts this computer's address there (on macOS the firewall may ask once whether Python may accept incoming
connections).

A taken port stops the start with exit 2 (`port 8700 is taken; change [server] port in …`). There is no fallback
port: the clients know this one. All exit codes: [operations.md](operations.md).

## The instance folder

Without `--config` the instance folder is `~/Library/Application Support/thalamus` on macOS,
`%LOCALAPPDATA%\thalamus` on Windows, and `$XDG_DATA_HOME/thalamus` or `~/.local/share/thalamus` elsewhere. It holds
`thalamus.toml` (created on the first start with `[server] port = 8700`; the pages edit it and keep your comments),
`thalamus.db` (users, groups, token hashes), `secrets/` (mode 0700: the app's secret and upstream tokens pasted on
the pages), `data/` (wiki clones, caches, the call log `data/logs/calls.jsonl`) and `logs/` (`thalamus.log`).
The folder of your user, `secrets/`, `data/`, `logs/` and the database are created so that only your own user account can
read them (macOS, Linux). In that folder each start also takes the rights of others from the database, `secrets/`,
`data/` and `logs/`; in a folder you chose with `--config`, what is there already keeps its rights.

Whenever the database has no user, the start creates one named after your OS account (`me` if that name breaks the
name rule) who reads `@all`.

A new instance has no sources: add a connection and a source on Sources (or `--include` Spine's file), then connect
a client on Access.

## The pages

- **Overview**, the start page: Thalamus at a glance. Tiles: the sources by state (with "not reachable since …") and
  the last reload, the problems of the last 24 hours (errors and warnings), the calls today and yesterday, and who is
  set up: the tokens, users and groups; each number links to the page with the details. Above them the live state's
  warnings. The card **Server** shows where the app listens (`127.0.0.1:8700`) and whether only this computer or also
  clients on other computers reach it, "restart needed" while the file's `host` or `port` differ from that, the note
  "Queries are logged" with `[server] log_queries`, and "Connect a client", which leads to Access: a client gets the
  address there together with its token. The card **Companion apps** shows only while the
  config includes a `spine.toml`, with Spine's row: "**Spine**: collects your chats and writes the wikis and banks".
  The row loads on its own, so the page never waits for Spine: `spine-app --url --config <spine.toml>` (at most 3 s)
  says whether it runs. **Spine is running.** comes with **Open ↗** (as **Spine ↗** in the sidebar), **Spine is not
  running or does not answer.** with **Start**, which starts Spine as `spine-app --config <spine.toml> --no-browser`,
  detached, its output appended to `logs/spine.log`, and waits until it answers (up to 20 s); meanwhile the row says
  **Spine is starting …** and updates itself every second. A start that fails says so with the last lines it wrote
  to `logs/spine.log` ("no output, see logs/spine.log" when it wrote none) and offers **Start** again. Without
  `spine-app` the row says Spine is not installed. A second click while a start runs starts nothing; one while Spine
  runs already is harmless (Spine starts no second app and ends with 0). There is no **Stop**: Spine is the base the
  wikis and banks come from, and quitting Thalamus never ends it. A second row shows Colliculus while its switch
  is on in that `spine.toml` (`[app] colliculus`, **Start Colliculus with Spine**): whether it runs
  (`colli app --url`, at most 3 s), with **Open ↗** when it does. Thalamus neither starts nor stops it; Spine does.
- **Sources**: three tabs. **Sources** lists the own and included sources, one row each with chips for state
  (ready, warming up, error, "not reachable since …"; a wiki embedding for the search by meaning shows "embedding
  done/total" until it is through), trust, token and the like, with purpose, warnings, notices
  and a line of help. **Connections** lists the connections. **Search & server** holds the cards of `[semantic]`,
  `[search_all]` and `[server]`. "Edit" folds out the form of an own connection or source, or the override of an
  included source, under its row (an inherited or default value shows grey in the field); the forms that add one
  ("Add Wiki source", "Add Hindsight connection" etc.) fold out under the list. "Save" saves a new entry and a
  change alike; "Remove" takes an own entry out of the file. A source's own token (rare: one that differs from its
  connection's) is under "Advanced". A token is set as "Local token" (pasted; stored as a
  file in `secrets/`, taken over at once) or "From an environment variable (server)" (the variable's name; for
  `thal serve`, read only at the start). The forms of `[semantic]`, `[search_all]` and `[server]` fold out in
  their cards: `[semantic]` in the parts Embedding and Reranking (each naming the HTTP API its endpoint must speak),
  `[server]` with host, port, public_host, name and log_queries; the minor settings fold under "Advanced". A long
  purpose is written into the file as a `"""` block with line breaks (it reads back unchanged). Every field of a
  form has a line of help.
- **Check** (a button on Sources for each active source, each connection in use and `[semantic]`): runs the source's
  smoke test (as `thal smoke`), probes the connection with its token (a wiki: `git ls-remote` of its branch and,
  the forge's API for the token's rights; Hindsight: the MCP tool list of a bank a source names on it, a warning when
  none does; LightRAG: the first page of documents) or one embedding and one rerank of a fixed probe text, in the
  running app; a panel at the top of the page shows the result and the log lines of the check. A check sends only fixed probe texts, nothing of a user,
  so the panel shows foreign error texts (an upstream's answer) in full even with `[server] log_queries` off, and
  these lines reach the app log unshortened as well.
- **Access**: the tokens; under them, per client (Claude Code, Claude Desktop, Hermes Agent, another client),
  "Connect …" folds out the form that makes one ("Create token"; see [clients.md](clients.md)). "Delete" revokes a
  token from the next request on.
- **Users & groups**: two tabs, the users (a table with a filter by name, email or group) and the groups, each with
  what it reads and writes in effect. "Edit" opens an entry's own page with its form (`/users/user/<name>`,
  `/users/group/<name>`); "Add user" and "Add group" open an empty one. A name cannot be changed: delete the entry
  and create it anew. Deleting goes through a page that says what it costs first: a user's tokens, whose agents lose
  access at once, or per member of a group the rights it loses; "Delete permanently" does it. Rights:
  [architecture.md](architecture.md).
- **Log**: the details behind the Overview's tiles: the problems of the last 24 hours bundled (failed calls and the app log's warnings and errors); the amount of calls of the last 7 days in three cards, per day, tool and source, each row a bar of its calls with the failed part in red. Only
  with `[server] log_queries` a banner says "Queries are logged" and a list shows the latest calls: who called which
  tool with which arguments, outcome, items, duration; never results (see "Call log" in
  [operations.md](operations.md)).
- **Spine** (only while the config includes a `spine.toml`): opens the running Spine app in a new tab, through
  `spine-app --url --config <spine.toml>` (a Spine version with `--url` is needed); if Spine is not installed or not
  running, a page says so.
- **Colliculus** (only while its switch is on in the included `spine.toml`; without the file, or while it cannot be
  read, there is no link): the same, through `colli app --url`.

The pages follow the system's light or dark mode. Their texts are in the catalogs
`src/thalamus/interfaces/web/i18n/en.toml` and `de.toml`.

## Spine and Dr.Thimble

Thalamus' card "Companion apps" (Overview) starts Spine with `spine-app --config <spine.toml> --no-browser`
(detached, output in `logs/spine.log` of Thalamus' instance) and asks it with `spine-app --url --config <spine.toml>`;
it never calls `spine-app --quit`. Beyond including `spine.toml`, Thalamus reads only the switch `[app] colliculus`
there, for its link to Colliculus, and never writes the file.

Thalamus' row on Spine's card "Companion apps" starts Thalamus with
`thal app --include <spine.toml> --no-browser`, opens the output of `thal app --url` in a tab (exit 0 means
running) and stops it with `thal app --quit`. Spine never reads or writes `thalamus.toml`.

What Spine and [Dr.Thimble](https://github.com/drthimble/drthimble) (the package that installs Spine,
Thalamus and Colliculus together) rely on, so a change here needs a change there: the project name `thalamus` and the command
`thal`, also under its older name `thalamus`, which Spine and the installers call;
`thal app` with `--include`, `--no-browser`, `--url` (exit 0 and the URL when the app runs, 1 when not),
`--quit` and `--backup-list`; the instance folder above, which the installers name; `spine-app --url --config` and
`spine-app --config … --no-browser` (exit 0 also when Spine runs already); the connection blocks `[wikis.*]` and
`[hindsight.*]`, whose keys Dr.Thimble's build compares with Spine's; the shared files, byte-identical in the apps that have them (below `interfaces/web/` `static/base.css`,
`static/htmx.min.js`, the icons of the apps, day and night, `templates/locked.html` and `templates/bye.html`; `instance.py`
and `running.py` below `app/`, `core/toml_file.py`; with Colliculus alone also `security.py`, `session.py`, `language.py`,
`sidebar.py`, `companion.py`, `i18n/__init__.py` and `templates/` `forbidden.html`, `companion.html` and
`_companion.html` below `interfaces/web/`); and both tools in the same uv tool bin folder: a start from the bundle or the Start menu
has no PATH with that folder, so Spine finds `thalamus`, and Thalamus finds `spine-app`, next to its own program
first. Dr.Thimble lists its whole contract in
[docs/contract.md](https://github.com/drthimble/drthimble/blob/main/docs/contract.md).
