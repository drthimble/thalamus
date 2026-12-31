"""thalamus: app | serve | smoke | token new | upstream diff/accept | validate."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import threading
from collections.abc import Mapping
from pathlib import Path

from thalamus.core import privacy
from thalamus.core.access import TomlClients, new_token
from thalamus.core.config import NAME_RULE, AppConfig, ConfigError, load_config, valid_name
from thalamus.core.drift import HasContract, compare, diff_markdown, load_lock, pin, write_lock
from thalamus.core.live import Live
from thalamus.core.observability import CallLog
from thalamus.core.registry import SourceBuilder, build_sources
from thalamus.core.resolve import read_includes, resolve
from thalamus.core.source import SmokeResult, Source, describe, smoke_lines, smoke_status

log = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thal", description="Thalamus: one MCP endpoint for memory")
    parser.add_argument(
        "--config",
        help="path to the TOML config (default: $THALAMUS_CONFIG, else ./thalamus.toml); put it before the command",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    app = sub.add_parser("app", help="run the local app: its pages and /mcp on 127.0.0.1")
    app.add_argument(  # its own dest: a subparser's default would overwrite the global --config
        "--config",
        dest="app_config",
        metavar="PATH",
        help="the thalamus.toml of the instance; its folder is the instance (default: the user's instance folder, "
        "created on the first start; $THALAMUS_CONFIG does not apply)",
    )
    app.add_argument("--include", metavar="PATH", help="add PATH to include of the config file unless it is there")
    exclusive = app.add_mutually_exclusive_group()
    exclusive.add_argument("--no-browser", action="store_true", help="do not open the browser")
    exclusive.add_argument("--quit", action="store_true", help="stop the running app and wait until it has stopped")
    exclusive.add_argument(
        "--url", action="store_true", help="print the start URL of the running app (exit code 1 when none runs)"
    )
    exclusive.add_argument(
        "--backup-list", action="store_true", help="print as JSON what an update must save of the instance"
    )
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

    if args.cmd == "app" and args.backup_list:  # before logging is set up: its output is read by a program
        from thalamus.app import launcher

        return launcher.main(args.app_config or args.config, None, backup_list=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "mcp.client.streamable_http"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if args.cmd == "app":
        from thalamus.app import launcher

        return launcher.main(
            args.app_config or args.config, args.include, browser=not args.no_browser, quit=args.quit, url=args.url
        )
    if args.cmd != "serve":  # diagnostics: they send only fixed probe texts, nothing of a user, so foreign texts show
        privacy.set_log_queries(True)
    try:
        if args.cmd == "token":
            return cmd_token_new(args.client)
        if args.cmd == "validate":
            return cmd_validate(Path(args.repo), args.changed_since, args.format)
        config = load_config(args.config)
        if args.cmd == "serve":
            return cmd_serve(config.path)
        sources = sources_of(config)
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
    from thalamus.sources.wiki.schema import ValidateError, format_json, format_markdown, validate_repo

    try:
        issues = validate_repo(repo, changed_since)
    except ValidateError as exc:
        print(f"validate: {exc}", file=sys.stderr)
        return 1
    print(format_json(issues) if fmt == "json" else format_markdown(issues), end="")
    return 1 if any(issue.severity == "error" for issue in issues) else 0


def sources_of(config: AppConfig) -> list[Source]:
    """The sources `thal serve` would serve for `config` and its included files, built but not started (smoke,
    upstream). The warnings about the others go to stderr before any result."""
    included, warnings = read_includes(config, {})
    resolved = resolve(config, included)
    sources, skipped = build_sources(resolved.specs, config)
    for warning in [*warnings, *resolved.warnings, *skipped]:
        print(f"warning: {warning}", file=sys.stderr)
    return list(sources.values())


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
    own or an included file, or of a token file, takes effect without a restart; `[server]` only at the next start.
    `host` and `port` override `[server]`. ConfigError: the own file is in error at start, or the call log has no
    place."""
    from thalamus.interfaces.mcp.server import build_server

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
            uvicorn_config={"access_log": False},  # a request line names the client's address and the path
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
        status = smoke_status(result)
        failed, warned = failed or status == "FAIL", warned or status == "WARN"
        print("\n".join(smoke_lines(result)))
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
