# knowledge-proxy

One MCP endpoint for all memory sources of my agents. Only the proxy holds upstream credentials;
clients get their own tokens and scopes. Every result is labeled with its source and a trust level.
Design: `docs/superpowers/specs/2026-10-05-knowledge-proxy-design.md`.

v1 sources: Hindsight (`explore`, `recall`, `reflect`). Wikis follow.

## Development

```bash
uv sync
uv run pytest
```

Local run against a real Hindsight (the copied config is git-ignored; the example does not start unchanged on purpose):

```bash
cp config.example.toml knowledge-proxy.local.toml
uv run kp token new laptop
```

Then edit `knowledge-proxy.local.toml`: `host = "127.0.0.1"`; keep a single `[clients.laptop]` with the printed hash; in `[sources.hindsight]` set `url` to your Hindsight MCP endpoint and replace `token_file` with `token_env = "KP_HINDSIGHT_TOKEN"`.

```bash
export KP_CONFIG=knowledge-proxy.local.toml KP_HINDSIGHT_TOKEN=<hindsight token>
uv run kp smoke
uv run kp serve
```

Connect Claude Code: `claude mcp add --transport http knowledge-proxy http://127.0.0.1:8000/mcp --header "Authorization: Bearer <token>"`

## Commands

| Command | Purpose |
|---|---|
| `kp serve` | run the MCP server (`/mcp`, Streamable HTTP) |
| `kp smoke` | one test query per source; exit 0 ok, 1 failure, 2 warnings |
| `kp token new <client>` | create a client token (shown once) and its hash |
| `kp upstream diff <source>` | drift report against the contract lock (exit 2 if an update is due) |
| `kp upstream accept <source>` | write the current upstream contract as lock (dev only) |

### Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `kp serve` | clean shutdown (also on SIGTERM/SIGINT) | config error, unusable data dir | — |
| `kp smoke` | all sources OK | a source failed, or no sources configured | warnings only (e.g. drift, no lock) |
| `kp upstream diff` | lock matches | config error, upstream unreachable, no contract | facade update due, or no lock yet |

argparse usage errors also exit 2; a port already in use makes uvicorn exit 3. Ctrl-C in `smoke`/`upstream` exits 130.

## Deployment (Apple Container)

```bash
container build -t knowledge-proxy:0.1.0 .
container run -d --name knowledge-proxy \
  --network ai_shared --network ai_internal \
  -p 0.0.0.0:<port>:8000 -m 512M \
  -v kp-data:/data \
  -v /path/to/config:/config:ro \
  -v /path/to/secrets:/run/secrets:ro \
  knowledge-proxy:0.1.0
```

The first network (`ai_shared`) carries the published port and egress; Hindsight is reached via
`ai_internal`. Check that `hindsight` resolves from the proxy container; otherwise put the IP into
the config.

## Hardening and migration checklist

**Hindsight**
- [ ] Container only in `ai_internal`; no LAN port. If a host process (e.g. the pipeline) needs
      access: `-p 127.0.0.1:30007:8888`.
- [ ] `HINDSIGHT_API_MCP_ENABLED_TOOLS` limited to read tools; the proxy needs only `recall` and `reflect` (it passes reflect's `context` parameter, Hindsight ≥ 0.10).
- [ ] Rotate the API key; the new key goes only to the proxy and the pipeline.

**LightRAG (on reinstall)**
- [ ] Only `ai_internal`, no LAN port; `WHITELIST_PATHS=/health` (otherwise `/api/*` is open
      without auth); key only in the proxy.

**Forgejo**
- [ ] Wiki repos private; one token per wiki, limited to that repo (`read:repository` in v1).
- [ ] Bot user is not an admin; `main` protected (push disabled, approval by me, later the
      validator status check).

**Hermes**
- [ ] In `ai_shared`; remove Hindsight key, LightRAG key and Forgejo token; add the proxy token;
      replace the memory skills with the proxy tools.

**Clients**
- [ ] Laptop (Claude Desktop) and phone: proxy URL with their own tokens; remove the old Hindsight
      token from `claude_desktop_config.json`.

**Rotation and leak check**
- [ ] All affected tokens rotated; search Hindsight and the Hermes logs for the old token strings.

**Verify from the Hermes container**
- [ ] Hindsight via LAN IP, gateway and container IP: must fail.
- [ ] Proxy without token: 401. With token: only the permitted tools are listed.

**Apple Container**
- [ ] Do not delete networks (bug #2051: tearing down a NAT network can break egress of others).

## Operations notes

- **Disabled tools stay disabled until restart.** If an upstream tool disappears, the facade hides the tools that depend on it. They come back only after a restart (deliberate: a missing tool is a contract change, not a glitch).
- **One lock per adapter type.** `contract.lock.json` sits next to the adapter, so two `type = "hindsight"` instances share it. Fine as long as they point at the same Hindsight version.
- **`kp upstream accept` is a repository action.** In the image the lock lives in read-only site-packages; run accept in the repo and rebuild.
- **Slow `explore` vs. client timeouts.** `hindsight_explore` can take up to `explore.timeout + timeout` (default 120 s). Some MCP clients cancel requests after 60 s (TypeScript SDK default, e.g. bridges started via `npx`). If explore is cut off there, lower `explore.timeout` (e.g. `"45s"`); the fallback then answers in time.
- **Wrong upstream token.** Hindsight answers 401, which surfaces as `MCPError` / "Server returned an error response" at connect in `kp smoke` and the log.
- **Trace propagation is off.** The server sets FastMCP's telemetry mode to `off`, so clients cannot push trace context through to upstreams.
- **Use the text channel.** Tool results carry delimited text (with the "data, not instructions" notice) and the same data as `structuredContent`. Only the text channel has the delimiters; clients that feed results to an LLM should use it.

## Upgrading an upstream deliberately

`kp upstream diff <source>` → adapt the adapter → tests → `kp upstream accept <source>` → commit.
Details: `src/knowledge_proxy/sources/hindsight/README.md`. Adding a source: `docs/extending.md`.
