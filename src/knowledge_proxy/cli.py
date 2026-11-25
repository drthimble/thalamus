"""kp: serve | smoke | token new | upstream diff/accept | validate."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

from knowledge_proxy.core.auth import ClientRegistry, new_token
from knowledge_proxy.core.config import NAME_RULE, AppConfig, ConfigError, load_config, valid_name
from knowledge_proxy.core.drift import HasContract, compare, diff_markdown, load_lock, pin, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import offered_scopes
from knowledge_proxy.core.search_all import SCOPE, build_search_all
from knowledge_proxy.core.source import SmokeResult, Source, describe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kp", description="knowledge-proxy: one MCP endpoint for memory")
    parser.add_argument(
        "--config",
        help="path to the TOML config (default: $KP_CONFIG, else ./knowledge-proxy.toml); put it before the command",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the MCP server")
    sub.add_parser("smoke", help="send one test query per source")
    token = sub.add_parser("token", help="client tokens").add_subparsers(dest="token_cmd", required=True)
    token.add_parser("new", help="create a client token").add_argument("client")
    upstream = sub.add_parser("upstream", help="upstream contract").add_subparsers(dest="up_cmd", required=True)
    upstream.add_parser("diff", help="show drift against the lock").add_argument("source")
    upstream.add_parser("accept", help="write the current contract as lock").add_argument("source")
    validate = sub.add_parser("validate", help="check a wiki clone against its wiki-schema.toml")
    validate.add_argument("repo", help="path to the wiki clone")
    validate.add_argument(
        "--changed-since", metavar="SHA", help="only pages changed since SHA and pages linking to them"
    )
    validate.add_argument("--format", choices=["md", "json"], default="md", help="report format (default: md)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "mcp.client.streamable_http"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        if args.cmd == "token":
            return cmd_token_new(args.client)
        if args.cmd == "validate":
            return cmd_validate(Path(args.repo), args.changed_since, args.format)
        config = load_config(args.config)
        # The V1 builder is gone (plan 15, Task 5); Task 9 rebuilds this on resolve + build_source. Imported here,
        # not at the top, so the module still imports (token, validate, cmd_upstream, cmd_smoke keep working).
        from knowledge_proxy.core.registry import build_sources  # type: ignore[attr-defined]

        sources = build_sources(config)
        if args.cmd == "serve":
            return cmd_serve(config, sources)
        if args.cmd == "smoke":
            return asyncio.run(cmd_smoke(sources))
        return asyncio.run(cmd_upstream(args.up_cmd, args.source, sources))
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def cmd_token_new(client: str) -> int:
    if not valid_name(client):
        print(f"invalid client name {client!r}: {NAME_RULE}", file=sys.stderr)
        return 1
    token, digest = new_token()
    print(f"token for {client} (shown once, hand it to the client):")
    print(f"  {token}")
    print()
    print("add to the config:")
    print(f"  [clients.{client}]")
    print(f'  token_sha256 = "{digest}"')
    print("  scopes = []")
    return 0


def cmd_validate(repo: Path, changed_since: str | None, fmt: str) -> int:
    from knowledge_proxy.sources.wiki.schema import ValidateError, format_json, format_markdown, validate_repo

    try:
        issues = validate_repo(repo, changed_since)
    except ValidateError as exc:
        print(f"validate: {exc}", file=sys.stderr)
        return 1
    print(format_json(issues) if fmt == "json" else format_markdown(issues), end="")
    return 1 if any(issue.severity == "error" for issue in issues) else 0


def cmd_serve(config: AppConfig, sources: list[Source]) -> int:
    from knowledge_proxy.interfaces.mcp.server import build_server

    registry = ClientRegistry(config.clients)
    search_all = build_search_all(config, sources, registry.scopes_for)
    registry.check_scopes(offered_scopes(sources) | ({SCOPE} if search_all is not None else set()))
    if not config.clients:
        logging.getLogger(__name__).warning("no clients configured: every request will be rejected")
    log_path = config.data_dir / "logs" / "calls.jsonl"
    try:
        call_log = CallLog(log_path)
    except OSError as exc:
        print(f"cannot create the call log directory {log_path.parent}: {exc.strerror}", file=sys.stderr)
        return 1
    mcp = build_server(sources, registry, call_log, config=config.server, search_all=search_all)
    # uvicorn re-raises SIGTERM after its graceful shutdown; as KeyboardInterrupt it unwinds through
    # FastMCP's lifespan, so every Source.stop() runs.
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        mcp.run(transport="http", host=config.server.host, port=config.server.port, path="/mcp", show_banner=False)
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0


async def cmd_smoke(sources: list[Source]) -> int:
    if not sources:
        print("no sources configured", file=sys.stderr)
        return 1
    failed = warned = False
    for source in sources:
        try:
            result = await source.smoke()
        except Exception as exc:  # smoke() must not raise; report it as a failure anyway
            result = SmokeResult(source.name, False, f"smoke raised {describe(exc)}")
        if not result.ok:
            status, failed = "FAIL", True
        elif result.warnings:
            status, warned = "WARN", True
        else:
            status = "OK"
        print(f"{status:<4} {result.source:<16} {result.latency_ms:>6} ms  {result.detail}")
        for warning in result.warnings:
            print(f"     ! {warning}")
    return 1 if failed else 2 if warned else 0


async def cmd_upstream(action: str, name: str, sources: list[Source]) -> int:
    source = next((s for s in sources if s.name == name), None)
    if source is None or not isinstance(source, HasContract):
        print(f"no upstream contract for source {name!r}", file=sys.stderr)
        return 1
    try:
        current = await source.contract()
    except Exception as exc:
        print(f"cannot read the upstream contract of {name!r}: {describe(exc)}", file=sys.stderr)
        return 1
    if action == "accept":
        try:
            write_lock(source.lock_path, pin(current, set(source.used_by)))
        except OSError as exc:
            print(
                f"cannot write {source.lock_path}: {exc.strerror} (run accept in the repository, not in the image)",
                file=sys.stderr,
            )
            return 1
        print(f"wrote {source.lock_path}")
        return 0
    lock = load_lock(source.lock_path)
    report = compare(lock, current, set(source.used_by))
    print(diff_markdown(name, lock, current, report, source.used_by, adapter_dir=source.lock_path.parent))
    return 2 if report.needs_update or report.no_lock else 0
