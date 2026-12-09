"""Benchmark metadata publication, synchronization and cron (job W1).

Design: infrastructure ``web/metadata/benchmarks/design.md``, sections 5.2,
5.3, 6.1 to 6.3 and row W1 of 10.1. GitHub is a fake; nothing calls the API.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from benchmarks.model_metadata.github import ProposalError, metadata_available
from benchmarks.model_metadata.kinds import BENCHMARK, MODEL

REGISTRY = {
    "vision": {
        "repository": "brain-score/vision",
        "branch": "master",
        "model_root": "brainscore_vision/models",
        "benchmark_root": "brainscore_vision/benchmarks",
    }
}
# The tests can run on a shared database that already holds real rows (Jenkins
# uses web_tests): each identifier, alias and path is owned by these tests, and
# each assertion reads only these rows or a difference of a count.
FOLDER = "brainscore_vision/benchmarks/metadata_test_example"
OTHER_FOLDER = "brainscore_vision/benchmarks/metadata_test_other"
PATH = FOLDER + "/metadata.yaml"
LEGACY = FOLDER + "/metadata.yml"
INIT = FOLDER + "/__init__.py"
CARD = "MetadataTest.Example.IT-pls"
MINIMUM = "MetadataTest.Example.V1-minimum"
RENAMED = "MetadataTest.Renamed.IT-pls"
OTHER = "MetadataTest.Other.IT-pls"
ALIAS = "MetadataTest.Example.IT.public-pls"
IDENTIFIERS = (CARD, MINIMUM, RENAMED, OTHER, ALIAS)
BASE, HEAD, MERGE = "d" * 40, "e" * 40, "a" * 40


def card_entry(dataset="Example2020"):
    return {
        "common": {
            "dataset": dataset,
            "benchmark_type": "neural",
            "benchmark_version": 2,
            "summary": "Neural recordings of an example.",
            "data_public": "no",
            "data_access": {
                "recorded_data": "private",
                "stimulus_set": "not_stated",
                "brainscore_copy": "private",
            },
            "overall_confidence": "high",
        },
        "subjects": {"species": "macaque", "number_of_subjects": 2},
        "recording": {
            "brain_region": "it",
            "number_of_neurons_or_sites": 168,
            "number_of_neurons_or_sites_unit": "units",
        },
        "sources": {
            "dataset_paper": {"kind": "paper", "url": "https://doi.org/10.1/x"},
        },
        "assertions": [
            {"path": "/common", "status": "verified", "sources": ["dataset_paper"]},
            {"path": "/subjects", "status": "probable", "sources": ["dataset_paper"]},
            {"path": "/recording", "status": "probable", "sources": ["dataset_paper"]},
        ],
    }


def minimum_entry():
    return {
        "common": {
            "dataset": "Example2002",
            "benchmark_type": "neural",
            "data_public": "yes",
            "data_access": {
                "recorded_data": "not_stated",
                "stimulus_set": "not_stated",
                "brainscore_copy": "not_stated",
            },
            "stimulus_count": 1152,
        },
        "recording": {"brain_region": "v1"},
        "sources": {
            "plugin_metadata": {"kind": "unreviewed", "citation": "Existing plugin metadata."}
        },
        "assertions": [
            {"path": "/common", "status": "probable", "sources": ["plugin_metadata"]},
            {"path": "/recording", "status": "probable", "sources": ["plugin_metadata"]},
        ],
    }


def document(*identifiers, **entries):
    benchmarks = {identifier: card_entry() for identifier in identifiers}
    benchmarks.update(entries)
    return {"schema_version": "2.0", "domain": "vision", "benchmarks": benchmarks}


def registration(*identifiers):
    return "".join(
        f"benchmark_registry['{identifier}'] = lambda: None\n" for identifier in identifiers
    )


class FakeGitHub:
    """Contents by (path, ref); ``master`` is the current branch head."""

    def __init__(self, head, base=None, files=None, registered=(CARD, MINIMUM),
                 number=10, merge=MERGE, blob="new", current=None):
        from brainscore_core.metadata import dump

        status = "added" if base is None else "modified"
        self.files = files or [{"filename": PATH, "status": status}]
        content = dump(head) if isinstance(head, dict) else head
        self.contents = {
            (PATH, merge): (content, blob),
            (PATH, HEAD): (content, blob),
            (PATH, "master"): (content, current or blob),
        }
        if base is not None:
            old = dump(base) if isinstance(base, dict) else base
            for item in self.files:
                for path in (item["filename"], item.get("previous_filename")):
                    if path:
                        self.contents[(path, BASE)] = (old, "old")
        if registered is not None:
            self.contents[(INIT, merge)] = (registration(*registered), "init")
        self.pr = {
            "number": number,
            "merged": True,
            "merged_by": {"login": "merger"},
            "head": {"sha": HEAD},
            "base": {"ref": "master", "sha": BASE, "repo": {"full_name": "brain-score/vision"}},
            "merge_commit_sha": merge,
        }
        self.reads = []

    def request(self, *args, **kwargs):
        return self.pr

    def pages(self, *args, **kwargs):
        return self.files

    def file(self, repository, path, ref):
        self.reads.append((path, ref))
        if (path, ref) not in self.contents:
            raise ProposalError("GitHub rejected GET (HTTP 404).", 404)
        return self.contents[(path, ref)]


class Own:
    """A table seen through the rows of these tests: ``Own(...).objects``."""

    def __init__(self, model, **scope):
        self.model, self.scope = model, scope

    @property
    def objects(self):
        return self.model.objects.filter(**self.scope)


@skipUnless(metadata_available(), "Install core with metadata support")
@override_settings(MODEL_METADATA_REPOSITORIES=REGISTRY)
class BenchmarkPublicationTests(TestCase):
    def publish(self, github, **kwargs):
        from benchmarks.model_metadata.publishing import publish_pull_request

        return publish_pull_request("vision", github.pr["number"], github, kind=BENCHMARK, **kwargs)

    def models(self):
        """The three tables, seen through the rows of these tests only."""
        from benchmarks.models import (
            BenchmarkMetadataPublication, BenchmarkMetadataRecord, BenchmarkMetadataRevision,
        )
        return (
            Own(BenchmarkMetadataRecord, domain="vision", identifier__in=IDENTIFIERS),
            Own(BenchmarkMetadataPublication, domain="vision", identifier__in=IDENTIFIERS),
            Own(BenchmarkMetadataRevision, publication__domain="vision",
                publication__identifier__in=IDENTIFIERS),
        )

    def bind(self, path, removed=False):
        """Bind CARD to a publication of another file, as an earlier PR did."""
        _, Publication, _ = self.models()
        removed_at = datetime(2026, 12, 1, tzinfo=timezone.utc) if removed else None
        return Publication.model.objects.create(
            domain="vision", identifier=CARD, repository="brain-score/vision", path=path,
            commit_sha="f" * 40, blob_sha="x", pull_request=1, document={},
            removed_at=removed_at)

    def test_publish_writes_typed_columns_fields_publication_and_revision(self):
        Record, Publication, Revision = self.models()
        result = self.publish(FakeGitHub(document(CARD), base=document(CARD, MINIMUM)))
        # The base had a second key; a key set change is allowed for benchmarks.
        self.assertEqual(result, [{"path": PATH, "status": "published", "benchmarks": 1}])
        record = Record.objects.get()
        self.assertEqual(
            (record.domain, record.identifier, record.template, record.dataset,
             record.card_version, record.summary, record.overall_confidence, record.has_card,
             record.data_public, record.recorded_data_access, record.stimulus_access,
             record.brainscore_access, record.species, record.brain_region, record.tasks,
             record.stimulus_count, record.recording_sites, record.score_identifier),
            ("vision", CARD, "neural", "Example2020", 2, "Neural recordings of an example.",
             "high", True, "no", "private", "not_stated", "private", "macaque", "it", [],
             None, "168 units", None),
        )
        self.assertEqual(record.fields["/common/dataset"]["status"], "verified")
        self.assertEqual(record.fields["/common/data_public"]["access_status"], "verified")
        self.assertEqual(record.fields["/subjects/species"]["sources"][0]["name"], "dataset_paper")
        publication = Publication.objects.get()
        self.assertEqual(
            (publication.identifier, publication.path, publication.commit_sha,
             publication.blob_sha, publication.pull_request, publication.removed_at),
            (CARD, PATH, MERGE, "new", 10, None),
        )
        self.assertEqual(publication.document["common"]["dataset"], "Example2020")
        revision = Revision.objects.get()
        self.assertEqual((revision.commit_sha, revision.merged_by), (MERGE, "merger"))

    def test_minimum_record_gives_a_row_with_no_card(self):
        Record, _, _ = self.models()
        self.publish(FakeGitHub(document(**{MINIMUM: minimum_entry()})))
        record = Record.objects.get()
        self.assertFalse(record.has_card)
        self.assertEqual((record.summary, record.card_version, record.overall_confidence,
                          record.tasks, record.stimulus_count, record.brain_region,
                          record.data_public),
                         ("", None, None, [], 1152, "v1", "yes"))

    def test_no_deferral_and_no_benchmark_type_row_is_needed(self):
        from benchmarks.models import BenchmarkType

        Record, _, _ = self.models()
        # The database can hold real BenchmarkType rows: the rule is that the
        # publisher needs none for its identifier and makes none.
        own_type = BenchmarkType.objects.filter(identifier__iexact=CARD)
        self.assertFalse(own_type.exists())
        count = BenchmarkType.objects.count()
        result = self.publish(FakeGitHub(document(CARD)))
        self.assertEqual(result[0]["status"], "published")
        self.assertNotIn("deferred_models", result[0])
        self.assertTrue(Record.objects.exists())
        self.assertFalse(own_type.exists())
        self.assertEqual(BenchmarkType.objects.count(), count)

    def test_unchanged_document_writes_nothing(self):
        _, _, Revision = self.models()
        self.publish(FakeGitHub(document(CARD)))
        github = FakeGitHub(document(CARD), base=document(CARD), number=11, merge="b" * 40)
        self.assertEqual(self.publish(github), [{"path": PATH, "status": "unchanged"}])
        self.assertEqual(Revision.objects.count(), 1)

    def test_superseded_file_writes_nothing(self):
        Record, Publication, _ = self.models()
        result = self.publish(FakeGitHub(document(CARD), current="later"))
        self.assertEqual(result, [{"path": PATH, "status": "superseded"}])
        self.assertFalse(Record.objects.exists())
        self.assertFalse(Publication.objects.exists())

    def test_removed_key_loses_its_record_and_keeps_its_history(self):
        Record, Publication, Revision = self.models()
        self.publish(FakeGitHub(document(CARD, **{MINIMUM: minimum_entry()})))
        result = self.publish(FakeGitHub(document(CARD), base=document(CARD, **{MINIMUM: minimum_entry()}),
                                         number=11, merge="b" * 40, blob="two"))
        self.assertEqual(result, [{"path": PATH, "status": "published", "benchmarks": 1,
                                   "removed": [MINIMUM]}])
        self.assertEqual(list(Record.objects.values_list("identifier", flat=True)), [CARD])
        removed = Publication.objects.get(identifier=MINIMUM)
        self.assertIsNotNone(removed.removed_at)
        history = list(removed.revisions.order_by("id").values_list("commit_sha", "document"))
        self.assertEqual(history[0][0], MERGE)
        self.assertEqual(history[1], ("b" * 40, None))
        self.assertIsNone(Publication.objects.get(identifier=CARD).removed_at)
        self.assertEqual(Revision.objects.count(), 4)

    def test_renamed_key_keeps_its_score_identifier(self):
        Record, Publication, _ = self.models()
        old = card_entry()
        old["score_identifier"] = ALIAS
        self.publish(FakeGitHub(document(**{CARD: old}), registered=(CARD, RENAMED)))
        renamed = document(**{RENAMED: deepcopy(old)})
        result = self.publish(FakeGitHub(renamed, base=document(**{CARD: old}), number=11,
                                         merge="b" * 40, blob="two",
                                         registered=(CARD, RENAMED)))
        self.assertEqual(result[0]["removed"], [CARD])
        record = Record.objects.get()
        self.assertEqual((record.identifier, record.score_identifier),
                         (RENAMED, ALIAS))
        self.assertIsNotNone(Publication.objects.get(identifier=CARD).removed_at)

    def test_removed_publication_gets_no_new_revision_on_a_later_change(self):
        # Only active publications of a file are compared (design 5.3).
        _, Publication, _ = self.models()
        both = document(CARD, **{MINIMUM: minimum_entry()})
        self.publish(FakeGitHub(both))
        self.publish(FakeGitHub(document(CARD), base=both, number=11, merge="b" * 40, blob="two"))
        changed = document(CARD)
        changed["benchmarks"][CARD]["common"]["summary"] = "Changed."
        result = self.publish(FakeGitHub(changed, base=document(CARD), number=12,
                                         merge="c" * 40, blob="three"))
        self.assertNotIn("removed", result[0])
        removed = Publication.objects.get(identifier=MINIMUM)
        self.assertEqual(removed.revisions.count(), 2)
        self.assertEqual(removed.commit_sha, MERGE)
        self.assertEqual(Publication.objects.get(identifier=CARD).revisions.count(), 3)

    def test_key_added_again_reuses_its_publication(self):
        Record, Publication, Revision = self.models()
        both = document(CARD, **{MINIMUM: minimum_entry()})
        self.publish(FakeGitHub(both))
        first = Publication.objects.get(identifier=MINIMUM).pk
        self.publish(FakeGitHub(document(CARD), base=both, number=11, merge="b" * 40, blob="two"))
        result = self.publish(FakeGitHub(both, base=document(CARD), number=12, merge="c" * 40,
                                         blob="three"))
        self.assertEqual(result[0]["status"], "published")
        publication = Publication.objects.get(identifier=MINIMUM)
        self.assertEqual(publication.pk, first)
        self.assertIsNone(publication.removed_at)
        self.assertEqual(publication.commit_sha, "c" * 40)
        self.assertEqual(Record.objects.count(), 2)
        self.assertEqual(publication.revisions.count(), 3)

    def test_unregistered_new_identifier_is_rejected(self):
        Record, _, _ = self.models()
        with self.assertRaisesRegex(ProposalError, "benchmark_registry"):
            self.publish(FakeGitHub(document(CARD), registered=("Other",)))
        with self.assertRaisesRegex(ProposalError, "benchmark_registry"):
            self.publish(FakeGitHub(document(CARD), registered=None))
        self.assertFalse(Record.objects.exists())

    def test_published_identifier_needs_no_new_registration_check(self):
        self.publish(FakeGitHub(document(CARD)))
        changed = document(CARD)
        changed["benchmarks"][CARD]["common"]["summary"] = "Changed."
        github = FakeGitHub(changed, base=document(CARD), number=11, merge="b" * 40, blob="two",
                            registered=None)
        self.assertEqual(self.publish(github)[0]["status"], "published")
        self.assertNotIn((INIT, "b" * 40), github.reads)

    def test_identifier_bound_to_another_file_is_rejected(self):
        self.bind(FOLDER + "2/metadata.yaml")
        with self.assertRaisesRegex(ProposalError, "already bound"):
            self.publish(FakeGitHub(document(CARD)))

    def test_removed_publication_of_another_file_binds_again(self):
        Record, Publication, _ = self.models()
        self.bind(FOLDER + "2/metadata.yaml", removed=True)
        self.assertEqual(self.publish(FakeGitHub(document(CARD)))[0]["status"], "published")
        publication = Publication.objects.get()
        self.assertEqual((publication.path, publication.removed_at), (PATH, None))
        self.assertTrue(Record.objects.exists())

    def test_deleted_legacy_file_is_skipped(self):
        _, Publication, _ = self.models()
        github = FakeGitHub(document(CARD), base="identifier: legacy\n",
                            files=[{"filename": LEGACY, "status": "removed"}])
        self.assertEqual(self.publish(github), [])
        self.assertFalse(Publication.objects.exists())

    def test_legacy_file_renamed_to_v2_publishes_the_new_path(self):
        Record, _, _ = self.models()
        github = FakeGitHub(document(CARD), base="identifier: legacy\n",
                            files=[{"filename": PATH, "previous_filename": LEGACY,
                                    "status": "renamed"}])
        self.assertEqual(self.publish(github)[0]["status"], "published")
        self.assertTrue(Record.objects.exists())
        # A renamed legacy file is published as an added file: no read of the old v2 state.
        self.assertNotIn((PATH, BASE), github.reads)

    def test_deleted_v2_file_is_rejected(self):
        github = FakeGitHub(document(CARD), base=document(CARD),
                            files=[{"filename": PATH, "status": "removed"}])
        with self.assertRaisesRegex(ProposalError, "removal/rename"):
            self.publish(github)

    def test_deleted_legacy_file_with_a_publication_row_is_rejected(self):
        self.bind(LEGACY, removed=True)
        github = FakeGitHub(document(CARD), base="identifier: legacy\n",
                            files=[{"filename": LEGACY, "status": "removed"}])
        with self.assertRaisesRegex(ProposalError, "removal/rename"):
            self.publish(github)

    def test_v2_file_cannot_be_downgraded(self):
        github = FakeGitHub("identifier: legacy\n", base=document(CARD))
        with self.assertRaisesRegex(ProposalError, "downgraded"):
            self.publish(github)

    def test_model_document_below_the_benchmark_root_is_rejected(self):
        from benchmarks.tests.test_metadata_edit import document as model_document

        model = model_document()
        with self.assertRaisesRegex(ProposalError, "document kind"):
            self.publish(FakeGitHub(model))

    def test_score_identifier_is_stored(self):
        Record, _, _ = self.models()
        entry = card_entry()
        entry["score_identifier"] = ALIAS
        self.publish(FakeGitHub(document(**{CARD: entry})))
        self.assertEqual(Record.objects.get().score_identifier, ALIAS)

    def test_score_identifier_of_another_file_is_a_clear_error(self):
        Record, Publication, _ = self.models()
        Record.model.objects.create(domain="vision", identifier=OTHER,
                                    score_identifier=ALIAS, template="neural",
                                    dataset="Other", has_card=True, fields={})
        entry = card_entry()
        entry["score_identifier"] = ALIAS
        message = f"{re.escape(ALIAS)} of {re.escape(CARD)} .* {re.escape(OTHER)}"
        with self.assertRaisesRegex(ProposalError, message):
            self.publish(FakeGitHub(document(**{CARD: entry})))
        self.assertEqual(Record.objects.count(), 1)
        self.assertFalse(Publication.objects.exists())
        # An identifier of another file that equals the alias is the same collision.
        Record.objects.filter(identifier=OTHER).update(identifier=ALIAS, score_identifier=None)
        with self.assertRaisesRegex(ProposalError, re.escape(ALIAS)):
            self.publish(FakeGitHub(document(**{CARD: entry})))

    def move_between_files(self, order):
        """Publish CARD and MINIMUM in file X, then move MINIMUM to file Y in one PR."""
        from brainscore_core.metadata import dump

        Record, Publication, _ = self.models()
        both = document(CARD, **{MINIMUM: minimum_entry()})
        self.publish(FakeGitHub(both))
        other = OTHER_FOLDER + "/metadata.yaml"
        files = {PATH: {"filename": PATH, "status": "modified"},
                 other: {"filename": other, "status": "added"}}
        github = FakeGitHub(document(CARD), base=both, number=11, merge="b" * 40, blob="two",
                            files=[files[path] for path in (PATH, other)[::order]])
        moved = dump(document(**{MINIMUM: minimum_entry()}))
        github.contents.update({
            (other, "b" * 40): (moved, "y"), (other, HEAD): (moved, "y"),
            (other, "master"): (moved, "y"),
            (OTHER_FOLDER + "/__init__.py", "b" * 40): (registration(MINIMUM), "init"),
        })
        result = self.publish(github)
        self.assertEqual(sorted(item["status"] for item in result), ["published", "published"])
        publication = Publication.objects.get(identifier=MINIMUM)
        self.assertEqual((publication.path, publication.removed_at), (other, None))
        # One revision per commit: the move revision holds the new document.
        history = list(publication.revisions.order_by("id").values_list("commit_sha", "document"))
        self.assertEqual([sha for sha, _ in history], [MERGE, "b" * 40])
        self.assertEqual(history[1][1]["common"]["dataset"], "Example2002")
        self.assertEqual(Record.objects.count(), 2)

    def test_move_between_files_in_one_pr_left_file_first(self):
        self.move_between_files(1)

    def test_move_between_files_in_one_pr_new_file_first(self):
        self.move_between_files(-1)

    def test_identifier_bound_to_a_file_outside_the_pr_is_still_rejected(self):
        self.bind(FOLDER + "2/metadata.yaml")
        github = FakeGitHub(document(CARD), files=[{"filename": PATH, "status": "added"},
                                                   {"filename": FOLDER + "2/notes.txt",
                                                    "status": "modified"}])
        with self.assertRaisesRegex(ProposalError, "already bound"):
            self.publish(github)

    def test_model_publisher_ignores_benchmark_files(self):
        from benchmarks.model_metadata.publishing import publish_pull_request
        from benchmarks.models import ModelMetadataPublication

        count = ModelMetadataPublication.objects.count()
        result = publish_pull_request("vision", 10, FakeGitHub(document(CARD)))
        self.assertEqual(result, [])
        self.assertEqual(ModelMetadataPublication.objects.count(), count)
        self.assertFalse(ModelMetadataPublication.objects.filter(path__startswith=FOLDER).exists())

    def test_missing_benchmark_root_is_a_configuration_error(self):
        registry = {"vision": {key: value for key, value in REGISTRY["vision"].items()
                               if key != "benchmark_root"}}
        with override_settings(MODEL_METADATA_REPOSITORIES=registry), \
                self.assertRaisesRegex(ProposalError, "benchmark_root"):
            self.publish(FakeGitHub(document(CARD)))

    def test_command_refreshes_the_benchmark_view_and_the_cache(self):
        Record, _, _ = self.models()
        github = FakeGitHub(document(CARD))
        output = StringIO()
        executed = []
        real_cursor = connection.cursor

        def cursor():
            wrapped = real_cursor()
            execute = wrapped.execute

            def record(sql, params=None):
                executed.append(sql)
                if sql.startswith("REFRESH MATERIALIZED VIEW"):
                    # Do not refresh (and lock) a real view of a shared database.
                    return None
                return execute(sql, params)
            wrapped.execute = record
            return wrapped

        with patch.dict(os.environ, {"METADATA_PUBLISH_GITHUB_TOKEN": "test-token"}), \
                patch("benchmarks.management.commands.publish_model_metadata_pr.GitHub",
                      return_value=github), \
                patch("benchmarks.utils.invalidate_domain_cache",
                      return_value={"status": "success"}) as refresh, \
                patch.object(connection, "cursor", side_effect=cursor):
            call_command("publish_benchmark_metadata_pr", domain="vision", pr=10,
                         format="json", stdout=output)
        self.assertEqual(json.loads(output.getvalue())[0]["status"], "published")
        self.assertIn("REFRESH MATERIALIZED VIEW mv_final_benchmark_context", executed)
        self.assertNotIn("REFRESH MATERIALIZED VIEW mv_final_model_context", executed)
        refresh.assert_called_once_with("vision")
        self.assertTrue(Record.objects.exists())


class State:
    def __init__(self):
        self.values = {}

    def read(self, domain):
        return deepcopy(self.values.get(domain, {}))

    def save(self, domain, value):
        self.values[domain] = deepcopy(value)


NOW = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
START = NOW - timedelta(hours=1)


def pull(number=10):
    return {"number": number, "merge_commit_sha": str(number),
            "merged_at": (NOW - timedelta(minutes=2)).isoformat(),
            "updated_at": (NOW - timedelta(minutes=1)).isoformat(),
            "base": {"ref": "master", "repo": {"full_name": "brain-score/vision"}}}


class BenchmarkSynchronizationTests(SimpleTestCase):
    def sync(self, files, kind):
        from benchmarks.model_metadata.synchronization import sync_domain

        api = Mock()
        api.request.return_value = [pull()]
        api.pages.return_value = files
        publish = Mock(return_value=[])
        report = sync_domain("vision", REGISTRY["vision"], api, State(), START, NOW, publish,
                             kind=kind)
        return report, publish

    def test_each_kind_reads_only_its_own_root(self):
        benchmark = [{"filename": PATH, "status": "modified"}]
        model = [{"filename": "brainscore_vision/models/example/metadata.yaml",
                  "status": "modified"}]
        report, publish = self.sync(benchmark, BENCHMARK)
        self.assertEqual(report["processed_prs"], [10])
        report, publish = self.sync(model, BENCHMARK)
        self.assertEqual(report["processed_prs"], [])
        publish.assert_not_called()
        report, _ = self.sync(benchmark, MODEL)
        self.assertEqual(report["processed_prs"], [])
        report, _ = self.sync(benchmark + model, MODEL)
        self.assertEqual(report["processed_prs"], [10])

    def test_deleted_legacy_file_is_a_candidate(self):
        report, publish = self.sync([{"filename": LEGACY, "status": "removed"}], BENCHMARK)
        self.assertEqual(report["processed_prs"], [10])

    def test_the_two_kinds_have_their_own_state_keys_and_locks(self):
        from benchmarks.model_metadata.synchronization import RedisState

        backend = Mock()
        backend.make_key.side_effect = lambda key: "prefix:" + key
        self.assertEqual(RedisState(backend).key, "prefix:metadata-synchronization-v1")
        self.assertEqual(RedisState(backend, BENCHMARK.state_key).key,
                         "prefix:benchmark-metadata-synchronization-v1")
        self.assertEqual(
            {MODEL.sync_lock_id, MODEL.publish_lock_id, BENCHMARK.sync_lock_id,
             BENCHMARK.publish_lock_id},
            {67256021, 67256020, 67256023, 67256022},
        )

    def test_website_settings_default_to_off_and_name_the_benchmark_roots(self):
        # The tests run with web.metadata_test_settings; read the website settings file.
        source = (Path(settings.BASE_DIR) / "web" / "settings.py").read_text()
        self.assertIn("BENCHMARK_METADATA_SYNC_ENABLED = "
                      "os.getenv('BENCHMARK_METADATA_SYNC_ENABLED', '0') == '1'", source)
        self.assertIn("BENCHMARK_METADATA_SYNC_START_AT = "
                      "os.getenv('BENCHMARK_METADATA_SYNC_START_AT', '')", source)
        self.assertIn("'benchmark_root': 'brainscore_vision/benchmarks'", source)
        self.assertIn("'benchmark_root': 'brainscore_language/benchmarks'", source)


SYNC = "benchmarks.management.commands.sync_model_metadata"


class BenchmarkSyncCommandTests(TestCase):
    def command_settings(self, **changes):
        values = dict(MODEL_METADATA_SYNC_ENABLED=False,
                      BENCHMARK_METADATA_SYNC_ENABLED=True,
                      BENCHMARK_METADATA_SYNC_START_AT="2026-12-01T00:00:00Z",
                      MODEL_METADATA_SYNC_START_AT="",
                      MODEL_METADATA_SYNC_EXPECTED_DATABASE=connection.settings_dict["NAME"],
                      MODEL_METADATA_REPOSITORIES=REGISTRY)
        values.update(changes)
        return override_settings(**values)

    def run_sync(self, command="sync_benchmark_metadata", discovery=None):
        state = State()
        discovery = discovery or Mock(request=Mock(return_value=[]))
        with patch(f"{SYNC}.caches", {"redis": Mock()}), \
                patch(f"{SYNC}.RedisState", return_value=state) as redis, \
                patch(f"{SYNC}.GitHub.reader") as reader, \
                patch(f"{SYNC}.report_run") as metric:
            reader.return_value.__enter__.return_value = discovery
            output = StringIO()
            call_command(command, stdout=output)
        return state, redis, metric, reader, output.getvalue()

    def test_benchmark_switch_is_independent_of_the_model_switch(self):
        with self.command_settings():
            state, redis, metric, _, _ = self.run_sync()
        self.assertTrue(state.read("vision").get("cursor"))
        self.assertEqual(redis.call_args.args[1], "benchmark-metadata-synchronization-v1")
        metric.assert_called_once_with(True, "BenchmarkRunSuccessful")
        with self.command_settings(BENCHMARK_METADATA_SYNC_ENABLED=False,
                                   MODEL_METADATA_SYNC_ENABLED=True):
            _, _, metric, reader, output = self.run_sync()
        self.assertIn("disabled", output)
        reader.assert_not_called()
        metric.assert_not_called()

    def test_model_command_ignores_the_benchmark_switch(self):
        with self.command_settings(MODEL_METADATA_SYNC_START_AT="2026-12-01T00:00:00Z"):
            _, _, metric, reader, output = self.run_sync("sync_model_metadata")
        self.assertIn("disabled", output)
        reader.assert_not_called()
        with self.command_settings(MODEL_METADATA_SYNC_ENABLED=True,
                                   MODEL_METADATA_SYNC_START_AT="2026-12-01T00:00:00Z",
                                   BENCHMARK_METADATA_SYNC_ENABLED=False):
            _, redis, metric, _, _ = self.run_sync("sync_model_metadata")
        self.assertEqual(redis.call_args.args[1], "metadata-synchronization-v1")
        metric.assert_called_once_with(True)

    def test_benchmark_failure_reports_its_own_metric(self):
        from django.core.management.base import CommandError

        broken = Mock(request=Mock(side_effect=ProposalError("GitHub is unavailable.")))
        with self.command_settings(), patch(f"{SYNC}.caches", {"redis": Mock()}), \
                patch(f"{SYNC}.RedisState", return_value=State()), \
                patch(f"{SYNC}.GitHub.reader") as reader, \
                patch(f"{SYNC}.report_run") as metric, self.assertRaises(CommandError):
            reader.return_value.__enter__.return_value = broken
            call_command("sync_benchmark_metadata", stdout=StringIO())
        metric.assert_called_once_with(False, "BenchmarkRunSuccessful")

    def test_benchmark_worker_lock_is_its_own(self):
        from benchmarks.management.commands.sync_benchmark_metadata import LOCK_ID

        peer = connection.copy()
        try:
            with peer.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(%s)", [MODEL.sync_lock_id])
            with self.command_settings():
                state, _, metric, _, _ = self.run_sync()
            self.assertTrue(state.read("vision").get("cursor"))
            with peer.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [MODEL.sync_lock_id])
                cursor.execute("SELECT pg_advisory_lock(%s)", [LOCK_ID])
            with self.command_settings():
                _, _, metric, reader, output = self.run_sync()
            self.assertIn("Another metadata synchronization", output)
            reader.assert_not_called()
        finally:
            peer.close()

    def test_missing_benchmark_root_fails_the_domain(self):
        from django.core.management.base import CommandError

        registry = {"vision": {key: value for key, value in REGISTRY["vision"].items()
                               if key != "benchmark_root"}}
        with self.command_settings(MODEL_METADATA_REPOSITORIES=registry), \
                self.assertRaises(CommandError):
            self.run_sync()

    def test_benchmark_publish_runs_the_benchmark_command(self):
        from benchmarks.management.commands.sync_benchmark_metadata import Command

        github = SimpleNamespace(session=SimpleNamespace(headers={"Authorization": "Bearer t"}))
        with patch("benchmarks.management.commands.sync_model_metadata.call_command") as command:
            command.side_effect = lambda *args, **kwargs: kwargs["stdout"].write("[]")
            Command.publish("vision", 10, github)
        self.assertEqual(command.call_args.args[0], "publish_benchmark_metadata_pr")


@override_settings(MODEL_METADATA_SYNC_METRICS_ENABLED=True,
                   MODEL_METADATA_SYNC_METRICS_ENVIRONMENT="test-environment",
                   MODEL_METADATA_SYNC_METRICS_REGION="us-east-2")
class BenchmarkMonitoringTests(SimpleTestCase):
    def test_metric_names_and_dimensions(self):
        from benchmarks.model_metadata.monitoring import report_run

        with patch("benchmarks.model_metadata.monitoring.boto3.client") as client:
            report_run(True)
            report_run(False, "BenchmarkRunSuccessful")
        calls = [call.kwargs for call in client.return_value.put_metric_data.call_args_list]
        self.assertEqual([call["Namespace"] for call in calls],
                         ["BrainScore/MetadataSynchronization"] * 2)
        self.assertEqual([call["MetricData"][0]["MetricName"] for call in calls],
                         ["RunSuccessful", "BenchmarkRunSuccessful"])
        for call in calls:
            self.assertEqual(call["MetricData"][0]["Dimensions"],
                             [{"Name": "Environment", "Value": "test-environment"}])


CONFIG = Path(__file__).resolve().parents[2] / ".ebextensions" / "06_metadata_sync.config"


def sync_script():
    text = CONFIG.read_text()
    block = text.split("content: |\n", 1)[1].split("\n  /etc/cron.d/", 1)[0]
    return "\n".join(line[6:] for line in block.splitlines()) + "\n"


@skipUnless(shutil.which("bash"), "bash is required")
class CronScriptTests(SimpleTestCase):
    """The cron script with a fake ``get-config`` and a fake ``docker``."""

    def run_script(self, variables, failing=()):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            log = folder / "log"
            get_config = folder / "get-config"
            values = "\n".join(f"{key}) echo '{value}' ;;" for key, value in variables.items())
            get_config.write_text(
                "#!/bin/bash\n"
                f'case "$3" in\n{values}\n*) echo "no such key" >&2; exit 1 ;;\nesac\n'
            )
            docker = folder / "docker"
            fails = " ".join(failing)
            docker.write_text(
                "#!/bin/bash\n"
                'if [ "$1" = ps ]; then echo container1; exit 0; fi\n'
                f'echo "${{@: -1}}" >> "{log}"\n'
                f'for name in {fails}; do [ "${{@: -1}}" = "$name" ] && exit 3; done\n'
                "exit 0\n"
            )
            for path in (get_config, docker):
                path.chmod(path.stat().st_mode | stat.S_IEXEC)
            script = sync_script()
            self.assertIn("/opt/elasticbeanstalk/bin/get-config", script)
            script = script.replace("/opt/elasticbeanstalk/bin/get-config", str(get_config))
            script = re.sub(r"export PATH=.*", f'export PATH="{folder}:$PATH"', script)
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                    timeout=30)
            ran = log.read_text().split() if log.exists() else []
        return result.returncode, ran

    def test_model_switch_alone_runs_as_today_with_the_benchmark_variable_not_set(self):
        self.assertEqual(self.run_script({"MODEL_METADATA_SYNC_ENABLED": "1"}),
                         (0, ["sync_model_metadata"]))

    def test_benchmark_switch_alone(self):
        self.assertEqual(
            self.run_script({"MODEL_METADATA_SYNC_ENABLED": "0",
                             "BENCHMARK_METADATA_SYNC_ENABLED": "1"}),
            (0, ["sync_benchmark_metadata"]))

    def test_both_switches(self):
        self.assertEqual(
            self.run_script({"MODEL_METADATA_SYNC_ENABLED": "1",
                             "BENCHMARK_METADATA_SYNC_ENABLED": "1"}),
            (0, ["sync_model_metadata", "sync_benchmark_metadata"]))

    def test_no_switch_runs_nothing(self):
        self.assertEqual(self.run_script({"MODEL_METADATA_SYNC_ENABLED": "0",
                                          "BENCHMARK_METADATA_SYNC_ENABLED": "0"}), (0, []))
        self.assertEqual(self.run_script({"MODEL_METADATA_SYNC_ENABLED": "0"}), (0, []))
        self.assertEqual(self.run_script({"MODEL_METADATA_SYNC_ENABLED": "0",
                                          "BENCHMARK_METADATA_SYNC_ENABLED": ""}), (0, []))

    def test_model_failure_does_not_stop_the_benchmark_sync(self):
        self.assertEqual(
            self.run_script({"MODEL_METADATA_SYNC_ENABLED": "1",
                             "BENCHMARK_METADATA_SYNC_ENABLED": "1"},
                            failing=["sync_model_metadata"]),
            (1, ["sync_model_metadata", "sync_benchmark_metadata"]))

    def test_benchmark_failure_fails_the_run_after_the_model_sync(self):
        self.assertEqual(
            self.run_script({"MODEL_METADATA_SYNC_ENABLED": "1",
                             "BENCHMARK_METADATA_SYNC_ENABLED": "1"},
                            failing=["sync_benchmark_metadata"]),
            (1, ["sync_model_metadata", "sync_benchmark_metadata"]))

    def test_model_failure_alone_fails_the_run(self):
        self.assertEqual(
            self.run_script({"MODEL_METADATA_SYNC_ENABLED": "1"},
                            failing=["sync_model_metadata"]),
            (1, ["sync_model_metadata"]))
