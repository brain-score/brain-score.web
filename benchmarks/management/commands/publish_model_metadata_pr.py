import json
import os
from django.core.management.base import BaseCommand, CommandError
from benchmarks.model_metadata.github import GitHub, ProposalError
from benchmarks.model_metadata.kinds import MODEL


class Command(BaseCommand):
    help = "Publish validated model metadata authorized by a merged domain-repository PR."
    kind = MODEL

    def add_arguments(self, parser):
        parser.add_argument("--domain", required=True)
        parser.add_argument("--pr", type=int, required=True)
        parser.add_argument(
            "--path",
            dest="paths",
            action="append",
            help="Publish only this metadata path; repeat for multiple files.",
        )
        parser.add_argument("--format", choices=("text", "json"), default="text")

    def handle(self, *args, **options):
        from brainscore_core.metadata import MetadataError
        from benchmarks.model_metadata.publishing import publish_pull_request

        token = os.environ.get("METADATA_PUBLISH_GITHUB_TOKEN")
        if not token:
            raise CommandError(
                "METADATA_PUBLISH_GITHUB_TOKEN is required for trusted publication."
            )
        try:
            results = publish_pull_request(
                options["domain"],
                options["pr"],
                GitHub(token, read_only=True),
                paths=options["paths"],
                kind=self.kind,
            )
        except (ProposalError, MetadataError) as exc:
            raise CommandError(str(exc)) from exc
        if any(result["status"] in {"published", "unchanged"} for result in results):
            # Retry also refreshes contexts if a previous run published successfully
            # but failed during refresh or cache invalidation.
            from django.db import connection
            from benchmarks.utils import invalidate_domain_cache

            with connection.cursor() as cursor:
                cursor.execute("REFRESH MATERIALIZED VIEW " + self.kind.view)
            refresh = invalidate_domain_cache(options["domain"])
            if refresh.get("status") != "success":
                raise CommandError("Metadata is published, but shared cache refresh failed. Retry publication.")
        if options["format"] == "json":
            self.stdout.write(json.dumps(results, sort_keys=True))
        else:
            for result in results:
                self.stdout.write(f"{result['path']}: {result['status']}")
                if result.get("deferred_models"):
                    self.stdout.write(
                        "Deferred unregistered models: "
                        + ", ".join(result["deferred_models"])
                    )
