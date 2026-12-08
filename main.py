"""NOVA Job Hunter AI - command line entry point.

Commands
--------
    python main.py auth                        Run the Gmail OAuth 2.0 consent flow.
    python main.py collect [--query Q] [--max N] [--dry-run] [--force]
                                               Collect, parse and store job emails.
    python main.py search "Python Developer" [--location L] [--remote] [--provider P]
                                               [--limit N] [--min-score S] [--category C]
                                               [--include-gmail] [--show N]
                                               Discover jobs from authorized APIs/RSS.
    python main.py stats                        Show database statistics.
    python main.py history [--limit N]          Show the email processing history.
    python main.py show [--limit N]             List stored jobs.
    python main.py demo [--reset]               Parse bundled sample emails (offline).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config.logging_config import setup_logging
from config.settings import BASE_DIR, get_settings
from core.models import RawEmail
from core.pipeline import JobCollectionPipeline
from database import (
    Base,
    EmailHistoryRepository,
    JobRepository,
    create_db_engine,
    init_db,
    make_session_factory,
)
from discovery import DiscoveryQuery, create_default_discovery_service
from integrations.gmail_client import create_default_gmail_client

FIXTURES_DIR = BASE_DIR / "tests" / "fixtures"


# --------------------------------------------------------------------------- #
# Infrastructure helpers
# --------------------------------------------------------------------------- #
def build_engine():
    """Create an engine + schema for the configured database."""
    engine = create_db_engine(get_settings().resolved_database_url)
    init_db(engine)
    return engine


def build_repository() -> JobRepository:
    return JobRepository(make_session_factory(build_engine()))


def build_repositories() -> tuple[JobRepository, EmailHistoryRepository]:
    """Build both repositories over a single shared engine."""
    session_factory = make_session_factory(build_engine())
    return JobRepository(session_factory), EmailHistoryRepository(session_factory)


def _human(value: str | None, fallback: str = "-") -> str:
    text = (value or "").strip()
    return text if text else fallback


def _job_skills(job) -> list[str]:
    if hasattr(job, "skills_list"):
        return job.skills_list
    return list(getattr(job, "required_skills", []) or [])


def _job_issues(job) -> list[str]:
    if hasattr(job, "validation_issue_list"):
        return job.validation_issue_list
    return list(getattr(job, "validation_issues", []) or [])


def print_job(job) -> None:
    """Pretty-print a stored or parsed job to the console."""
    skills = ", ".join(_job_skills(job))
    confidence = getattr(job, "parsing_confidence", None)
    issues = _job_issues(job)

    print(f"  Title        : {_human(job.job_title)}")
    print(f"  Company      : {_human(job.company_name)}")
    print(f"  Location     : {_human(job.location)}")
    print(f"  Platform     : {_human(job.source_platform)}")
    print(f"  Employment   : {_human(job.employment_type)}")
    print(f"  Salary       : {_human(job.salary)}")
    print(f"  Apply email  : {_human(job.application_email)}")
    print(f"  Skills       : {_human(skills)}")
    print(f"  URL          : {_human(job.job_url)}")

    category = getattr(job, "job_category", None)
    is_remote = getattr(job, "is_remote", False)
    match_score = getattr(job, "match_score", None)
    match_rationale = getattr(job, "match_rationale", "")
    discovery_source = getattr(job, "discovery_source", None)
    if category:
        print(f"  Category     : {category}")
    if is_remote:
        print("  Remote       : yes")
    if discovery_source:
        print(f"  Discovered   : {discovery_source}")
    if match_score is not None:
        print(f"  Match score  : {match_score}")
    if match_rationale:
        print(f"  Match reason : {match_rationale}")

    if confidence is not None:
        print(f"  Confidence   : {confidence}")
    if issues:
        print(f"  Issues       : {', '.join(issues)}")
    email_date = getattr(job, "email_date", None)
    print(f"  Email date   : {email_date.isoformat() if email_date else '-'}")
    print(f"  Source email : {_human(job.email_subject)}")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_auth(_args: argparse.Namespace) -> int:
    client = create_default_gmail_client()
    client.authenticate()
    print("Gmail authentication successful. Token stored securely.")
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    client = create_default_gmail_client()
    repository, history = build_repositories()
    pipeline = JobCollectionPipeline(client, repository, history)
    summary = pipeline.run(
        query=args.query, max_results=args.max, dry_run=args.dry_run, force=args.force
    )

    print("\n=== Collection Summary ===")
    print(f"  Emails fetched        : {summary.emails_fetched}")
    print(f"  Emails already done   : {summary.emails_already_processed}")
    print(f"  Emails with jobs      : {summary.emails_with_jobs}")
    print(f"  Emails needs review   : {summary.emails_needs_review}")
    print(f"  Emails failed         : {summary.emails_failed}")
    print(f"  Jobs found            : {summary.total_jobs_found}")
    print(f"  Jobs saved            : {summary.jobs_saved}")
    print(f"  Duplicates skipped    : {summary.duplicates_skipped}")
    print(f"  Low-confidence jobs   : {summary.jobs_low_confidence}")
    print(f"  Duration              : {summary.duration_seconds}s")
    print(f"  By platform           : {summary.platform_breakdown}")

    if summary.parsed_jobs:
        print("\n=== Extracted Jobs ===")
        for index, job in enumerate(summary.parsed_jobs, start=1):
            print(f"\n[{index}]")
            print_job(job)
    return 0


def _build_gmail_runner(repository: JobRepository, history: EmailHistoryRepository):
    """Return a callable that runs one Gmail collection cycle (for --include-gmail)."""

    def _run():
        pipeline = JobCollectionPipeline(
            create_default_gmail_client(), repository, history
        )
        return pipeline.run()

    return _run


def cmd_search(args: argparse.Namespace) -> int:
    settings = get_settings()
    repository, history = build_repositories()

    gmail_runner = (
        _build_gmail_runner(repository, history) if args.include_gmail else None
    )
    service = create_default_discovery_service(repository, gmail_runner=gmail_runner)

    providers = tuple(args.provider) if args.provider else settings.discovery_providers
    location = args.location if args.location is not None else settings.discovery_location

    query = DiscoveryQuery(
        title=args.title or "",
        location=location,
        remote=args.remote,
        limit=args.limit,
        providers=providers,
    )

    print(f"\n=== Job Search: {args.title or '(all jobs)'} ===")
    print(f"  Location     : {location or '(any)'}{'  ·  Remote only' if args.remote else ''}")
    print(f"  Providers    : {', '.join(providers) if providers else 'all'}")
    print(f"  Gmail alerts : {'included' if args.include_gmail else 'not included'}")

    summary = service.search(query, include_gmail=args.include_gmail)

    print("\n=== Discovery Summary ===")
    print(f"  Providers OK          : {summary.providers_ok}/{summary.providers_total}")
    print(f"  Postings found        : {summary.total_found}")
    print(f"  Jobs saved            : {summary.jobs_saved}")
    print(f"  Duplicates skipped    : {summary.duplicates_skipped}")
    print(f"  Jobs skipped          : {summary.jobs_skipped}")
    print(f"  Jobs scored           : {summary.jobs_scored}")
    print(f"  Matching engine       : {summary.matching_engine}")
    print(f"  Duration              : {summary.duration_seconds}s")
    for result in summary.provider_results:
        status = "ok" if result.ok else f"error: {result.error}"
        print(f"    - {result.provider:<18}: {len(result.postings):>3} posting(s)  [{status}]")
    if summary.errors:
        print(f"  Errors                : {len(summary.errors)}")

    jobs = repository.search_jobs(
        category=args.category or None,
        location=args.location_filter or None,
        remote_only=args.remote,
        min_match_score=args.min_score,
        text=None if (args.category or args.location_filter) else (args.title or None),
        limit=args.show,
    )
    print(f"\n=== Matching Jobs ({len(jobs)}) ===")
    for index, job in enumerate(jobs, start=1):
        print(f"\n[{index}]")
        print_job(job)
    return 0


def cmd_stats(_args: argparse.Namespace) -> int:
    repository, history = build_repositories()
    print("\n=== Database Statistics ===")
    print(f"  Total jobs stored    : {repository.count()}")
    print(f"  By platform          : {repository.platform_counts()}")
    print("\n=== Sync / Processing History ===")
    print(f"  Emails processed     : {history.count()}")
    print(f"  By status            : {history.status_counts()}")
    state = history.all_state()
    if state:
        print(f"  Last run at          : {state.get('last_run_at', '-')}")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    _, history = build_repositories()
    rows = history.list_recent(limit=args.limit)
    print(f"\n=== Processing History (latest {len(rows)}) ===")
    for row in rows:
        received = row.received_at.isoformat() if row.received_at else "-"
        print(
            f"\n[{row.id}] {row.status.upper()}  jobs={row.job_count}  attempts={row.attempts}\n"
            f"  Message : {row.gmail_message_id}\n"
            f"  Subject : {_human(row.subject)}\n"
            f"  Sender  : {_human(row.sender)}\n"
            f"  Received: {received}"
        )
        if row.error:
            print(f"  Error   : {row.error}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    repository = build_repository()
    jobs = repository.all_jobs(limit=args.limit)
    print(f"\n=== Stored Jobs ({len(jobs)}) ===")
    for index, job in enumerate(jobs, start=1):
        print(f"\n[{index}] id={job.id} created={job.created_at}")
        print_job(job)
    return 0


def _load_sample_emails(fixtures_dir: Path) -> list[RawEmail]:
    """Build RawEmail objects from bundled fixture files (html + text paired by stem)."""
    if not fixtures_dir.exists():
        raise FileNotFoundError(f"Fixtures directory not found: {fixtures_dir}")

    emails: list[RawEmail] = []
    html_files = sorted(fixtures_dir.glob("*.html"))
    text_files = sorted(fixtures_dir.glob("*.txt"))
    stems = sorted({path.stem for path in html_files + text_files})

    for stem in stems:
        html_path = fixtures_dir / f"{stem}.html"
        text_path = fixtures_dir / f"{stem}.txt"
        if stem.startswith("linkedin"):
            sender = "jobs-listings@linkedin.com"
            subject = "Your job alert for Python Developer"
        elif stem.startswith("indeed"):
            sender = "alert@indeed.com"
            subject = "New jobs for your search: Python Developer"
        else:
            sender = "alert@example.com"
            subject = f"Sample alert: {stem}"

        emails.append(
            RawEmail(
                message_id=f"sample-{stem}",
                thread_id=f"thread-{stem}",
                subject=subject,
                sender=sender,
                html_body=html_path.read_text(encoding="utf-8") if html_path.exists() else None,
                text_body=text_path.read_text(encoding="utf-8") if text_path.exists() else None,
            )
        )
    return emails


def cmd_demo(args: argparse.Namespace) -> int:
    engine = build_engine()
    if args.reset:
        Base.metadata.drop_all(engine)
        init_db(engine)
        print("Database cleared.")

    session_factory = make_session_factory(engine)
    repository = JobRepository(session_factory)
    history = EmailHistoryRepository(session_factory)
    emails = _load_sample_emails(FIXTURES_DIR)
    pipeline = JobCollectionPipeline(_FixtureGmailClient(emails), repository, history)

    print(f"\n=== Offline Demo ({len(emails)} sample emails) ===")
    summary = pipeline.run(force=True)

    print("\n=== Per-Email Extraction ===")
    for index, job in enumerate(summary.parsed_jobs, start=1):
        print(f"\n[{index}]")
        print_job(job)

    print("\n=== Demo Summary ===")
    print(f"  Emails fetched        : {summary.emails_fetched}")
    print(f"  Jobs found            : {summary.total_jobs_found}")
    print(f"  Jobs saved            : {summary.jobs_saved}")
    print(f"  Duplicates skipped    : {summary.duplicates_skipped}")
    print(f"  Emails needs review   : {summary.emails_needs_review}")
    print(f"  By status             : {history.status_counts()}")
    print(f"  Total in database     : {repository.count()}")
    return 0


class _FixtureGmailClient:
    """Offline Gmail stand-in that serves bundled sample emails (demo only)."""

    def __init__(self, emails: list[RawEmail]) -> None:
        self._emails = emails

    def list_message_ids(self, query: str, max_results: int = 100) -> list[str]:
        return [email.message_id for email in self._emails[:max_results]]

    def fetch_emails_by_ids(self, message_ids: list[str]):
        wanted = set(message_ids)
        return [email for email in self._emails if email.message_id in wanted], []

    def fetch_job_emails(self, query: str, max_results: int = 100) -> list[RawEmail]:
        return self._emails[:max_results]


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #
def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nova", description="NOVA Job Hunter AI - collect, discover and score jobs."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("auth", help="Run the Gmail OAuth 2.0 consent flow.")

    collect = subparsers.add_parser("collect", help="Collect job emails from Gmail.")
    collect.add_argument("--query", default=None, help="Override the Gmail search query.")
    collect.add_argument("--max", type=int, default=None, help="Maximum emails to fetch.")
    collect.add_argument("--dry-run", action="store_true", help="Parse but do not store.")
    collect.add_argument(
        "--force",
        action="store_true",
        help="Reprocess emails even if already present in the history.",
    )

    search = subparsers.add_parser(
        "search", help="Discover jobs from authorized APIs and RSS feeds."
    )
    search.add_argument(
        "title", nargs="?", default="",
        help="Job title or category, e.g. 'Python Developer'.",
    )
    search.add_argument(
        "--location", default=None,
        help="Location to search (defaults to the configured location).",
    )
    search.add_argument("--remote", action="store_true", help="Only remote jobs.")
    search.add_argument(
        "--provider", action="append",
        help="Restrict to one provider (repeatable). Defaults to all configured providers.",
    )
    search.add_argument("--limit", type=int, default=25, help="Max postings per provider.")
    search.add_argument(
        "--min-score", type=float, default=None, help="Minimum CV match score (0-100)."
    )
    search.add_argument("--category", default=None, help="Filter results by job category.")
    search.add_argument(
        "--location-filter", default=None, help="Filter stored results by location text."
    )
    search.add_argument(
        "--include-gmail", action="store_true",
        help="Also run the Gmail job-alert pipeline as a discovery source.",
    )
    search.add_argument("--show", type=int, default=20, help="Max jobs to display.")

    subparsers.add_parser("stats", help="Show database statistics.")

    history = subparsers.add_parser("history", help="Show the email processing history.")
    history.add_argument("--limit", type=int, default=20, help="Maximum entries to display.")

    show = subparsers.add_parser("show", help="List stored jobs.")
    show.add_argument("--limit", type=int, default=20, help="Maximum jobs to display.")

    demo = subparsers.add_parser("demo", help="Parse bundled sample emails offline.")
    demo.add_argument("--reset", action="store_true", help="Clear all tables first.")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    settings = get_settings()
    setup_logging(settings.logs_dir, settings.log_level)

    commands = {
        "auth": cmd_auth,
        "collect": cmd_collect,
        "search": cmd_search,
        "stats": cmd_stats,
        "history": cmd_history,
        "show": cmd_show,
        "demo": cmd_demo,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
