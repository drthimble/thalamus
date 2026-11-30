"""Measure what the suggested source order costs and finds: for fixed questions, the size and time of each overview
tool on a running Thalamus. Not part of the package; run it before and after a change to compare.

    THALAMUS_TOKEN=... uv run python scripts/probe_routing.py --url http://127.0.0.1:20010/mcp questions.txt

`questions.txt`: one question per line (empty lines and lines starting with # are skipped). Prints the instructions
the token gets, then one tab-separated line per call: question number, tool, bytes, seconds, error. Each wiki's
`<wiki>_list` runs once; per question every `<wiki>_search` and every `<bank>_explore` runs. The token comes only
from the environment variable named by --token-env. Use a token without `wait`: with one, a slow call returns a job
ticket, and the probe would measure the ticket instead of the answer. Whether the right page was found is for a person
to judge from the answers; the probe only measures cost.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from fastmcp import Client

PER_QUESTION = ("_search", "_explore")  # tool suffixes called with each question
ONCE = ("_list",)  # tool suffixes called once, without arguments


def questions(path: Path) -> list[str]:
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def first_required(tool) -> str | None:
    """The first required argument of a tool (the question or query), None without one."""
    required = (tool.inputSchema or {}).get("required") or []
    return required[0] if required else None


async def timed(client: Client, name: str, args: dict) -> tuple[int, float, str]:
    start = time.monotonic()
    try:
        result = await client.call_tool(name, args, raise_on_error=False)
    except Exception as exc:  # a probe reports every failure and goes on
        return 0, time.monotonic() - start, type(exc).__name__
    data = result.structured_content
    if data is not None:
        body = json.dumps(data, ensure_ascii=False)
    else:
        body = "".join(getattr(part, "text", "") for part in result.content)
    error = "error" if result.is_error else ""
    return len(body.encode("utf-8")), time.monotonic() - start, error


async def probe(url: str, token: str, asked: list[str]) -> None:
    async with Client(url, auth=token, timeout=300) as client:
        print("# instructions")
        print(client.instructions or "(none)")
        print("\n# calls\nq\ttool\tbytes\tseconds\terror")
        tools = await client.list_tools()
        for tool in tools:
            if tool.name.endswith(ONCE):
                size, seconds, error = await timed(client, tool.name, {})
                print(f"-\t{tool.name}\t{size}\t{seconds:.1f}\t{error}")
        for number, question in enumerate(asked, 1):
            for tool in tools:
                if not tool.name.endswith(PER_QUESTION) or tool.name.endswith("_pages_search"):
                    continue
                if (arg := first_required(tool)) is None:
                    continue
                size, seconds, error = await timed(client, tool.name, {arg: question})
                print(f"{number}\t{tool.name}\t{size}\t{seconds:.1f}\t{error}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", required=True, help="the MCP endpoint, e.g. http://127.0.0.1:20010/mcp")
    parser.add_argument("--token-env", default="THALAMUS_TOKEN", help="environment variable holding the token")
    parser.add_argument("questions", type=Path)
    args = parser.parse_args()
    token = os.environ.get(args.token_env)
    if not token:
        print(f"set {args.token_env} to a client token", file=sys.stderr)
        return 2
    asyncio.run(probe(args.url, token, questions(args.questions)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
