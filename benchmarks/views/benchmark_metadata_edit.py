"""Propose a change to the metadata of one benchmark; the model editor's workflow.

The steps and screens are those of ``metadata_edit``: sign-in, folder choice when
the file is not known, the form, the review page (``metadata-review``), GitHub
authorization (``metadata-github-callback``), the App pull request and the PR
preview. Edited metadata is never saved here; the sync publishes it after merge.
"""

from copy import deepcopy
from types import SimpleNamespace
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from benchmarks.benchmark_metadata.card import find_record
from benchmarks.model_metadata.github import (
    GitHub, ProposalError, allowed_path, configured, kind_target,
)
from benchmarks.model_metadata.kinds import BENCHMARK
from benchmarks.models import BenchmarkInstance, BenchmarkMetadataPublication
from .metadata_edit import ModelFolderForm, contributor_required, preview_limit, store_draft


class BenchmarkFolderForm(ModelFolderForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["model_folder"]
        field.label = "Benchmark folder"
        field.help_text = "The folder containing this benchmark's registration in the repository benchmarks directory."


def editor_configured():
    """The model editor's configuration and the benchmark editor's own switch (default off)."""
    return bool(configured() and getattr(settings, "BENCHMARK_METADATA_EDIT_ENABLED", False))


def latest_instance(benchmark):
    """The latest version of a benchmark: the highest version of its type.

    The rule of ``mv_latest_benchmark_instance`` (``MAX(version)`` for each type), which
    the leaderboard, compare and explore use.
    """
    return (BenchmarkInstance.objects.filter(benchmark_type_id=benchmark.benchmark_type_id)
            .order_by("-version").first())


def older_version(request, benchmark, route, **kwargs):
    """None on the latest version; else a GET goes to the latest version, a POST is refused."""
    latest = latest_instance(benchmark)
    if latest is None or latest.id == benchmark.id:
        return None
    if request.method == "GET":
        url = reverse(route, kwargs=dict(kwargs, domain=benchmark.benchmark_type.domain, id=latest.id))
        query = request.META.get("QUERY_STRING", "")
        return HttpResponseRedirect(url + ("?" + query if query else ""))
    return render(request, "benchmarks/metadata_editor.html", {
        "subject": "benchmark", "subject_name": benchmark.benchmark_type.identifier,
        "error": "This page shows an older version of the benchmark. Edit the latest version."},
        status=409)


def draft_refusal(draft):
    """Why a stored benchmark draft can no longer be submitted, or None."""
    if not editor_configured():
        return "Benchmark metadata editing is not available."
    benchmark = BenchmarkInstance.objects.filter(id=draft.get("benchmark_id")).first()
    latest = latest_instance(benchmark) if benchmark is not None else None
    if latest is None or latest.id != benchmark.id:
        return "A newer version of this benchmark was added. Start again from its page."
    return None


def edit_available(domain, card_state):
    """The edit entry of the benchmark page: a URL can be built, as for the model page."""
    if card_state not in ("card", "minimum") or not editor_configured():
        return False
    try:
        kind_target(domain, BENCHMARK)
    except ProposalError:
        return False
    return True


def lookup(domain, id):
    """(benchmark, identifier, publication, config) of a benchmark page."""
    if not editor_configured():
        raise Http404("Metadata editing is not available yet.")
    try:
        config = kind_target(domain, BENCHMARK)
    except ProposalError:
        raise Http404("Metadata editing is not available for this domain.") from None
    benchmark = (BenchmarkInstance.objects.select_related("benchmark_type")
                 .filter(id=id, benchmark_type__domain=domain).first())
    if benchmark is None:
        raise Http404
    identifier = benchmark.benchmark_type.identifier
    record = find_record(domain, identifier)
    publication = None
    if record is not None:
        identifier = record.identifier
        publication = BenchmarkMetadataPublication.objects.filter(
            domain__iexact=domain, identifier__iexact=identifier, removed_at__isnull=True
        ).first()
    # A publication of another repository (a local loader) names no file of this target:
    # the editor searches the target repository instead.
    if publication is not None and publication.repository != config["repository"]:
        publication = None
    return benchmark, identifier, publication, config


def _destination(request, form, identifier, config, message="", status=200):
    return render(request, "benchmarks/metadata_destination.html", {
        "form": form, "edit_url": request.path, "subject": "benchmark",
        "subject_name": identifier, "repository": config["repository"],
        "model_root": config[BENCHMARK.root_key], "discovery_message": message,
    }, status=status)


@never_cache
@require_http_methods(["GET", "POST"])
@contributor_required(subject="benchmark")
def edit(request, domain, id):
    benchmark, identifier, publication, config = lookup(domain, id)
    refused = older_version(request, benchmark, "benchmark-metadata-edit")
    if refused is not None:
        return refused
    from brainscore_core.metadata import MetadataError, validate
    from benchmarks.benchmark_metadata.editor import (
        benchmark_sections, describe_benchmark_changes, make_benchmark_editor,
    )
    from benchmarks.benchmark_metadata.proposal import (
        benchmark_document, check_file, folder_path, replace_entry,
    )
    from benchmarks.model_metadata.policy import protected_changes

    if request.method == "GET" and request.headers.get("X-Metadata-Modal") != "1":
        return HttpResponseRedirect(f"/benchmark/{domain}/{id}?metadata_edit=1")
    subject = {"subject": "benchmark", "subject_name": identifier}
    choosing = False
    location_form = None
    try:
        folder = request.GET.get("folder", "")
        discovery_message = ""
        if publication is None and not folder and request.method == "GET":
            from benchmarks.model_metadata.proposal_source import discover_model_folder

            try:
                with GitHub.reader(config) as github:
                    folder, discovery_message = discover_model_folder(
                        github, config, identifier, BENCHMARK)
            except ProposalError:
                discovery_message = ("Automatic folder lookup is temporarily unavailable. "
                                     "Choose the benchmark folder below.")
        choosing = publication is None and not folder
        if choosing:
            location_form = BenchmarkFolderForm(request.POST if request.method == "POST" else None)
            if request.method != "POST" or not location_form.is_valid():
                return _destination(request, location_form, identifier, config,
                                    discovery_message)
            folder = location_form.cleaned_data["model_folder"]
        path = publication.path if publication is not None else folder_path(config, folder)
        with GitHub.reader(config) as github:
            document, content, blob, key, path = benchmark_document(
                github, config, domain, path, identifier)
        entry = document["benchmarks"][key]
        submitting = request.method == "POST" and not choosing
        if submitting and request.POST.get("base_blob") != blob:
            raise ProposalError("Metadata changed while you were editing. Reload before submitting.")
        form, groups, changes = make_benchmark_editor(entry, request.POST if submitting else None)
        if submitting:
            changed = changes()
            if changed:
                updated, paths = changed
                candidate = deepcopy(document)
                candidate["benchmarks"][key] = updated
                try:
                    validate(candidate, domain)
                    if protected_changes(entry, updated, BENCHMARK):
                        raise MetadataError(
                            "This proposal changes protected metadata or its source classification."
                        )
                    after = replace_entry(content, key, candidate, domain)
                    check_file(config, domain, path, content, after)
                except MetadataError as exc:
                    form.add_error(None, str(exc))
                else:
                    return store_draft(request, {
                        "kind": "benchmark",
                        "domain": domain,
                        "benchmark_id": id,
                        "identifier": key,
                        "path": path,
                        "initial": False,
                        "base_blob": blob,
                        "base_document_hash": None,
                        "legacy_conversion_models": 0,
                        "before": content,
                        "after": after,
                        "reason": form.cleaned_data["reason"],
                        "paths": paths,
                        "changes": describe_benchmark_changes(entry, updated, paths),
                    })
        return render(request, "benchmarks/metadata_editor.html", {
            **subject,
            "form": form,
            "groups": groups,
            "base_blob": blob,
            "base_document_hash": "",
            "adding": False,
            "edit_url": request.path + ("?" + urlencode({"folder": folder}) if publication is None else ""),
            **benchmark_sections(form, entry["common"]["benchmark_type"]),
        })
    except (ProposalError, MetadataError) as exc:
        if choosing and location_form is not None:
            location_form.add_error(None, str(exc))
            return _destination(request, location_form, identifier, config, status=409)
        return render(request, "benchmarks/metadata_editor.html",
                      {**subject, "error": str(exc)}, status=409)


def _pr_file(github, config, domain, number, pr, identifier):
    """The one benchmark file of a PR that holds ``identifier``, at the PR head."""
    from brainscore_core.metadata import load
    from benchmarks.benchmark_metadata.proposal import entry_key

    candidates = []
    for item in github.pages(f"/repos/{config['repository']}/pulls/{number}/files"):
        if (not allowed_path(config, item["filename"], BENCHMARK.root_key)
                or item["status"] in {"removed", "renamed"}):
            continue
        content, _ = github.file(config["repository"], item["filename"], pr["head"]["sha"])
        document = load(content, domain)
        if "benchmarks" in document and entry_key(document, identifier):
            candidates.append(item["filename"])
    if len(candidates) != 1:
        raise ProposalError("This PR must contain one metadata file for the selected benchmark.")
    return candidates[0]


@never_cache
@require_GET
def preview(request, domain, id, number):
    benchmark, identifier, publication, config = lookup(domain, id)
    refused = older_version(request, benchmark, "benchmark-metadata-preview", number=number)
    if refused is not None:
        return refused
    from brainscore_core.metadata import MetadataError, load
    from brainscore_core.metadata.benchmarks import to_tables
    import yaml
    from benchmarks.benchmark_metadata.card import build_card
    from benchmarks.benchmark_metadata.proposal import entry_key
    from benchmarks.model_metadata.policy import protected_changes
    from benchmarks.model_metadata.proposal_source import optional_file
    from benchmarks.model_metadata.repository import SCHEMA_VERSION

    limited = preview_limit(request)
    if limited is not None:
        return limited
    context = {"benchmark": benchmark, "identifier": identifier}
    github = None
    try:
        github = GitHub.reader(config)
        pr = github.cached_request(f"/repos/{config['repository']}/pulls/{number}")
        if (pr["base"]["repo"]["full_name"] != config["repository"]
                or pr["base"]["ref"] != config["branch"]):
            raise ProposalError("This PR does not target the benchmark repository.")
        path = (publication.path if publication is not None
                else _pr_file(github, config, domain, number, pr, identifier))
        content, _ = github.file(config["repository"], path, pr["head"]["sha"])
        document = load(content, domain)
        key = entry_key(document, identifier) if "benchmarks" in document else None
        if key is None:
            raise ProposalError("This PR removes the selected benchmark.")
        entry = document["benchmarks"][key]
        if publication is not None:
            previous = publication.document
        else:
            current, blob = optional_file(github, config["repository"], path, config["branch"])
            base = load(current, domain) if blob is not None else {"benchmarks": {}}
            base_key = entry_key(base, identifier) if "benchmarks" in base else None
            previous = base["benchmarks"][base_key] if base_key else None
        row = next(row for row in to_tables(document)["benchmarks"] if row["identifier"] == key)
        record = SimpleNamespace(**row)
        schema_yaml = yaml.safe_dump(
            {"schema_version": SCHEMA_VERSION, "domain": domain, "benchmarks": {key: entry}},
            sort_keys=False, allow_unicode=True, width=72)
        context.update({
            "benchmark_card": {
                "state": "card" if row["has_card"] else "minimum",
                "card": build_card(record, benchmark.version) if row["has_card"] else None,
                "record": record,
                "schema": {"schema_version": SCHEMA_VERSION, "schema_yaml": schema_yaml,
                           "publication": None},
            },
            "number": number,
            "revision": pr["head"]["sha"],
            "pr_url": f"https://github.com/{config['repository']}/pull/{number}",
            "protected": (protected_changes(previous, entry, BENCHMARK)
                          if previous is not None else []),
        })
        return render(request, "benchmarks/benchmark_metadata_preview.html", context)
    except (ProposalError, MetadataError) as exc:
        return render(request, "benchmarks/benchmark_metadata_preview.html",
                      dict(context, error=str(exc)), status=409)
    finally:
        if github is not None:
            github.session.close()
