"""kp: serve | smoke | token new | upstream diff/accept | validate."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import threading
from collections.abc import Mapping
from pathlib import Path

from knowledge_proxy.core.access import TomlClients, new_token
from knowledge_proxy.core.config import NAME_RULE, AppConfig, ConfigError, load_config, valid_name
from knowledge_proxy.core.drift import HasContract, compare, diff_markdown, load_lock, pin, write_lock
from knowledge_proxy.core.observability import CallLog
from knowledge_proxy.core.registry import SourceBuilder, build_source
from knowledge_proxy.core.resolve import read_includes, resolve
from knowledge_proxy.core.source import SmokeResult, Source, describe
from knowledge_proxy.core.stand import Live

log = logging.getLogger(__name__)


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
        if args.cmd == "serve":
            return cmd_serve(config.path)
        sources = build_sources(config)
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
    print("  read = []")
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


def build_sources(config: AppConfig) -> list[Source]:
    """The sources of `config` and its included files, built but not started (smoke, upstream). As in `kp serve`, an
    own source that cannot be built is an error and a derived one a warning. The warnings of the resolution go to
    stderr before any result."""
    included, warnings = read_includes(config, {})
    resolved = resolve(config, included)
    warnings += resolved.warnings
    sources = []
    for spec in resolved.specs:
        try:
            sources.append(build_source(spec, config))
        except ConfigError as exc:
            if spec.origin is None:
                raise
            warnings.append(f"{spec.origin}: {exc}; the source is skipped")
        except Exception as exc:  # its message may hold a value: name only the type
            if spec.origin is None:
                raise
            warnings.append(f"{spec.origin}: source {spec.name!r} skipped: {type(exc).__name__}")
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return sources


async def serve(
    path: Path,
    *,
    env: Mapping[str, str] | None = None,
    builders: Mapping[str, SourceBuilder] | None = None,
    host: str | None = None,
    port: int | None = None,
    interval: float = 2.0,
) -> None:
    """Run the MCP server on the live state of `path` in this event loop until cancelled or shut down. A change of the
    own or an included file takes effect without a restart; `[server]` only at the next start. `host` and `port`
    override `[server]`. ConfigError: the own file is in error at start, or the call log has no place."""
    from knowledge_proxy.interfaces.mcp.server import build_server

    live = await Live.start(
        path, access=lambda stand: TomlClients(stand.config.clients), env=env, builders=builders, interval=interval
    )
    watch = asyncio.create_task(live.watch())
    try:
        config = live.current.config
        if not config.clients:
            log.warning("no clients configured: every request will be rejected")
        log_path = config.data_dir / "logs" / "calls.jsonl"
        try:
            call_log = CallLog(log_path)
        except OSError as exc:
            raise ConfigError(f"cannot create the call log directory {log_path.parent}: {exc.strerror}") from None
        mcp = build_server(live, lambda: live.access, call_log, server=config.server)
        await mcp.run_http_async(
            transport="http",
            host=config.server.host if host is None else host,
            port=config.server.port if port is None else port,
            path="/mcp",
            show_banner=False,
        )
    finally:  # the server has closed its jobs in its lifespan; now the sources
        watch.cancel()
        try:
            await asyncio.wait({watch})  # never raises the watch's own CancelledError
        finally:
            await live.close()


def cmd_serve(path: Path) -> int:
    # uvicorn re-raises SIGTERM after its graceful shutdown; as KeyboardInterrupt it unwinds through serve(), so the
    # server's lifespan and live.close() run. Signal handlers can only be set in the main thread.
    main_thread = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler) if main_thread else None
    try:
        asyncio.run(serve(path))
    except KeyboardInterrupt:
        pass
    finally:
        if main_thread:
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
