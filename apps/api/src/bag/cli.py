import argparse
import getpass
import imaplib
import json
import secrets
import sys
import threading
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import psycopg
import uvicorn
from alembic import command
from alembic.config import Config

from bag.api import create_app
from bag.auth import token_hash
from bag.config import Settings
from bag.db import connection
from bag.export import ExportError, export_bag
from bag.fsck import FsckReport
from bag.fsck import check as fsck_check
from bag.ids import uuid7
from bag.importer import import_bag
from bag.jobs import Scope, reprocess
from bag.legacy import FORMATS as LEGACY_FORMATS
from bag.legacy import LegacyImportError, import_legacy
from bag.linkcheck import check_links
from bag.mail import MailLoop, fetch_mail
from bag.mail import enabled as mail_enabled
from bag.maintenance import MaintenanceLoop, collect_garbage, purge_items
from bag.sessions import set_password
from bag.storage import FileSystemStorage, StorageError
from bag.tokens import TokenAdminError, create_token, list_tokens, resolve_owner, revoke_token
from bag.worker import Worker

SHUTDOWN_GRACE_SECONDS = 30


def migration_config() -> Config:
    return Config(str(Path(__file__).parent / "migrations" / "alembic.ini"))


def initialize(settings: Settings) -> str | None:
    token = secrets.token_urlsafe(32)
    with connection(settings) as conn:
        # Bootstrap is global administration; serialize first-user creation across processes.
        conn.execute("SELECT pg_advisory_xact_lock(86753109)")
        if conn.execute('SELECT id FROM "user" LIMIT 1').fetchone() is not None:
            return None
        owner_id = uuid7()
        conn.execute(
            'INSERT INTO "user" (id, display_name) VALUES (%s, %s)',
            (owner_id, settings.user_name),
        )
        conn.execute(
            "INSERT INTO api_token (id, owner_id, name, token_hash) VALUES (%s, %s, %s, %s)",
            (uuid7(), owner_id, "initial", token_hash(token)),
        )
    return token


def reprocess_items(
    settings: Settings, scope: Scope, owner_id: UUID | None, kind: str | None = None
) -> dict[str, int]:
    """Schedule processing per live item (optionally of one kind) in short transactions."""
    with connection(settings) as conn:
        owner_id = resolve_owner(conn, owner_id)
        ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM item WHERE owner_id = %s AND deleted_at IS NULL "
                "AND (%s::text IS NULL OR kind = %s) ORDER BY id",
                (owner_id, kind, kind),
            ).fetchall()
        ]
    items = jobs = 0
    for item_id in ids:
        with connection(settings) as conn:
            scheduled = reprocess(conn, settings, owner_id, item_id, scope) or []
        if scheduled:
            items += 1
            jobs += len(scheduled)
    return {"items": items, "jobs": jobs}


def main() -> None:
    parser = argparse.ArgumentParser(prog="bag")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("migrate", "init", "worker"):
        commands.add_parser(name)
    token_parser = commands.add_parser("token", help="Server-side token administration")
    actions = token_parser.add_subparsers(dest="action", required=True)
    for action in ("list", "create", "recover", "revoke"):
        action_parser = actions.add_parser(action)
        action_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
        if action == "create":
            action_parser.add_argument("--name", required=True)
            action_parser.add_argument(
                "--scope",
                action="append",
                choices=("capture", "read", "write"),
                help="Repeat for several; default all. capture alone suits shortcuts and scripts",
            )
            action_parser.add_argument(
                "--expires-days", type=int, help="Token stops working after this many days"
            )
        elif action == "recover":
            action_parser.add_argument("--name", default="recovery")
        elif action == "revoke":
            action_parser.add_argument("token_id", type=UUID, help="Token ID from bag token list")
    reprocess_parser = commands.add_parser("reprocess", help="Schedule processing again")
    reprocess_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
    reprocess_parser.add_argument(
        "--scope",
        choices=("missing", "failed", "all"),
        default="missing",
        help="Processors without a run (default), failed runs, or every processor",
    )
    reprocess_parser.add_argument(
        "--kind",
        choices=("text", "url", "file"),
        help="Only items of this kind, e.g. url to refresh link cards with --scope all",
    )
    purge_parser = commands.add_parser("purge", help="Hard-delete expired trashed items")
    purge_parser.add_argument("--owner", type=UUID, help="Limit to one owner")
    purge_parser.add_argument(
        "--retention-days", type=int, help="Override BAG_TRASH_RETENTION_DAYS"
    )
    purge_parser.add_argument("--dry-run", action="store_true")
    gc_parser = commands.add_parser("gc", help="Remove unreferenced storage objects")
    gc_parser.add_argument("--min-age-hours", type=float, default=1.0)
    gc_parser.add_argument("--dry-run", action="store_true")
    fsck_parser = commands.add_parser(
        "fsck",
        help="Check stored objects, queue and search index; exit 0 ok, 1 warning, 2 critical",
    )
    fsck_parser.add_argument(
        "--sample",
        type=float,
        default=1.0,
        help="Share of objects to re-hash, e.g. 0.1; other checks always cover everything",
    )
    fsck_parser.add_argument(
        "--sample-offset",
        type=float,
        help="Start of the sample window in [0, 1); default moves with the date",
    )
    fsck_parser.add_argument("--owner", type=UUID, help="Limit to one owner (skips orphans)")
    fsck_parser.add_argument("--min-age-hours", type=float, default=1.0)
    fsck_parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    mail_parser = commands.add_parser(
        "mail-fetch", help="Read the mail folder now (also runs in the worker)"
    )
    mail_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
    links_parser = commands.add_parser(
        "check-links", help="Check due saved links now (link watcher; also runs in maintenance)"
    )
    links_parser.add_argument("--limit", type=int, help="At most this many links this run")
    password_parser = commands.add_parser("password", help="Web login administration")
    password_actions = password_parser.add_subparsers(dest="action", required=True)
    set_parser = password_actions.add_parser("set", help="Set username and password")
    set_parser.add_argument("--username", required=True)
    set_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
    set_parser.add_argument(
        "--stdin", action="store_true", help="Read the password from standard input"
    )
    export_parser = commands.add_parser("export", help="Write originals and JSONL metadata")
    export_parser.add_argument("directory", type=Path, help="Empty or missing target directory")
    export_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
    import_parser = commands.add_parser(
        "import", help="Read a Bag export back in, or an old export with --from FORMAT"
    )
    import_parser.add_argument(
        "directory", type=Path, help="Directory written by bag export, or the old export"
    )
    import_parser.add_argument("--owner", type=UUID, help="Required if multiple owners exist")
    import_parser.add_argument(
        "--from",
        dest="source_format",
        choices=sorted(LEGACY_FORMATS),
        help="Import an export of another app (ADR-0042) instead of a Bag export",
    )
    import_parser.add_argument(
        "--dry-run", action="store_true", help="With --from: only count what would be imported"
    )
    args = parser.parse_args()
    if args.command == "password":
        try:
            if args.stdin:
                password = sys.stdin.readline().rstrip("\r\n")
            elif not sys.stdin.isatty():
                parser.exit(
                    1,
                    "No terminal to hide the password; run this in an interactive terminal "
                    "or pipe one line into `bag password set --stdin`.\n",
                )
            else:
                password = getpass.getpass("New password: ")
                if password != getpass.getpass("Repeat password: "):
                    parser.exit(1, "Passwords do not match.\n")
            set_password(Settings(), args.username, password, args.owner)
            print("Password set; existing web sessions were signed out.")
        except TokenAdminError as exc:
            parser.exit(1, f"{exc}\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; the password was not changed.\n")
    elif args.command == "import" and args.source_format:
        try:
            settings = Settings()
            print(
                json.dumps(
                    import_legacy(
                        settings,
                        FileSystemStorage(settings.storage_path),
                        args.source_format,
                        args.directory,
                        args.owner,
                        dry_run=args.dry_run,
                    )
                )
            )
        except (LegacyImportError, TokenAdminError) as exc:
            parser.exit(1, f"{exc}\n")
        except OSError:
            parser.exit(1, "The export could not be read.\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; the import stopped (rerun to continue).\n")
    elif args.command == "import" and args.dry_run:
        parser.exit(1, "--dry-run needs --from.\n")
    elif args.command in ("export", "import"):
        try:
            settings = Settings()
            transfer = export_bag if args.command == "export" else import_bag
            result = transfer(
                settings, FileSystemStorage(settings.storage_path), args.directory, args.owner
            )
            print(json.dumps(result))
        except (ExportError, TokenAdminError) as exc:
            parser.exit(1, f"{exc}\n")
        except StorageError:
            parser.exit(1, f"An object failed verification; {args.command} aborted.\n")
        except psycopg.Error:
            parser.exit(1, f"Database operation failed; {args.command} aborted.\n")
    elif args.command in ("purge", "gc"):
        try:
            settings = Settings()
            if args.command == "purge":
                if args.retention_days is not None and args.retention_days < 0:
                    parser.exit(1, "Retention must not be negative.\n")
                retention = (
                    None if args.retention_days is None else timedelta(days=args.retention_days)
                )
                result = purge_items(
                    settings, retention=retention, owner_id=args.owner, dry_run=args.dry_run
                )
            else:
                if args.min_age_hours < 0:
                    parser.exit(1, "Minimum age must not be negative.\n")
                result = collect_garbage(
                    settings,
                    FileSystemStorage(settings.storage_path),
                    min_age=timedelta(hours=args.min_age_hours),
                    dry_run=args.dry_run,
                )
            print(json.dumps(result))
        except StorageError:
            parser.exit(1, "Storage operation failed; rerun after checking the volume.\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; maintenance stopped.\n")
    elif args.command == "fsck":
        if not 0 < args.sample <= 1:
            parser.exit(3, "Sample must be greater than 0 and at most 1.\n")
        if args.min_age_hours < 0:
            parser.exit(3, "Minimum age must not be negative.\n")
        try:
            settings = Settings()
            report = fsck_check(
                settings,
                FileSystemStorage(settings.storage_path),
                sample=args.sample,
                sample_offset=args.sample_offset,
                owner_id=args.owner,
                min_age=timedelta(hours=args.min_age_hours),
            )
        except (OSError, StorageError):
            parser.exit(3, "Storage could not be read; the check did not complete.\n")
        except psycopg.Error:
            parser.exit(3, "Database operation failed; the check did not complete.\n")
        print(json.dumps(report.as_dict(), indent=2) if args.json else describe(report))
        sys.exit(report.exit_code)
    elif args.command == "mail-fetch":
        settings = Settings()
        if not mail_enabled(settings):
            parser.exit(
                1,
                "Mail is not configured: set BAG_MAIL_IMAP_HOST, BAG_MAIL_IMAP_USER, "
                "BAG_MAIL_IMAP_PASSWORD and BAG_MAIL_ALLOWED_SENDERS.\n",
            )
        try:
            print(
                json.dumps(
                    fetch_mail(settings, FileSystemStorage(settings.storage_path), args.owner)
                )
            )
        except TokenAdminError as exc:
            parser.exit(1, f"{exc}\n")
        except (imaplib.IMAP4.error, OSError):
            parser.exit(1, "The mail server could not be reached or refused the login.\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; the mail run stopped.\n")
    elif args.command == "check-links":
        if args.limit is not None and not 1 <= args.limit <= 1000:
            parser.exit(1, "Limit must be between 1 and 1000.\n")
        try:
            print(json.dumps(check_links(Settings(), limit=args.limit)))
        except psycopg.Error:
            parser.exit(1, "Database operation failed; the check stopped.\n")
    elif args.command == "reprocess":
        try:
            print(json.dumps(reprocess_items(Settings(), args.scope, args.owner, args.kind)))
        except TokenAdminError as exc:
            parser.exit(1, f"{exc}\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; scheduling stopped.\n")
    elif args.command == "token":
        try:
            settings = Settings()
            if args.action == "list":
                print(
                    json.dumps(
                        [asdict(row) for row in list_tokens(settings, args.owner)],
                        default=str,
                        indent=2,
                    )
                )
            elif args.action == "revoke":
                revoke_token(settings, args.token_id, args.owner)
                print("Token revoked.")
            elif args.action == "create":
                expires = None
                if args.expires_days is not None:
                    if args.expires_days < 1:
                        parser.exit(1, "Expiry must be at least one day.\n")
                    expires = datetime.now(UTC) + timedelta(days=args.expires_days)
                info, secret = create_token(
                    settings,
                    args.name,
                    args.owner,
                    scopes=args.scope or ("capture", "read", "write"),
                    expires_at=expires,
                )
                print(json.dumps({**asdict(info), "token": secret.get_secret_value()}, default=str))
            else:
                info, secret = create_token(settings, args.name, args.owner)
                print(json.dumps({**asdict(info), "token": secret.get_secret_value()}, default=str))
        except TokenAdminError as exc:
            parser.exit(1, f"{exc}\n")
        except psycopg.Error:
            parser.exit(1, "Database operation failed; no token was displayed.\n")
    elif args.command == "migrate":
        command.upgrade(migration_config(), "head")
    elif args.command == "init":
        token = initialize(Settings())
        print(
            f"API token (shown once): {token}"
            if token
            else "Already initialized; no token changed."
        )
    else:
        run_worker(Settings())


def describe(report: FsckReport) -> str:
    """A short, human-readable fsck report; examples are storage keys or item IDs."""
    checked = report.checked
    lines = [
        f"fsck: {report.status} ({checked['objects']} objects, {checked['objects_hashed']} "
        f"re-hashed at sample {report.sample:g}, {checked['items']} items)"
    ]
    for finding in report.findings:
        lines.append(f"{finding.severity}: {finding.check} ({finding.count}) {finding.message}")
        lines.extend(f"  {example}" for example in finding.examples)
    return "\n".join(lines)


def run_worker(settings: Settings) -> None:
    stop = threading.Event()
    storage = FileSystemStorage(settings.storage_path)
    worker = Worker(settings, storage)
    threads = [threading.Thread(target=worker.run_forever, args=(stop,), daemon=True)]
    if settings.maintenance_interval_hours > 0:
        loop = MaintenanceLoop(settings, storage)
        threads.append(threading.Thread(target=loop.run_forever, args=(stop,), daemon=True))
    if mail_enabled(settings) and settings.mail_poll_minutes > 0:
        mail = MailLoop(settings, storage)
        threads.append(threading.Thread(target=mail.run_forever, args=(stop,), daemon=True))
    for thread in threads:
        thread.start()
    try:
        # Readiness reports the loops; the health server handles shutdown signals.
        uvicorn.run(
            create_app(
                settings,
                worker=True,
                worker_alive=lambda: all(thread.is_alive() for thread in threads),
            ),
            host="0.0.0.0",
            port=settings.worker_port,
            access_log=False,
        )
    finally:
        stop.set()
        # Let a running job record its result; the lease recovers anything cut off here.
        for thread in threads:
            thread.join(timeout=SHUTDOWN_GRACE_SECONDS)
