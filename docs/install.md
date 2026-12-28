# Installation

Four ways: Dr.Thimble for users, from PyPI with uv, from source with uv for developers, and the container for a server. Thalamus
needs Python 3.14 or later and git (the wikis are git repositories).

## Dr.Thimble

[Dr.Thimble](https://github.com/drthimble/drthimble) installs Spine, Thalamus and Colliculus together from one zip, on
macOS and Windows (and Linux, without a shortcut), with exactly the package versions of the committed `uv.lock`. Its
README says how to install, update and uninstall.

Dr.Thimble makes no shortcut for Thalamus and does not start it. Thalamus runs when Spine's switch **Start Thalamus
with Spine** is on (Spine's settings page **Data & instance**), or by hand: `thalamus app --include <spine.toml>`
once, then `thalamus app`. Then connect your clients on the page Access ([the app](app.md)).

## From PyPI with uv

```bash
uv tool install drthimble-thalamus
thalamus app
```

The package is called `drthimble-thalamus`, as PyPI's `thalamus` is a different project; the command is `thalamus`. uv
takes the newest versions of the packages Thalamus needs, Dr.Thimble the ones it was tested with.

To try it without installing it: `uvx drthimble-thalamus app`.

## From source with uv

In a checkout:

```bash
uv sync                  # the locked versions of uv.lock, into .venv
uv run thalamus app      # the app; or uv run thalamus serve
```

Or install the command `thalamus` as a uv tool (uv lists it as `drthimble-thalamus`):

```bash
uv tool install .        # fetches Python 3.14 if needed; resolves the dependencies anew (it does not read uv.lock)
thalamus app
```

`thalamus app` opens the pages in the browser; [app.md](app.md) describes them, the instance folder and the options.

### thalamus serve

`thalamus serve` runs only `/mcp`, without pages and without a database: its clients are the `[clients.*]` of the
file. A local start from the example:

```bash
uv sync
cp thalamus.toml.example thalamus.local.toml    # git-ignored (*.local.toml)
uv run thalamus token new laptop
```

`token new` prints the token once, then the block for the config:

```text
token for laptop (shown once, hand it to the client):
  <token>

add to the config:
  [clients.laptop]
  token_sha256 = "<hash>"
  read = []
```

The example is the container's and does not start unchanged. In `thalamus.local.toml`:

- `[server]`: `host = "127.0.0.1"`.
- Connections: replace each `token_file = "/run/secrets/…"` with a variable: `token_env = "FACTS_WIKI_TOKEN"` in
  `[wikis.facts]` (a Forgejo token with `read:repository`, `write:repository` if agents may write there), whose `web_url` you
  point at your own repository, `token_env = "HINDSIGHT_TOKEN"` in `[hindsight.mini]`, whose `url` you
  set to your Hindsight server (its base address), and `rerank_token_env = "RERANK_TOKEN"` in `[semantic]`. If you keep
  LightRAG, set `url` in `[lightrag.books]` to its local address (e.g. `http://127.0.0.1:20005`) and
  `token_env = "LIGHTRAG_TOKEN"`.
- Delete what you do not run: `[sources.stories]` and `[lightrag.books]` without LightRAG; `[semantic]` and
  `[search_all]` without embedding and rerank servers (`[search_all]` needs `[semantic]`). A right that names a
  deleted source is only a warning.
- Replace the example `[clients.*]` with the printed block and fill its `read`, e.g. `read = ["@all"]`.

```bash
export THALAMUS_CONFIG=thalamus.local.toml FACTS_WIKI_TOKEN=<forgejo token> HINDSIGHT_TOKEN=<hindsight token> RERANK_TOKEN=<reranker api key>
export LIGHTRAG_TOKEN=<lightrag api key>    # only if you keep LightRAG
uv run thalamus smoke    # one test query per source
uv run thalamus serve    # /mcp on 127.0.0.1:8000
```

### Development

```bash
uv sync
uv run pytest
```

## Container

The `Dockerfile` builds a two-stage image on `python:3.14-alpine`: the build stage installs the locked dependencies
of `uv.lock` (`uv sync --locked --no-dev`), the runtime stage holds the virtualenv and git, no uv. The image runs
`thalamus serve` with `THALAMUS_CONFIG=/config/thalamus.toml` and `THALAMUS_DATA_DIR=/data` as uid 10001 (user
`thalamus`) and exposes port 8000; its clients are the `[clients.*]` of that file. `<version>` is the one in
`pyproject.toml`.

### Apple Container

```bash
container build -t thalamus:<version> .
container run -d --init --name thalamus \
  --network ai_shared --network ai_internal \
  -p 0.0.0.0:<port>:8000 -m 512M \
  -v thalamus-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  thalamus:<version>
```

- **`--init`.** `thalamus serve` runs git subprocesses; an init process reaps them (PID 1 would not).
- **Mounted files.** `/path/to/config/thalamus.toml` (a copy of `thalamus.toml.example` with real hashes and `url`s; it
  keeps `[server] host = "0.0.0.0"` and `port = 8000`), `/path/to/secrets/hindsight_token` (the Hindsight API key),
  `/path/to/secrets/facts_wiki_token` (Forgejo token: `read:repository`, `write:repository` if agents may write there),
  `/path/to/secrets/reranker_token` (llama-server API key) and `/path/to/secrets/lightrag_token` (LightRAG API key,
  only with a LightRAG source). All must be readable by uid 10001 (`thalamus`, the user the image runs as); secrets
  must be printable ASCII (no BOM, no line break inside). Alternative to the secrets mount: pass a token with
  `-e HINDSIGHT_TOKEN=…` and use `token_env = "HINDSIGHT_TOKEN"` instead of `token_file` (likewise for the wiki, the
  reranker and LightRAG).
- **Data volume.** A fresh named volume may be root-owned. If `thalamus serve` reports "cannot create the call log
  directory", fix it once:
  `container run --rm -u 0 --entrypoint chown -v thalamus-data:/data thalamus:<version> 10001 /data`
- **After start:** `container logs thalamus`, then
  `container exec thalamus env THALAMUS_DATA_DIR=/tmp/thalamus-smoke thalamus smoke`. With its own data directory the
  smoke clones the wikis afresh into the container's `/tmp` and leaves the server's mirrors alone (see "Wiki check"
  in [operations.md](operations.md)). `container exec thalamus ps` shows the init process as PID 1, `thalamus` as
  PID 2.
- **Networks.** The first network (`ai_shared`) carries the published port and egress; Hindsight and LightRAG are
  reached by container name via `ai_internal`. If a host process or a web UI on the host needs their ports, publish
  them on `127.0.0.1` only; Thalamus never uses those host ports (from inside a container a port bound to the host's
  `127.0.0.1` is not reachable).

> **DNS fallback.** Bare hostnames may not resolve across custom networks (apple/container#1809).
> If `thalamus smoke` cannot reach `hindsight`, take the container's IP from `container inspect hindsight`
> and put it into the `url` of the `[hindsight.*]` connection (`http://<ip>:8888`).

Before others use it, go through the hardening checklist in [operations.md](operations.md).

### Docker

The same image and mounts; a fresh named volume takes the owner of `/data` from the image, so the `chown` above is
not needed. Without the custom networks every `url` in the config must be reachable from the container (a LAN
address instead of `hindsight`).

```bash
docker build -t thalamus:dev .
docker run -d --init --name thalamus \
  -p 127.0.0.1:8000:8000 -m 512m \
  -v thalamus-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  thalamus:dev
docker exec thalamus env THALAMUS_DATA_DIR=/tmp/thalamus-smoke thalamus smoke
```

## Windows

The tests run on Linux, macOS and Windows. Prerequisite: Git for Windows (`git` on `PATH`).
`uv tool install .` in a checkout fetches Python 3.14 itself and installs `thalamus`. Built for Windows: the instance
folder `%LOCALAPPDATA%\thalamus` (not the roaming `%APPDATA%`, which may lie on a network share, where SQLite's WAL
mode fails), the instance lock with `msvcrt`, live changes by the same time-and-size check, and a PowerShell
command for Claude Code on the page Access: `claude mcp add --transport http … --header`, without the 10-minute
time limit (JSON inside a PowerShell argument may lose its quotes). Every git call gets `-c core.longpaths=true`
(Thalamus ignores git's system config, where Git for Windows sets it), a git call that times out ends with its
helpers through `taskkill /T /F`, and a clone that is replaced goes away despite git's read-only object files.
