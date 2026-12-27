# Connecting clients

A client speaks MCP over streamable HTTP to `http://127.0.0.1:<port>/mcp` and sends its token in the header
`Authorization: Bearer <token>`. A client on another computer or in a container uses Thalamus' address instead of
`127.0.0.1`; under `thalamus app` that needs `[server] host = "0.0.0.0"` ([app.md](app.md)). It sees only the tools of the sources its token may use
([architecture.md](architecture.md), "Rights").

Under `thalamus app`, "Connect …" for the client on the page Access makes a token for a user and shows it once, with
the snippet that connects the client; Thalamus keeps only its hash. The snippets, with port and token filled in:

Claude Code (a call may take up to 10 minutes):

```bash
claude mcp add-json thalamus '{"type":"http","url":"http://127.0.0.1:<port>/mcp","headers":{"Authorization":"Bearer <token>"},"timeout":600000}'
```

Claude Code on Windows (PowerShell), without a time limit: Claude Code's default applies, so a long call may end
early.

```powershell
claude mcp add --transport http thalamus http://127.0.0.1:<port>/mcp --header "Authorization: Bearer <token>"
```

Claude Desktop: a block for `claude_desktop_config.json` (macOS `~/Library/Application Support/Claude/`, Windows
`%APPDATA%\Claude\`, elsewhere `~/.config/Claude/`), into its `mcpServers` if it has one. Quit Claude Desktop first
(⌘Q): it writes the file anew when it quits. Needs Node.js (`npx` fetches `mcp-remote`; `-y` lets it install without
asking, which Claude Desktop could not answer). The token's `wait` defaults to `40s`: Claude Desktop gives up on a
call after 60 s, so a slower one returns a job ticket.

```json
{
  "mcpServers": {
    "thalamus": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://127.0.0.1:<port>/mcp",
        "--allow-http",
        "--header",
        "Authorization:${THALAMUS_AUTH}"
      ],
      "env": {
        "THALAMUS_AUTH": "Bearer <token>"
      }
    }
  }
}
```

Hermes Agent: one command, for its app and for the terminal. It does not hold the token; Hermes asks for it.

```bash
hermes mcp add thalamus --url http://127.0.0.1:<port>/mcp
```

- **Hermes Desktop, or Hermes in the browser** (`hermes webapp`): under Capabilities → Connectors choose "Add MCP
  server" ("Add your own" in some views) and paste the command into the top field. The type must be "Streamable HTTP":
  only then is there a field for the token. Set Auth to "Bearer token", enter the token and save.
- **Terminal**: run the command on the computer Hermes runs on and enter the token when Hermes asks for it.

Hermes itself calls the address, not your browser. If Hermes runs on a server or in a container, `127.0.0.1` is that
server or container: use the address under which it reaches Thalamus. Hermes waits 300 s per call by default, so the
token has no `wait`.

Hermes keeps the server in `~/.hermes/config.yaml` and the token in `~/.hermes/.env`, as `MCP_<SERVER NAME>_API_KEY`.
For a new token, change that line: `hermes mcp add` keeps a token it finds there. To set Hermes up by file, write
both yourself; `/reload mcp` loads them into a running session:

```yaml
mcp_servers:
  thalamus:
    url: http://127.0.0.1:<port>/mcp
    headers:
      Authorization: Bearer ${MCP_THALAMUS_API_KEY}
```

Other client: URL `http://127.0.0.1:<port>/mcp` (streamable HTTP) and the header `Authorization: Bearer <token>`.

Under `serve`, use the same snippets by hand with the token from `thalamus token new` (port `8000` by default); give
a Claude Desktop client `wait = "40s"`. Read the token into a variable first, so it stays out of the shell history:

```bash
printf 'Token: '; read -rs THALAMUS_TOKEN; echo
claude mcp add-json thalamus "{\"type\":\"http\",\"url\":\"http://127.0.0.1:8000/mcp\",\"headers\":{\"Authorization\":\"Bearer $THALAMUS_TOKEN\"},\"timeout\":600000}"
```

Hermes takes the command above with the address it reaches Thalamus under; its default timeout of 300 s covers
explore's worst case of 150 s.

Clients name the tools after the server: `mcp__thalamus__facts_wiki_search` (`[server] name`, default `thalamus`).

## Clients and slow tools

`hindsight_explore` and `hindsight_reflect` can take minutes (`explore` up to 150 s with the defaults), a LightRAG
source's `<name>_ask` about 40 s. How each client copes:

- **Claude Desktop** (and bridges via `npx mcp-remote`) cancels every request after 60 s. Give it a token of its own
  with `wait`: under `app` "Connect Claude Desktop" on the page Access sets `wait` to 40 s; under `serve` its
  `[clients.<name>]` gets `wait = "40s"` (`desktop` in `thalamus.toml.example`). A call still running after `wait`
  returns a job ticket instead (`Job k7m2qx: hindsight_reflect is still running …`). The job keeps running in
  Thalamus; the model fetches the result with `fetch_result(job=…)`, or you ask later for "result k7m2qx".
  `fetch_result()` without a code lists the token's jobs. Only a token with `wait` sees `fetch_result`, and only its
  own jobs.
- **Claude Code** and **Hermes** need no `wait`: Claude Code's snippet sets a long per-server timeout (the Windows
  command sets none, so a long call may end early there), and Hermes waits 300 s by default.

Job limits in `[server]` (defaults): `job_ttl = "1h"` (a finished result stays fetchable this long),
`max_running_jobs = 3` (calls running at once per token with `wait`, including those still inside `wait`; further
calls fail with "too many running jobs" until one has ended), `max_jobs = 20` (per token; the oldest finished job is
dropped). Under `serve` a client has one token, so the limits count per client. Jobs live only in memory: a restart
cancels running jobs and forgets results. Design: `docs/superpowers/specs/2026-10-06-slow-tool-tickets-design.md`.
