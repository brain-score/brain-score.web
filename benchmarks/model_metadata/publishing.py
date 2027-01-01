"""Trusted publication entry point. Never called by the editor or preview."""

import hashlib
from typing import Any

from django.db import connection, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from .github import ProposalError, target, allowed_path, kind_target
from .kinds import MODEL
from .writer import write_tables, lock_metadata_publication
from benchmarks.models import (  # noqa: F401 (the model tables stay importable here)
    ModelMetadataPublication,
    ModelMetadataRevision,
    Model,
    ModelMeta,
)


@transaction.atomic
def publish_pull_request(
    domain: str,
    number: int,
    github: Any,
    paths: list[str] | None = None,
    kind=MODEL,
) -> list[dict[str, Any]]:
    """Publish the metadata files of one kind that a merged PR changed.

    The kind (``kinds.MODEL`` or ``kinds.BENCHMARK``) selects the plugin root,
    the tables and the steps that apply only to one kind.
    """
    from brainscore_core.metadata import load
    from brainscore_core.metadata.storage import legacy_projection

    Publication, Revision = kind.publications, kind.revisions
    root = kind.document_key
    config = target(domain) if kind is MODEL else kind_target(domain, kind)
    repo = config["repository"]
    pr = github.request("GET", f"/repos/{repo}/pulls/{number}")
    if (
        not pr.get("merged")
        or pr["base"]["ref"] != config["branch"]
        or pr["base"]["repo"]["full_name"] != repo
    ):
        raise ProposalError(
            "Only a merged PR targeting the configured repository branch can publish metadata."
        )
    files = github.pages(f"/repos/{repo}/pulls/{number}/files")
    candidates = [
        item
        for item in files
        if allowed_path(config, item["filename"], kind.root_key)
        or allowed_path(config, item.get("previous_filename", ""), kind.root_key)
    ]
    if kind.legacy_files_may_go:
        candidates = _without_legacy_removals(
            candidates, config, repo, pr, github, kind
        )
    lock_metadata_publication(kind)
    if any(
        item["status"] == "renamed"
        or (item["status"] == "removed" and not _may_go(item, repo, kind))
        for item in candidates
    ):
        raise ProposalError(
            "Metadata file removal/rename requires a separate reviewed migration."
        )
    if paths is not None:
        requested = set(paths)
        if not requested <= {item["filename"] for item in candidates}:
            raise ProposalError(
                "Retry paths must be metadata files changed by this PR."
            )
        candidates = [item for item in candidates if item["filename"] in requested]
    registered = set()
    if kind.requires_registered_row:
        registered = set(
            Model.objects.filter(domain__iexact=domain)
            .annotate(metadata_name=Lower("name"))
            .values_list("metadata_name", flat=True)
        )
    result = []
    # A benchmark that moves between two files of this PR is published after the
    # file that it leaves; such a file goes once to the end of the list.
    pending, requeued = list(candidates), set()
    candidate_paths = {item["filename"] for item in candidates}
    for item in pending:
        path = item["filename"]
        if item["status"] == "removed":
            result.append({"path": path, "status": "removed"})
            continue
        content, merged_blob = github.file(repo, path, pr["merge_commit_sha"])
        # Legacy files continue through their existing adapter until converted.
        from brainscore_core.metadata.contract import read_yaml

        header = read_yaml(content)
        old_header = {}
        if item["status"] != "added":
            old_content, _ = github.file(repo, path, pr["base"]["sha"])
            old_header = read_yaml(old_content)
        was_v2 = (
            isinstance(old_header, dict) and old_header.get("schema_version") == "2.0"
        )
        if not isinstance(header, dict) or header.get("schema_version") != "2.0":
            if (
                was_v2
                or Publication.objects.filter(repository=repo, path=path).exists()
            ):
                raise ProposalError(
                    "Published metadata cannot be downgraded to a legacy schema."
                )
            continue
        document = load(content, domain)
        if root not in document:
            raise ProposalError(
                f"{path}: the document kind does not match its plugin root."
            )
        _, head_blob = github.file(repo, path, pr["head"]["sha"])
        if head_blob != merged_blob:
            raise ProposalError(
                "Merged metadata differs from the PR head. A new merged PR is required."
            )
        if (
            was_v2
            and not kind.key_set_may_change
            and set(load(old_content, domain)[root]) != set(document[root])
        ):
            raise ProposalError(
                "Model additions/removals require a separate registration migration."
            )
        with transaction.atomic():
            if connection.vendor != "postgresql":
                raise ProposalError(
                    "Publication requires PostgreSQL transaction locks."
                )
            lock = int.from_bytes(
                hashlib.sha256(f"{repo}:{path}".encode()).digest()[:8],
                "big",
                signed=True,
            )
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock])
            try:
                _, current_blob = github.file(repo, path, config["branch"])
            except ProposalError as exc:
                # A later PR removed the model file; the benchmark rules differ.
                if kind is not MODEL or exc.status_code != 404:
                    raise
                current_blob = None
            if current_blob != merged_blob:
                result.append({"path": path, "status": "superseded"})
                continue
            existing = list(
                kind.active(
                    Publication.objects.select_for_update().filter(
                        repository=repo, path=path
                    )
                )
            )
            identifiers = set(document[root])
            if (
                not kind.key_set_may_change
                and existing
                and any(record.blob_sha != merged_blob for record in existing)
            ):
                # A partial import has fewer publication rows than the full file.
                # Compare the original file, not the number of published rows.
                previous_content, _ = github.file(repo, path, existing[0].commit_sha)
                if set(load(previous_content, domain)[root]) != identifiers:
                    raise ProposalError(
                        "Adding or removing models in a published file requires a separate reviewed migration."
                    )
            outcome = {"path": path}
            if kind.requires_registered_row:
                deferred = sorted(
                    identifier
                    for identifier in identifiers
                    if identifier.lower() not in registered
                )
                if deferred:
                    outcome["deferred_models"] = deferred
                document = dict(
                    document,
                    **{
                        root: {
                            identifier: entry
                            for identifier, entry in document[root].items()
                            if identifier.lower() in registered
                        }
                    },
                )
                if not document[root]:
                    result.append(dict(outcome, status="deferred"))
                    continue
            # Active publications of this file whose identifier left the document.
            removed = [
                record
                for record in existing
                if kind.key_set_may_change
                and record.identifier.lower()
                not in {identifier.lower() for identifier in document[root]}
            ]
            if (
                existing
                and not removed
                and all(
                    any(
                        record.identifier == identifier
                        and record.blob_sha == merged_blob
                        for record in existing
                    )
                    for identifier in document[root]
                )
            ):
                result.append(dict(outcome, status="unchanged"))
                continue
            if not kind.requires_registered_row:
                _require_registered(
                    document[root], existing, repo, path, pr, github, kind
                )
            previous_documents = {
                record.identifier: record.document for record in existing
            }
            moved = False
            for identifier, entry in document[root].items():
                publication = (
                    kind.active(
                        Publication.objects.select_for_update().filter(
                            domain__iexact=domain, identifier__iexact=identifier
                        )
                    )
                ).first()
                if publication and (
                    publication.repository != repo or publication.path != path
                ):
                    if (
                        kind.key_set_may_change
                        and publication.repository == repo
                        and publication.path in candidate_paths
                        and path not in requeued
                    ):
                        moved = True
                        break
                    raise ProposalError(
                        f"{kind.name.capitalize()} is already bound to a different repository file."
                    )
                if publication and publication.blob_sha == merged_blob:
                    continue
            if moved:
                # Nothing of this file is written yet.
                requeued.add(path)
                pending.append(item)
                continue
            # Validate the complete file and repository mapping before canonical writes.
            if not was_v2 and kind.complete_bootstrap:
                from .bootstrap import require_complete_bootstrap
                require_complete_bootstrap(document)
            tables = kind.to_tables(document)
            if kind.removed_field:
                _require_free_score_identifiers(tables[root], removed, kind)
            write_tables(
                tables,
                kind=kind,
                removed=[(record.domain, record.identifier) for record in removed],
            )
            for identifier, entry in document[root].items():
                if not kind.legacy_projection:
                    break
                previous = previous_documents.get(identifier)
                values = legacy_projection(entry, previous)
                if "huggingface_link" in values:
                    values["hugging_face_link"] = values.pop("huggingface_link")
                for model in Model.objects.filter(
                    domain__iexact=domain, name__iexact=identifier
                ):
                    meta = ModelMeta.objects.filter(model=model).first()
                    # Bootstrap adds descriptive metadata without changing the
                    # existing fields used by leaderboard contexts and filters.
                    if previous is None and meta is not None:
                        continue
                    meta = meta or ModelMeta(model=model)
                    for key, value in values.items():
                        setattr(meta, key, value)
                    for key, value in values.items():
                        field = ModelMeta._meta.get_field(key)
                        if value is not None:
                            field.run_validators(field.to_python(value))
                    meta.save()

            merged_by = (pr.get("merged_by") or {}).get("login", "")
            for identifier, entry in document[root].items():
                # A removed publication of another file is free to bind again.
                publication = Publication.objects.filter(
                    domain__iexact=domain, identifier__iexact=identifier
                ).first()
                if publication is None:
                    publication = Publication(domain=domain, identifier=identifier)
                if kind.removed_field:
                    setattr(publication, kind.removed_field, None)
                publication.repository, publication.path = repo, path
                publication.commit_sha, publication.blob_sha = (
                    pr["merge_commit_sha"],
                    merged_blob,
                )
                publication.pull_request, publication.document = number, entry
                publication.save()
                revision, created = Revision.objects.get_or_create(
                    publication=publication,
                    commit_sha=pr["merge_commit_sha"],
                    defaults={
                        "pull_request": number,
                        "document": entry,
                        "merged_by": merged_by,
                    },
                )
                if not created and revision.document is None:
                    # A benchmark that left one file of this commit for another.
                    revision.document = entry
                    revision.save()
            # The publication row and its revisions stay as the audit trail.
            for publication in removed:
                setattr(publication, kind.removed_field, timezone.now())
                publication.save()
                Revision.objects.get_or_create(
                    publication=publication,
                    commit_sha=pr["merge_commit_sha"],
                    defaults={
                        "pull_request": number,
                        "document": None,
                        "merged_by": merged_by,
                    },
                )
            outcome = dict(outcome, status="published", **{root: len(document[root])})
            if removed:
                outcome["removed"] = sorted(record.identifier for record in removed)
            result.append(outcome)
    return result


def _may_go(item, repo, kind):
    """A removed model file without an active publication has nothing to migrate.

    Benchmarks have their own rule, ``_without_legacy_removals``.
    """
    return (
        kind is MODEL
        and not kind.active(
            kind.publications.objects.filter(repository=repo, path=item["filename"])
        ).exists()
    )


def _is_v2(content):
    from brainscore_core.metadata.contract import read_yaml

    header = read_yaml(content)
    return isinstance(header, dict) and header.get("schema_version") == "2.0"


def _without_legacy_removals(candidates, config, repo, pr, github, kind):
    """Skip deleted legacy files; a renamed legacy file publishes its new path.

    A removed file, or the old path of a rename, is skipped when its blob at the
    base commit is not v2 and no publication row (also a removed one) has that
    path. Otherwise the item stays, and the caller rejects it.
    """
    result = []
    for item in candidates:
        if item["status"] not in {"removed", "renamed"}:
            result.append(item)
            continue
        old_path = (
            item["filename"]
            if item["status"] == "removed"
            else item.get("previous_filename", "")
        )
        if allowed_path(config, old_path, kind.root_key):
            old_content, _ = github.file(repo, old_path, pr["base"]["sha"])
            if (
                _is_v2(old_content)
                or kind.publications.objects.filter(
                    repository=repo, path=old_path
                ).exists()
            ):
                result.append(item)
                continue
        if item["status"] == "renamed" and allowed_path(
            config, item["filename"], kind.root_key
        ):
            result.append(dict(item, status="added"))
    return result


def _require_free_score_identifiers(rows, removed, kind):
    """A score identifier (``coalesce(score_identifier, identifier)``) of another file
    is a clear error, not a raw unique index violation."""
    from django.db.models.functions import Coalesce

    record_model = kind.tables[kind.document_key][0]
    leaving = {record.identifier.lower() for record in removed}
    for row in rows:
        alias = row["score_identifier"] or row["identifier"]
        other = (
            record_model.objects.annotate(
                score_key=Lower(Coalesce("score_identifier", "identifier"))
            )
            .filter(domain__iexact=row["domain"], score_key=alias.lower())
            .exclude(identifier__iexact=row["identifier"])
            .values_list("identifier", flat=True)
        )
        other = [identifier for identifier in other if identifier.lower() not in leaving]
        if other:
            raise ProposalError(
                f"The score identifier {alias} of {row['identifier']} is already "
                f"used by the benchmark {other[0]}."
            )


def _require_registered(entries, existing, repo, path, pr, github, kind):
    """Each new identifier is a literal registry key of the folder at the merge commit.

    The same rule as the PR check (core ``review.registered_identifiers``); no
    identifier is deferred, and no ``BenchmarkType`` row is needed.
    """
    from brainscore_core.metadata.review import registered_identifiers

    bound = {record.identifier.lower() for record in existing}
    added = [identifier for identifier in entries if identifier.lower() not in bound]
    if not added:
        return
    init = path.rsplit("/", 1)[0] + "/__init__.py"
    try:
        code, _ = github.file(repo, init, pr["merge_commit_sha"])
    except ProposalError as exc:
        if exc.status_code != 404:
            raise
        code = ""
    registered = registered_identifiers(code)
    missing = [identifier for identifier in added if identifier not in registered]
    if missing:
        raise ProposalError(
            f"{path}: not registered as literal {kind.registry_name} keys in "
            f"{init}: {', '.join(missing)}"
        )
