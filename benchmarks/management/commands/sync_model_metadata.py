"""Run merged-PR synchronization inside the deployed website environment."""
import json
import os
from datetime import datetime, timezone
from io import StringIO

from django.conf import settings
from django.core.cache import caches
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from benchmarks.model_metadata.github import GitHub, ProposalError, domains, kind_target
from benchmarks.model_metadata.kinds import MODEL
from benchmarks.model_metadata.monitoring import report_run
from benchmarks.model_metadata.synchronization import DryRunState, RedisState, sync_domain, timestamp

LOCK_ID = MODEL.sync_lock_id


class Command(BaseCommand):
    help = "Synchronize merged metadata PRs using the deployed database, App and shared cache."
    kind = MODEL
    lock_id = LOCK_ID

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--since", help="Explicit UTC start for a read-only dry run")

    def handle(self, *args, **options):
        kind = self.kind
        if not options["dry_run"] and not getattr(settings, kind.enabled_setting, False):
            self.stdout.write("Metadata synchronization disabled.")
            return
        if options["since"] and not options["dry_run"]:
            raise CommandError("Use --since only with --dry-run; activation sets the persistent start time.")
        monitor = not options["dry_run"]
        success = False
        try:
            start = timestamp(options["since"] or getattr(settings, kind.start_setting, ""))
            now = datetime.now(timezone.utc)
            if start > now:
                raise ProposalError("Synchronization start time is in the future.")
            expected = getattr(settings, "MODEL_METADATA_SYNC_EXPECTED_DATABASE", "")
            if not expected or connection.vendor != "postgresql":
                raise ProposalError("Configure the expected PostgreSQL synchronization database.")
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database()")
                if cursor.fetchone()[0] != expected:
                    raise ProposalError("Synchronization database does not match the configured target.")
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SET statement_timeout = '120s'")
                cursor.execute("SELECT pg_try_advisory_lock(%s)", [self.lock_id])
                acquired = cursor.fetchone()[0]
            if not acquired:
                monitor = False
                self.stdout.write("Another metadata synchronization is running.")
                return
            try:
                # Direct Redis operations fail closed even if cache IGNORE_EXCEPTIONS is enabled.
                state = (DryRunState() if options["dry_run"]
                         else RedisState(caches["redis"], kind.state_key))
                registry = domains()
                if not registry:
                    raise ProposalError("No metadata repositories are configured.")
                reports = []
                for domain, config in registry.items():
                    try:
                        if kind is not MODEL:
                            kind_target(domain, kind)
                        with GitHub.reader(config) as github:
                            reports.append(sync_domain(domain, config, github, state, start, now,
                                                       self.publish, dry_run=options["dry_run"], kind=kind))
                    except Exception as exc:
                        reports.append({"domain": domain, "errors": [{"error": type(exc).__name__}]})
                self.stdout.write(json.dumps(reports, sort_keys=True))
                if any(report["errors"] for report in reports):
                    raise CommandError("Metadata synchronization has failed PRs; cursors retained for retry.")
            finally:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_unlock(%s)", [self.lock_id])
            success = True
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError("Metadata synchronization failed: " + type(exc).__name__) from None
        finally:
            if monitor:
                if kind is MODEL:
                    # The model metric keeps its name and its one dimension.
                    report_run(success)
                else:
                    report_run(success, kind.metric_name)

    @classmethod
    def publish(
        cls, domain: str, number: int, github: GitHub, paths: list[str] | None = None
    ) -> list[dict]:
        previous = os.environ.get("METADATA_PUBLISH_GITHUB_TOKEN")
        os.environ["METADATA_PUBLISH_GITHUB_TOKEN"] = github.session.headers["Authorization"].split(" ", 1)[1]
        try:
            output = StringIO()
            call_command(
                cls.kind.publish_command,
                domain=domain,
                pr=number,
                paths=paths,
                format="json",
                stdout=output,
            )
            return json.loads(output.getvalue())
        finally:
            if previous is None:
                os.environ.pop("METADATA_PUBLISH_GITHUB_TOKEN", None)
            else:
                os.environ["METADATA_PUBLISH_GITHUB_TOKEN"] = previous
