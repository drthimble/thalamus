# Experimental: System One proxy

A prototype; it may change or be removed ([README.md](README.md)).

Hindsight can hand small yes/no decisions (for example "is this memory a repeat of that one?" when it removes
duplicates from a recall) to a decision model over the System One API: `POST <base_url>/v1/systemone` with
`{"model", "state", "questions": {name: question}}`. Its requests are shaped for its own decision model, and another
model behind an OpenAI-style gateway may not cope with them:

- **Object instructions.** Some questions carry `instructions` as an object (`task`, `memory_a`, `memory_b`, ...).
  A model that was not trained on that shape can answer it close to inverted: two different facts judged a repeat,
  a real repeat judged different. Writing the task first as a plain statement was not enough either. What was
  measured to work: the fields first, the task last as a question, "Is this statement true: ...?".
- **Question count.** Hindsight splits its requests by tokens only. A gateway or model may also limit the number of
  questions per request (seen: 128 and 64), and a single recall can send more.

The proxy sits between Hindsight and the decision model and fixes both, without touching either.

## What it does

`POST /experimental/v1/systemone`:

1. **Checks the client's token** against the hashes in `clients`; anything else gets 401. The client's token is
   never forwarded.
2. **Flattens** every question whose `instructions` is an object into text: every field except `task` as a labelled
   line in the order received (`memory_a` → `Memory A: …`; values that are no strings as JSON), then the task as
   `Is this statement true: <task without its final period>?`. A task that already ends in `?` stays as it is;
   `instructions` that are already text stay untouched. Example:

   ```text
   {"task": "Memory B is a repeat of Memory A.", "memory_a": "A", "memory_b": "B"}
   →
   Memory A: A
   Memory B: B
   Is this statement true: Memory B is a repeat of Memory A?
   ```

3. **Splits** a request with more than `max_questions` questions into chunks of at most that many, in order. Each
   chunk carries the whole `state`. The chunks go upstream at once, at most `max_parallel` at a time, and their
   answers are merged: `answers` united, `usage.input_tokens` summed, every other field from the first chunk.
4. **Forwards** to `<upstream_url>/v1/systemone` with the upstream token, `model` replaced by `upstream_model`.
5. **Passes upstream answers through unchanged**, status and body: Hindsight reads 422 as "context too long" and
   falls back on other errors. If one chunk fails, the first failing chunk's answer is returned, never a partial
   result. The proxy's own errors: 400 (no System One body), 401 (bad token), 502 (upstream unreachable, or a split
   answer that cannot be merged), 504 (upstream timeout).

One log line per request: client, questions, how many were flattened, chunks, status and duration. Never the
`state` nor a question: they hold memories.

## Configure Thalamus

Create a token for Hindsight; the hash goes into the section, the token to Hindsight:

```bash
thalamus token new hindsight
```

```toml
unlock = ["experimental"]   # at the top of the file

[experimental.systemone_proxy]
upstream_url = "https://llm.example.com"               # the base; the proxy posts to <upstream_url>/v1/systemone
upstream_token_file = "/run/secrets/systemone_token"   # or upstream_token_env; sent as Bearer upstream only
upstream_model = "decision-model"                      # the gateway's name of the decision model
max_questions = 60                                     # per upstream request; keep it at or below every limit
max_parallel = 4                                       # upstream requests at once for one split request
timeout = "60s"                                        # per upstream request
clients = { hindsight = "<the hash from thalamus token new>" }
```

The route runs in both modes, `thalamus serve` and `thalamus app`, on the port of `/mcp`. It is reachable from other
computers and containers exactly as `/mcp` is: with `[server] host = "0.0.0.0"`. Under `thalamus app` the guard of
the pages lets it through like `/mcp` (no Host check, no cookie, no Origin): it checks its own token instead. On
macOS, an upstream at a local address needs the Local Network permission of Thalamus's Python; the log says so when
the connection fails for that reason.

## Configure Hindsight

```bash
HINDSIGHT_API_DECISION_MODEL_BASE_URL=http://<thalamus host>:<port>/experimental
HINDSIGHT_API_DECISION_MODEL_API_KEY=<the token from thalamus token new hindsight>
```

Hindsight appends `/v1/systemone` itself. With the proxy splitting by count, Hindsight needs no lower limit on its
reranker candidates to stay under the gateway's question limit.

## Limits

- The section is read at start only; a change needs a restart.
- The flattening is fitted to Hindsight's current question shape and was measured on one model. Another model may
  want another wording.
- A split request sends the whole `state` with every chunk.
