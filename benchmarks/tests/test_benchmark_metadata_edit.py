"""The benchmark metadata editor: the model editor's workflow for a benchmark entry.

The real file ``fixtures/benchmark_metadata/freemanziemba2013.yaml`` (four benchmarks,
from the brain-score/vision v2 metadata) is the repository file. No test calls
GitHub: a fake repository answers the reads, and the App is mocked as in the model
editor tests. Nothing writes metadata rows except the test setup.

Jenkins runs these tests on the populated database ``web_tests`` (``ExistingDatabaseTestRunner``,
no test database), which already holds the real benchmark types, instances, records and
publications of the fixture files. The setup therefore reuses an existing benchmark type,
adds a new instance above its highest version, replaces the publication in place and makes
users with new e-mail addresses. ``TestCase`` rolls every change back.
"""

import copy
import difflib
import sys
import uuid
from pathlib import Path
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from benchmarks.model_metadata.github import GitHub, ProposalError, metadata_available
from benchmarks.models import (BenchmarkInstance, BenchmarkMetadataPublication, BenchmarkMetadataRecord,
                               BenchmarkType, User)

FIXTURE = Path(__file__).parent / "fixtures" / "benchmark_metadata" / "freemanziemba2013.yaml"
REGISTRY = {
    "vision": {
        "repository": "brain-score/vision",
        "branch": "master",
        "model_root": "brainscore_vision/models",
        "benchmark_root": "brainscore_vision/benchmarks",
    }
}
PATH = "brainscore_vision/benchmarks/freemanziemba2013/metadata.yaml"
EDITED = "FreemanZiemba2013.V2-pls"
ENABLED = dict(
    ROOT_URLCONF="benchmarks.urls",
    MODEL_METADATA_REPOSITORIES=REGISTRY,
    MODEL_METADATA_EDIT_ENABLED=True,
    BENCHMARK_METADATA_EDIT_ENABLED=True,
    METADATA_GITHUB_CLIENT_ID="client",
    METADATA_GITHUB_CLIENT_SECRET="secret",
    METADATA_GITHUB_APP_ID="1",
    METADATA_GITHUB_APP_PRIVATE_KEY="test-key",
    METADATA_GITHUB_CALLBACK_URL="http://testserver/metadata/github/callback/",
)


def content():
    return FIXTURE.read_text(encoding="utf-8")


def contributor():
    """A new active user; its e-mail address cannot collide with an existing user."""
    return User.objects._create_user(f"bench-edit-{uuid.uuid4().hex}@example.invalid", "test-password",
                                     is_active=True)


def latest_test_instance(identifier, ceiling=0.8):
    """A new instance above the highest version of the benchmark type; the type is reused if it exists."""
    from django.db.models import Max

    owner = User.objects.get_or_create(email="bench-edit-test@example.invalid")[0]
    kind = BenchmarkType.objects.get_or_create(
        identifier=identifier, defaults={"domain": "vision", "owner": owner, "visible": True})[0]
    highest = BenchmarkInstance.objects.filter(benchmark_type=kind).aggregate(Max("version"))["version__max"]
    return BenchmarkInstance.objects.create(benchmark_type=kind, version=(highest or 0) + 1, ceiling=ceiling)


def unpublish(identifier):
    """No live publication for ``identifier`` (real revisions protect the row, so it is marked removed)."""
    from django.utils import timezone

    BenchmarkMetadataPublication.objects.filter(domain__iexact="vision", identifier__iexact=identifier).update(
        removed_at=timezone.now())


def publish(identifier, path, document):
    """The publication of ``identifier`` names ``path`` of the target repository (an existing row is replaced)."""
    values = dict(repository="brain-score/vision", path=path, commit_sha="c" * 40, blob_sha="blob",
                  pull_request=1, document=document, removed_at=None)
    existing = BenchmarkMetadataPublication.objects.filter(domain__iexact="vision", identifier__iexact=identifier)
    if not existing.update(**values):
        BenchmarkMetadataPublication.objects.create(domain="vision", identifier=identifier, **values)


def field_index(path, template="neural"):
    from brainscore_core.metadata.benchmarks import PATH_SETS

    return PATH_SETS[template].index(path)


def entry_lines(text, key):
    """The line numbers (from 0) of the entry ``key`` in a canonical file."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  {key}:"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("  ") and not lines[i].startswith("   ")), len(lines))
    return range(start, end)


def changed_lines(before, after):
    """Line numbers of ``before`` that a diff to ``after`` replaces or deletes, or inserts after."""
    result = set()
    matcher = difflib.SequenceMatcher(a=before.splitlines(), b=after.splitlines(), autojunk=False)
    for tag, i1, i2, _, _ in matcher.get_opcodes():
        if tag == "insert":
            result.add(i1 - 1)
        elif tag != "equal":
            result.update(range(i1, i2))
    return result


def form_values(html):
    """The values a browser submits for the enabled fields of the editor form (stdlib parser)."""
    from html.parser import HTMLParser

    class Form(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.values, self.text, self.select, self.first = {}, None, None, None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            name = attrs.get("name")
            if tag == "input" and name and "disabled" not in attrs:
                self.values[name] = attrs.get("value", "")
            elif tag == "textarea" and name and "disabled" not in attrs:
                self.text = [name, ""]
            elif tag == "select":
                self.select, self.first = (name if "disabled" not in attrs else None), None
            elif tag == "option" and self.select:
                if self.first is None:
                    self.first = attrs.get("value", "")
                    self.values[self.select] = self.first
                if "selected" in attrs:
                    self.values[self.select] = attrs.get("value", "")

        def handle_data(self, data):
            if self.text is not None:
                self.text[1] += data

        def handle_endtag(self, tag):
            if tag == "textarea" and self.text is not None:
                self.values[self.text[0]] = self.text[1].removeprefix("\n")
                self.text = None
            elif tag == "select":
                self.select = None

    parser = Form()
    parser.feed(html)
    return parser.values


class FakeRepository:
    """GitHub reads of the target repository: path -> (content, blob); an open PR."""

    def __init__(self, files, pr=None, pr_files=(), head=None):
        self.files = files
        self.pr = pr
        self.pr_files = list(pr_files)
        self.head = head or {}
        self.session = Mock()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def file(self, repository, path, ref):
        if ref in self.head and path in self.head[ref]:
            return self.head[ref][path]
        if path not in self.files:
            raise ProposalError("Not found", 404)
        return self.files[path]

    def cached_request(self, path):
        return self.pr

    def pages(self, path):
        return self.pr_files


def pr_check(before, after, path=PATH, status="modified"):
    """Core ``review.check_benchmark_file`` (the PR check) on two file texts, without GitHub."""
    from brainscore_core.metadata import review
    from brainscore_core.metadata.contract import read_yaml

    pr = {"base": {"sha": "b" * 40, "repo": {"full_name": "brain-score/vision"}},
          "head": {"sha": "h" * 40, "repo": {"full_name": "contributor/vision"}}}

    def fake_content(repository, file_path, ref):
        return after if ref == "h" * 40 else before

    with patch.object(review, "content", side_effect=fake_content):
        return review.check_benchmark_file("brain-score/vision", pr, "vision", "brainscore_vision/benchmarks",
                                           {"filename": path, "status": status}, read_yaml)


@skipUnless(metadata_available(), "Install core with metadata support")
@override_settings(**ENABLED)
class BenchmarkEditorFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from brainscore_core.metadata import load
        from benchmarks.model_metadata.kinds import BENCHMARK
        from benchmarks.model_metadata.writer import write_tables

        cls.document = load(content(), "vision")
        write_tables(BENCHMARK.to_tables(cls.document), kind=BENCHMARK)
        cls.instance = latest_test_instance(EDITED)
        publish(EDITED, PATH, cls.document["benchmarks"][EDITED])

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = contributor()
        self.client.force_login(self.user)
        self.repository = FakeRepository({PATH: (content(), "blob")})
        reader = patch("benchmarks.views.benchmark_metadata_edit.GitHub.reader",
                       side_effect=lambda config: self.repository)
        reader.start()
        self.addCleanup(reader.stop)
        self.edit_url = f"/benchmark/vision/{self.instance.id}/metadata/edit/"

    def open_form(self, url=None):
        response = self.client.get(url or self.edit_url, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 200, response.content.decode())
        return response

    def submit(self, changes, url=None):
        values = form_values(self.open_form(url).content.decode())
        values.update(reason="The paper states the age.", source_url="https://example.org/age",
                      source_kind="other", **changes)
        return self.client.post(url or self.edit_url, values, HTTP_X_METADATA_MODAL="1")

    def test_benchmark_page_has_the_edit_entry_and_dialog(self):
        html = self.client.get(f"/benchmark/vision/{self.instance.id}").content.decode()
        self.assertIn("data-metadata-edit-open", html)
        self.assertIn("Propose an edit", html)
        self.assertIn(f'data-edit-url="{self.edit_url}" data-subject="benchmark"', html)
        self.assertIn("benchmarks/js/metadata-editor.js", html)
        self.assertIn(f"<p>{EDITED}</p>", html)

    def test_edit_review_and_draft_keep_every_other_entry(self):
        from brainscore_core.metadata import load

        self.assertEqual(self.client.get(self.edit_url).url,
                         f"/benchmark/vision/{self.instance.id}?metadata_edit=1")
        form = self.open_form().content.decode()
        self.assertIn("Update the fields that need a correction.", form)
        self.assertIn("View verified metadata", form)
        age = f"bm_{field_index('/subjects/age')}_value"
        response = self.submit({age: "Adult (4-8 years)"})
        self.assertEqual(response.status_code, 302, response.content.decode())
        key = response.url.rstrip("/").rsplit("/", 1)[-1]
        draft = cache.get("metadata-draft:" + key)
        self.assertEqual((draft["kind"], draft["benchmark_id"], draft["path"], draft["identifier"]),
                         ("benchmark", self.instance.id, PATH, EDITED))
        evidence = draft["changes"][0].pop("evidence")
        self.assertEqual(draft["changes"], [{"label": "Age", "section": "Subjects",
                                             "before": "Not stated (adult)", "after": "Adult (4-8 years)"}])
        self.assertEqual((evidence["status_before"], evidence["status_after"]), ("undocumented", "probable"))
        before, after = content(), draft["after"]
        # Only lines of the edited entry change; the other three entries keep their bytes.
        self.assertTrue(changed_lines(before, after) <= set(entry_lines(before, EDITED)))
        old, new = load(before, "vision")["benchmarks"], load(after, "vision")["benchmarks"]
        self.assertEqual(list(old), list(new))
        for name in old:
            if name != EDITED:
                self.assertEqual(old[name], new[name])
        self.assertEqual(new[EDITED]["subjects"]["age"], "Adult (4-8 years)")
        self.assertEqual(list(new[EDITED]), list(old[EDITED]))
        self.assertEqual(list(new[EDITED]["subjects"]), list(old[EDITED]["subjects"]))
        # The PR check of the repository passes and reports no protected field.
        findings = pr_check(before, after)
        self.assertEqual(findings[-1], {"path": PATH, "benchmarks": list(old), "status": "valid"})
        self.assertFalse([finding for finding in findings if "protected_fields" in finding])
        review = self.client.get(response.url, HTTP_X_METADATA_MODAL="1").content.decode()
        self.assertIn("Adult (4-8 years)", review)
        self.assertIn("Create pull request", review)
        self.assertEqual(self.client.get(response.url).url,
                         f"/benchmark/vision/{self.instance.id}?metadata_proposal={key}")
        self.assertEqual(BenchmarkMetadataRecord.objects.get(identifier=EDITED).fields["/subjects/age"]["value"],
                         "Not stated (adult)")

    def test_locked_fields_ignore_posted_values(self):
        species = f"bm_{field_index('/subjects/species')}_value"
        dataset = f"bm_{field_index('/common/dataset')}_value"
        form = self.open_form().content.decode()
        self.assertIn(f'name="{species}"', form)
        self.assertIn("Maintained by the Brain-Score team.", form)
        response = self.submit({species: "human", dataset: "Other"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("No metadata values have changed.", response.content.decode())
        age = f"bm_{field_index('/subjects/age')}_value"
        response = self.submit({species: "human", age: "Adult"})
        draft = cache.get("metadata-draft:" + response.url.rstrip("/").rsplit("/", 1)[-1])
        self.assertEqual(draft["paths"], ["/subjects/age"])
        self.assertIn("species: macaque", draft["after"])

    def test_invalid_value_is_refused_by_core_validation(self):
        count = f"bm_{field_index('/common/stimulus_count')}_value"
        response = self.submit({count: "about four"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("or a text that starts with Not stated", response.content.decode())

    def test_stale_file_is_refused(self):
        values = form_values(self.open_form().content.decode())
        self.repository.files[PATH] = (content(), "changed")
        response = self.client.post(self.edit_url, values, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 409)
        self.assertIn("Metadata changed while you were editing", response.content.decode())

    def test_no_publication_uses_the_folder_search_then_the_folder_choice(self):
        unpublish(EDITED)
        with patch("benchmarks.model_metadata.proposal_source.discover_model_folder",
                   return_value=("freemanziemba2013", "")) as discover:
            form = self.open_form().content.decode()
        self.assertEqual(discover.call_args.args[2:], (EDITED, discover.call_args.args[3]))
        self.assertEqual(discover.call_args.args[3].name, "benchmark")
        self.assertIn("?folder=freemanziemba2013", form)
        with patch("benchmarks.model_metadata.proposal_source.discover_model_folder",
                   return_value=(None, "The benchmark folder could not be located automatically.")):
            choice = self.open_form().content.decode()
        self.assertIn('data-metadata-stage="destination"', choice)
        self.assertIn("Choose the folder that registers this benchmark in", choice)
        self.assertIn("Benchmark folder", choice)
        self.assertIn("brainscore_vision/benchmarks/", choice)
        response = self.client.post(self.edit_url, {"model_folder": "freemanziemba2013"},
                                    HTTP_X_METADATA_MODAL="1")
        self.assertContains(response, "Review changes")

    def test_folders_without_a_v2_entry_are_refused(self):
        unpublish(EDITED)
        legacy = "brainscore_vision/benchmarks/legacy/metadata.yaml"
        other = "brainscore_vision/benchmarks/other/metadata.yaml"
        self.repository.files[legacy] = ("benchmarks:\n  X:\n    data: {}\n", "l")
        document = content().replace(f"  {EDITED}:", "  Unrelated2013.V2-pls:")
        self.repository.files[other] = (document, "o")
        for folder, message in (("legacy", "uses the legacy format"),
                                ("other", "has no entry for this benchmark"),
                                ("missing", "has no metadata file"),
                                ("../models", "Enter a valid value")):
            with self.subTest(folder=folder):
                response = self.client.post(self.edit_url, {"model_folder": folder}, HTTP_X_METADATA_MODAL="1")
                self.assertIn(message, response.content.decode())
                self.assertIn('data-metadata-stage="destination"', response.content.decode())

    def test_anonymous_contributors_sign_in_first(self):
        self.client.logout()
        response = self.client.get(self.edit_url, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 401)
        self.assertContains(response, "propose a change to this benchmark", status_code=401)
        self.assertEqual(self.client.get(self.edit_url).url, "/profile/")

    @override_settings(MODEL_METADATA_EDIT_ENABLED=False)
    def test_disabled_contributions_have_no_editor(self):
        self.assertEqual(self.client.get(self.edit_url, HTTP_X_METADATA_MODAL="1").status_code, 404)
        html = self.client.get(f"/benchmark/vision/{self.instance.id}").content.decode()
        self.assertIn("disabled title=\"GitHub metadata contributions are not enabled", html)
        self.assertNotIn("data-metadata-edit-open", html)

    def newer_version(self):
        return BenchmarkInstance.objects.create(benchmark_type=self.instance.benchmark_type,
                                                version=self.instance.version + 1,
                                                ceiling=0.8)

    def test_older_version_page_links_to_the_latest_version(self):
        newer = self.newer_version()
        html = self.client.get(f"/benchmark/vision/{self.instance.id}").content.decode()
        self.assertIn(f'href="/benchmark/vision/{newer.id}?metadata_edit=1" data-metadata-latest', html)
        self.assertIn("Edit on the latest version", html)
        self.assertNotIn("data-metadata-edit-open", html)
        self.assertNotIn('id="mc-metadata-editor-dialog"', html)
        latest = self.client.get(f"/benchmark/vision/{newer.id}").content.decode()
        self.assertIn("data-metadata-edit-open", latest)
        self.assertNotIn("Edit on the latest version", latest)

    def test_routes_of_an_older_version_go_to_the_latest_or_refuse(self):
        values = form_values(self.open_form().content.decode())
        newer = self.newer_version()
        response = self.client.get(self.edit_url + "?folder=x", HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.url, f"/benchmark/vision/{newer.id}/metadata/edit/?folder=x")
        age = f"bm_{field_index('/subjects/age')}_value"
        values.update({age: "Adult", "reason": "r", "source_url": "https://example.org/a",
                       "source_kind": "other"})
        response = self.client.post(self.edit_url, values, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 409)
        self.assertIn("older version of the benchmark", response.content.decode())
        self.assertFalse([key for key in cache._cache if "metadata-draft" in str(key)])
        preview = self.client.get(f"/benchmark/vision/{self.instance.id}/metadata/preview/12/")
        self.assertEqual(preview.url, f"/benchmark/vision/{newer.id}/metadata/preview/12/")

    def authorized_callback(self, before_callback=lambda: None):
        age = f"bm_{field_index('/subjects/age')}_value"
        response = self.submit({age: "Adult"})
        authorize = self.client.post(response.url, HTTP_X_METADATA_MODAL="1")
        state = authorize.json()["redirect"].split("state=")[1].split("&")[0]
        before_callback()
        token = Mock(status_code=200)
        token.json.return_value = {"access_token": "token"}
        with (patch("benchmarks.views.metadata_edit.requests.post", return_value=token),
              patch("benchmarks.views.metadata_edit.GitHub.request", return_value={"login": "contributor"}),
              patch("benchmarks.views.metadata_edit.GitHub.installation") as installation):
            installation.return_value.create_proposal.return_value = "https://github.com/brain-score/vision/pull/12"
            result = self.client.get(f"/metadata/github/callback/?state={state}&code=code")
        return response.url, result, installation.return_value.create_proposal

    def test_callback_refuses_a_draft_of_a_version_that_is_no_longer_the_latest(self):
        review_url, result, create = self.authorized_callback(self.newer_version)
        self.assertEqual(result.url, review_url)
        create.assert_not_called()
        self.assertIn("A newer version of this benchmark was added",
                      self.client.get(review_url, HTTP_X_METADATA_MODAL="1").content.decode())

    def test_benchmark_switch_off_hides_the_editor_and_refuses_submission(self):
        with override_settings(BENCHMARK_METADATA_EDIT_ENABLED=False):
            self.assertEqual(self.client.get(self.edit_url, HTTP_X_METADATA_MODAL="1").status_code, 404)
            self.assertEqual(
                self.client.get(f"/benchmark/vision/{self.instance.id}/metadata/preview/12/").status_code, 404)
            html = self.client.get(f"/benchmark/vision/{self.instance.id}").content.decode()
            self.assertIn('disabled title="GitHub metadata contributions are not enabled', html)
            self.assertNotIn("data-metadata-edit-open", html)

        def switch_off():
            self.switch = override_settings(BENCHMARK_METADATA_EDIT_ENABLED=False)
            self.switch.enable()
            self.addCleanup(self.switch.disable)

        review_url, result, create = self.authorized_callback(switch_off)
        self.assertEqual(result.url, review_url)
        create.assert_not_called()

    def test_callback_opens_a_benchmark_pr_with_its_preview_link(self):
        from benchmarks.model_metadata.kinds import BENCHMARK

        age = f"bm_{field_index('/subjects/age')}_value"
        response = self.submit({age: "Adult"})
        key = response.url.rstrip("/").rsplit("/", 1)[-1]
        authorize = self.client.post(response.url, HTTP_X_METADATA_MODAL="1")
        state = authorize.json()["redirect"].split("state=")[1].split("&")[0]
        token = Mock(status_code=200)
        token.json.return_value = {"access_token": "token"}
        with (patch("benchmarks.views.metadata_edit.requests.post", return_value=token),
              patch("benchmarks.views.metadata_edit.GitHub.request", return_value={"login": "contributor"}),
              patch("benchmarks.views.metadata_edit.GitHub.installation") as installation):
            create = installation.return_value.create_proposal
            create.return_value = "https://github.com/brain-score/vision/pull/12"
            result = self.client.get(f"/metadata/github/callback/?state={state}&code=code")
        self.assertEqual(result.url, "https://github.com/brain-score/vision/pull/12")
        args, kwargs = create.call_args
        self.assertEqual(args[1:3], (PATH, "blob"))
        self.assertEqual(args[4], EDITED)
        self.assertIs(kwargs["kind"], BENCHMARK)
        self.assertFalse(kwargs["initial"])
        self.assertEqual(kwargs["preview_url"],
                         f"http://testserver/benchmark/vision/{self.instance.id}/metadata/preview/{{number}}/")
        self.assertIsNone(cache.get("metadata-draft:" + key))

    def test_preview_renders_the_card_of_the_pr_head(self):
        proposed = content().replace("      age: Not stated (adult)\n", "      age: Adult (preview)\n", 2)
        self.repository.pr = {"base": {"repo": {"full_name": "brain-score/vision"}, "ref": "master"},
                              "head": {"sha": "a" * 40}}
        self.repository.head = {"a" * 40: {PATH: (proposed, "head")}}
        html = self.client.get(f"/benchmark/vision/{self.instance.id}/metadata/preview/12/").content.decode()
        self.assertIn("Unpublished proposal.", html)
        self.assertIn("a" * 40, html)
        self.assertIn("Adult (preview)", html)
        self.assertIn("frame-area", html)
        self.assertIn("benchmark-page", html)
        self.assertNotIn("data-metadata-edit-open", html)
        self.assertNotIn("verified metadata. A maintainer", html)
        self.repository.pr = {"base": {"repo": {"full_name": "someone/vision"}, "ref": "master"},
                              "head": {"sha": "a" * 40}}
        cache.clear()
        response = self.client.get(f"/benchmark/vision/{self.instance.id}/metadata/preview/12/")
        self.assertEqual(response.status_code, 409)


@skipUnless(metadata_available(), "Install core with metadata support")
class BenchmarkProposalTests(SimpleTestCase):
    def candidate(self, text, key, change):
        from brainscore_core.metadata import load

        document = load(text, "vision")
        change(document["benchmarks"][key])
        return document

    def test_canonical_file_changes_only_the_edited_lines(self):
        from benchmarks.benchmark_metadata.proposal import replace_entry

        text = content()

        def edit(entry):
            entry["subjects"]["sex"] = "Male"

        after = replace_entry(text, EDITED, self.candidate(text, EDITED, edit), "vision")
        diff = [line for line in difflib.unified_diff(text.splitlines(), after.splitlines(), lineterm="", n=0)
                if line[:1] in "+-" and not line.startswith(("+++", "---"))]
        self.assertEqual(diff, ["-      sex: Not stated", "+      sex: Male"])

    def test_hand_edited_file_keeps_comments_quotes_and_other_entries(self):
        from brainscore_core.metadata import load
        from benchmarks.benchmark_metadata.proposal import replace_entry

        text = content()
        text = "# Maintained by hand.\n" + text
        text = text.replace("  FreemanZiemba2013public.V1-pls:\n",
                            "  # The public split.\n  \"FreemanZiemba2013public.V1-pls\":\n")
        text = text.replace(f"  {EDITED}:\n", f"\n  {EDITED}:  # edited below\n")
        text = text.replace("  FreemanZiemba2013.V1-pls:\n", "  FreemanZiemba2013.V1-pls:\n    # first entry\n", 1)
        self.assertEqual(load(text, "vision"), load(content(), "vision"))

        def edit(entry):
            entry["subjects"]["sex"] = "Male"
            entry["recording"]["hemisphere"] = "left"

        after = replace_entry(text, EDITED, self.candidate(text, EDITED, edit), "vision")
        self.assertNotEqual(after, text)
        self.assertTrue(changed_lines(text, after) <= set(entry_lines(text, EDITED)))
        for kept in ("# Maintained by hand.", "  # The public split.", '"FreemanZiemba2013public.V1-pls":',
                     "    # first entry"):
            self.assertIn(kept, after)
        self.assertEqual(load(after, "vision")["benchmarks"][EDITED]["recording"]["hemisphere"], "left")

    def test_flow_style_file_is_written_whole(self):
        from brainscore_core.metadata import dump
        from benchmarks.benchmark_metadata.proposal import replace_entry

        text = ("{schema_version: '2.0', domain: vision, benchmarks: {X: {common: "
                "{dataset: D, benchmark_type: neural}}}}\n")

        def edit(entry):
            entry["common"]["summary"] = "S"

        candidate = self.candidate(text, "X", edit)
        self.assertEqual(replace_entry(text, "X", candidate, "vision"), dump(candidate))

    def test_policy_is_the_core_benchmark_rule(self):
        from brainscore_core.metadata import load
        from brainscore_core.metadata.benchmarks import FIELD_SPECS, FIXED_PATHS
        from brainscore_core.metadata.policy import verified_changes
        from benchmarks.model_metadata.kinds import BENCHMARK
        from benchmarks.model_metadata.policy import editability, protected_changes

        entry = load(content(), "vision")["benchmarks"][EDITED]
        self.assertEqual(editability(entry, "/common/dataset", BENCHMARK),
                         (False, "Maintained by the Brain-Score team."))
        self.assertEqual(editability(entry, "/subjects/species", BENCHMARK),
                         (False, "Verified metadata is protected."))
        self.assertTrue(editability(entry, "/subjects/age", BENCHMARK)[0])
        changed = copy.deepcopy(entry)
        changed["subjects"]["species"] = "human"
        self.assertEqual(protected_changes(entry, changed, BENCHMARK),
                         verified_changes(entry, changed, FIELD_SPECS, FIXED_PATHS))
        self.assertEqual(protected_changes(entry, changed, BENCHMARK), ["/subjects/species"])

    def test_file_check_refuses_what_the_pr_check_reports(self):
        from brainscore_core.metadata import MetadataError, dump, load
        from benchmarks.benchmark_metadata.proposal import check_file

        text = content()
        document = load(text, "vision")
        document["benchmarks"][EDITED]["subjects"]["species"] = "human"
        after = dump(document)
        self.assertIn({"path": PATH, "benchmark": EDITED, "protected_fields": ["/subjects/species"]},
                      pr_check(text, after))
        with self.assertRaisesRegex(MetadataError, "protected metadata"):
            check_file(REGISTRY["vision"], "vision", PATH, text, after)
        with self.assertRaisesRegex(MetadataError, "below the benchmark root"):
            check_file(REGISTRY["vision"], "vision", "brainscore_vision/models/x/metadata.yaml", text, text)
        del document["benchmarks"]["FreemanZiemba2013.V1-pls"]
        with self.assertRaisesRegex(MetadataError, "add or remove"):
            check_file(REGISTRY["vision"], "vision", PATH, text, dump(document))

    def test_app_commit_and_pr_of_a_benchmark_proposal(self):
        import base64
        from brainscore_core.metadata import dump, load
        from benchmarks.model_metadata.kinds import BENCHMARK

        before = content()
        document = load(before, "vision")
        document["benchmarks"][EDITED]["subjects"]["sex"] = "Male"
        after = dump(document)
        api = GitHub("token")
        calls = []

        def request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if path.endswith("/pulls") and method == "GET":
                return []
            if "/git/ref/heads/" in path:
                return {"object": {"sha": "head"}}
            if "/git/matching-refs/" in path:
                return []
            if path.endswith("/pulls") and method == "POST":
                return {"html_url": "https://github.com/brain-score/vision/pull/12", "number": 12, "body": ""}
            return {}

        def file(repository, path, ref):
            return before, "blob"

        arguments = (REGISTRY["vision"], PATH, "blob", after, EDITED, "Explain the change", "nonce")
        options = dict(user_id=12, github_login="contributor", kind=BENCHMARK,
                       preview_url="https://example.org/benchmark/vision/3/metadata/preview/{number}/")
        with patch.object(api, "request", side_effect=request), patch.object(api, "file", side_effect=file):
            self.assertEqual(api.create_proposal(*arguments, **options),
                             "https://github.com/brain-score/vision/pull/12")
            writes = [kw["json"] for method, path, kw in calls if method == "PUT"]
            self.assertEqual(writes[0]["message"], "docs(metadata): update benchmark metadata")
            self.assertEqual(base64.b64decode(writes[0]["content"]).decode(), after)
            payload = next(kw["json"] for method, path, kw in calls if method == "POST" and path.endswith("/pulls"))
            self.assertTrue(payload["body"].startswith(f"Benchmark: `{EDITED}`"))
            self.assertTrue(payload["title"].startswith(f"Update metadata for {EDITED}"))
            patched = next(kw["json"] for method, path, kw in calls if method == "PATCH")
            self.assertIn("https://example.org/benchmark/vision/3/metadata/preview/12/", patched["body"])
            for change, message in (
                (lambda d: d["benchmarks"]["FreemanZiemba2013.V1-pls"]["subjects"].update(sex="Male"),
                 "only change the selected benchmark"),
                (lambda d: d["benchmarks"][EDITED]["subjects"].update(species="human"), "protected field"),
                (lambda d: d["benchmarks"].pop("FreemanZiemba2013.V1-pls"), "identities cannot be changed"),
            ):
                with self.subTest(message=message):
                    changed = load(before, "vision")
                    change(changed)
                    with self.assertRaisesRegex(ProposalError, message):
                        api.create_proposal(REGISTRY["vision"], PATH, "blob", dump(changed), EDITED, "r",
                                            "other-nonce", **options)
            with self.assertRaisesRegex(ProposalError, "not an allowed metadata file"):
                api.create_proposal(REGISTRY["vision"], "brainscore_vision/models/x/metadata.yaml", "blob",
                                    after, EDITED, "r", "nonce", **options)
            with self.assertRaisesRegex(ProposalError, "first publication"):
                api.create_proposal(*arguments, **dict(options, initial=True))


@override_settings(**ENABLED)
class BenchmarkEntryWithoutCoreTests(TestCase):
    """With the editor switched on but no ``brainscore_core``, the page degrades as the model page."""

    @classmethod
    def setUpTestData(cls):
        cls.instance = latest_test_instance("BenchEditNoCore2026-cv")
        BenchmarkMetadataRecord.objects.create(
            domain="vision", identifier="BenchEditNoCore2026-cv", template="neural",
            dataset="BenchEditNoCore2026", has_card=True, summary="Stored without core",
            fields={"/common/summary": {"value": "Stored without core", "missing": "stated"}})

    def test_benchmark_page_has_a_disabled_entry_and_the_editor_is_absent(self):
        from benchmarks.tests.test_benchmark_card import core_blocked

        self.client.force_login(contributor())
        with core_blocked():
            with self.assertRaises(ImportError):
                __import__("brainscore_core.metadata")
            html = self.client.get(f"/benchmark/vision/{self.instance.id}").content.decode()
            editor = self.client.get(f"/benchmark/vision/{self.instance.id}/metadata/edit/",
                                     HTTP_X_METADATA_MODAL="1")
        self.assertIn("Propose an edit", html)
        self.assertIn('disabled title="GitHub metadata contributions are not enabled', html)
        self.assertNotIn("data-metadata-edit-open", html)
        self.assertNotIn("brainscore_core", sys.modules.get("benchmarks.views.benchmark").__dict__)
        self.assertEqual(editor.status_code, 404)


RAJALINGHAM = Path(__file__).parent / "fixtures" / "benchmark_metadata" / "rajalingham2018.yaml"
RAJALINGHAM_PATH = "brainscore_vision/benchmarks/rajalingham2018/metadata.yaml"
I2N = "Rajalingham2018-i2n"
NORMALIZED = "/common/data_normalized"


@skipUnless(metadata_available(), "Install core with metadata support")
@override_settings(**ENABLED)
class BenchmarkEvidenceTests(TestCase):
    """An edit keeps the curated assertion of the changed path (real file, one entry)."""

    @classmethod
    def setUpTestData(cls):
        from brainscore_core.metadata import load
        from benchmarks.model_metadata.kinds import BENCHMARK
        from benchmarks.model_metadata.writer import write_tables

        cls.text = RAJALINGHAM.read_text(encoding="utf-8")
        cls.document = load(cls.text, "vision")
        write_tables(BENCHMARK.to_tables(cls.document), kind=BENCHMARK)
        cls.instance = latest_test_instance(I2N, ceiling=0.5)
        publish(I2N, RAJALINGHAM_PATH, cls.document["benchmarks"][I2N])

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(contributor())
        repository = FakeRepository({RAJALINGHAM_PATH: (self.text, "blob")})
        reader = patch("benchmarks.views.benchmark_metadata_edit.GitHub.reader",
                       side_effect=lambda config: repository)
        reader.start()
        self.addCleanup(reader.stop)
        self.edit_url = f"/benchmark/vision/{self.instance.id}/metadata/edit/"
        self.before = next(a for a in self.document["benchmarks"][I2N]["assertions"]
                           if a["path"] == NORMALIZED)

    def propose(self, part, value):
        from brainscore_core.metadata import load

        form = self.client.get(self.edit_url, HTTP_X_METADATA_MODAL="1").content.decode()
        values = form_values(form)
        name = f"bm_{field_index(NORMALIZED, 'behavioral')}_{part}"
        values.update({name: value, "reason": "The code normalizes the data.",
                       "source_url": "https://example.org/normalized", "source_kind": "other"})
        response = self.client.post(self.edit_url, values, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 302, response.content.decode())
        draft = cache.get("metadata-draft:" + response.url.rstrip("/").rsplit("/", 1)[-1])
        entry = load(draft["after"], "vision")["benchmarks"][I2N]
        after = [a for a in entry["assertions"] if a["path"] == NORMALIZED]
        self.assertEqual(len(after), 1)
        findings = pr_check(self.text, draft["after"], path=RAJALINGHAM_PATH)
        self.assertEqual(findings[-1]["status"], "valid")
        self.assertFalse([finding for finding in findings if "protected_fields" in finding])
        return response, draft, entry, after[0]

    def assert_curated_evidence_kept(self, entry, after):
        self.assertEqual(after["note"], self.before["note"])
        self.assertGreaterEqual(len(self.before["note"].splitlines()), 3)
        self.assertEqual(after["sources"][:-1], self.before["sources"])
        self.assertEqual(entry["sources"][after["sources"][-1]],
                         {"kind": "other", "url": "https://example.org/normalized"})
        others = [a for a in entry["assertions"] if a["path"] != NORMALIZED]
        self.assertEqual(others, [a for a in self.document["benchmarks"][I2N]["assertions"]
                                  if a["path"] != NORMALIZED])

    def test_value_change_keeps_note_and_sources_and_becomes_probable(self):
        response, draft, entry, after = self.propose("value", "yes")
        self.assertEqual(self.before["status"], "undocumented")
        self.assertEqual(after["status"], "probable")
        self.assert_curated_evidence_kept(entry, after)
        # The kept note stays in the file text, with its original lines.
        lines = self.text.splitlines()
        start = lines.index("    - path: /common/data_normalized")
        note = next(i for i in range(start, len(lines)) if lines[i].startswith("      note:"))
        end = next(i for i in range(note, len(lines)) if lines[i].startswith("    - path:"))
        self.assertEqual(end - note, 19)  # the curator note of the file, 19 lines of YAML
        self.assertIn("\n".join(lines[note:end]), draft["after"])
        review = self.client.get(response.url, HTTP_X_METADATA_MODAL="1").content.decode()
        self.assertIn("undocumented &rarr; probable", review)
        self.assertIn("dataset_paper, metric_code", review)
        self.assertIn("(other): https://example.org/normalized", review)
        # The added website proposal source shows its host and its URL, not its hash key.
        added = review[review.index("data-evidence-added"):]
        added = added[:added.index("</span>")]
        self.assertIn("example.org (other): https://example.org/normalized", added)
        self.assertNotIn("proposal_", added)
        self.assertIn("data-evidence-note", review)
        self.assertIn("<summary>Show the full note</summary>", review)

    def test_description_change_keeps_the_curated_status(self):
        response, draft, entry, after = self.propose(
            "description", entry_description(self.document) + " Checked in the code.")
        self.assertEqual(after["status"], "undocumented")
        self.assert_curated_evidence_kept(entry, after)
        review = self.client.get(response.url, HTTP_X_METADATA_MODAL="1").content.decode()
        self.assertIn("undocumented (kept)", review)

    def test_card_shows_the_status_of_the_single_assertion(self):
        from brainscore_core.metadata import load
        from brainscore_core.metadata.benchmarks import to_tables

        draft, entry, after = self.propose("value", "yes")[1:]
        row = next(row for row in to_tables(load(draft["after"], "vision"))["benchmarks"]
                   if row["identifier"] == I2N)
        field = row["fields"][NORMALIZED]
        self.assertEqual(field["status"], "probable")
        self.assertEqual(field["note"], self.before["note"])

    def test_path_without_an_assertion_gets_a_new_probable_one(self):
        from copy import deepcopy
        from benchmarks.benchmark_metadata.editor import add_benchmark_evidence, describe_benchmark_changes

        entry = deepcopy(self.document["benchmarks"][I2N])
        entry["assertions"] = [a for a in entry["assertions"] if a["path"] != NORMALIZED]
        updated = deepcopy(entry)
        updated["common"]["data_normalized"] = "Yes"
        add_benchmark_evidence(updated, [NORMALIZED], {NORMALIZED},
                               {"source_kind": "other", "source_url": "https://example.org/n"})
        new = [a for a in updated["assertions"] if a["path"] == NORMALIZED]
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]["status"], "probable")
        self.assertEqual(len(new[0]["sources"]), 1)
        self.assertNotIn("note", new[0])
        evidence = describe_benchmark_changes(entry, updated, [NORMALIZED])[0]["evidence"]
        self.assertEqual((evidence["kept_sources"], evidence["note"], evidence["status_after"]),
                         ([], "", "probable"))

    def test_kept_proposal_source_shows_host_and_url_and_curated_keys_stay(self):
        from copy import deepcopy
        from benchmarks.benchmark_metadata.editor import add_benchmark_evidence, describe_benchmark_changes

        entry = deepcopy(self.document["benchmarks"][I2N])
        first = deepcopy(entry)
        first["common"]["data_normalized"] = "Yes"
        add_benchmark_evidence(first, [NORMALIZED], {NORMALIZED},
                               {"source_kind": "paper", "source_url": "https://www.example.org/first"})
        second = deepcopy(first)
        second["common"]["data_normalized"] = "No"
        add_benchmark_evidence(second, [NORMALIZED], {NORMALIZED},
                               {"source_kind": "other", "source_url": "https://example.org/second"})
        evidence = describe_benchmark_changes(first, second, [NORMALIZED])[0]["evidence"]
        kept = [a for a in first["assertions"] if a["path"] == NORMALIZED][0]["sources"]
        self.assertEqual(evidence["kept_sources"], kept)  # the keys stay in the data
        self.assertEqual(evidence["kept_labels"], kept[:-1] + ["example.org (https://www.example.org/first)"])
        self.assertEqual([(source["label"], source["url"]) for source in evidence["added_sources"]],
                         [("example.org", "https://example.org/second")])
        # A curated key is shown as before.
        curated = describe_benchmark_changes(entry, first, [NORMALIZED])[0]["evidence"]
        self.assertEqual(curated["kept_labels"], curated["kept_sources"])


class ReviewSourceLabelTests(SimpleTestCase):
    """The review page names a website proposal source by its host and keeps its URL."""

    def test_review_source_label(self):
        from benchmarks.benchmark_metadata.editor import review_source_label

        key = "proposal_c6d6c59cf51b354a_other"
        self.assertEqual(review_source_label(key, {"kind": "other", "url": "https://www.mschrimpf.com/a"}),
                         "mschrimpf.com (https://www.mschrimpf.com/a)")
        self.assertEqual(review_source_label(key, None), "Website proposal")
        self.assertEqual(review_source_label(key, {"kind": "other"}), "Website proposal")
        self.assertEqual(review_source_label("dataset_paper", {"kind": "paper"}), "dataset_paper")
        self.assertEqual(review_source_label("proposal_document", {"url": "https://x.org"}), "proposal_document")

    def render(self, evidence):
        from django.template.loader import render_to_string

        change = {"label": "Normalized", "section": "Data", "before": "No", "after": "Yes",
                  "evidence": dict({"status_before": "none", "status_after": "probable", "note": "",
                                    "note_short": ""}, **evidence)}
        return render_to_string("benchmarks/metadata_review.html",
                                {"draft": {"changes": [change], "reason": "r", "user_id": 1}, "diff": ""})

    def test_template_shows_labels_and_urls(self):
        key = "proposal_c6d6c59cf51b354a_other"
        html = self.render({
            "kept_sources": ["dataset_paper", key],
            "kept_labels": ["dataset_paper", "mschrimpf.com (https://www.mschrimpf.com/a)"],
            "added_sources": [{"name": "proposal_0123456789abcdef_paper", "kind": "paper",
                               "url": "https://huggingface.co/x", "label": "huggingface.co"}]})
        self.assertIn("dataset_paper, mschrimpf.com (https://www.mschrimpf.com/a)", html)
        self.assertIn("huggingface.co (paper): https://huggingface.co/x", html)
        self.assertNotIn("proposal_", html)

    def test_template_of_a_draft_made_before_the_labels_shows_the_keys(self):
        html = self.render({"kept_sources": ["dataset_paper"],
                            "added_sources": [{"name": "proposal_0123456789abcdef_paper", "kind": "paper",
                                               "url": "https://huggingface.co/x"}]})
        self.assertIn('<span data-evidence-kept>dataset_paper</span>', html)
        self.assertIn("proposal_0123456789abcdef_paper (paper): https://huggingface.co/x", html)


def entry_description(document):
    return document["benchmarks"][I2N]["common"]["data_normalized_description"]


HEBART = Path(__file__).parent / "fixtures" / "benchmark_metadata" / "hebart2023.yaml"
HEBART_PATH = "brainscore_vision/benchmarks/hebart2023/metadata.yaml"
MATCH = "Hebart2023-match"
DEGREES = "/stimulus_presentation/visual_degrees"  # no own assertion; section undocumented
OVERLAP = "/evaluation/data_splits/train_test_overlap"  # no own assertion; section probable


@skipUnless(metadata_available(), "Install core with metadata support")
@override_settings(**ENABLED)
class BenchmarkSectionStatusTests(TestCase):
    """A field without its own assertion: its status changes only when its value changes."""

    @classmethod
    def setUpTestData(cls):
        from brainscore_core.metadata import load
        from benchmarks.model_metadata.kinds import BENCHMARK
        from benchmarks.model_metadata.writer import write_tables

        cls.text = HEBART.read_text(encoding="utf-8")
        cls.document = load(cls.text, "vision")
        write_tables(BENCHMARK.to_tables(cls.document), kind=BENCHMARK)
        cls.instance = latest_test_instance(MATCH, ceiling=0.5)
        publish(MATCH, HEBART_PATH, cls.document["benchmarks"][MATCH])

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(contributor())
        repository = FakeRepository({HEBART_PATH: (self.text, "blob")})
        reader = patch("benchmarks.views.benchmark_metadata_edit.GitHub.reader",
                       side_effect=lambda config: repository)
        reader.start()
        self.addCleanup(reader.stop)
        self.edit_url = f"/benchmark/vision/{self.instance.id}/metadata/edit/"
        self.entry = self.document["benchmarks"][MATCH]

    def propose(self, path, part, value):
        from brainscore_core.metadata import load

        values = form_values(self.client.get(self.edit_url, HTTP_X_METADATA_MODAL="1").content.decode())
        values.update({f"bm_{field_index(path, 'behavioral')}_{part}": value, "reason": "r",
                       "source_url": "https://example.org/section", "source_kind": "other"})
        response = self.client.post(self.edit_url, values, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 302, response.content.decode())
        draft = cache.get("metadata-draft:" + response.url.rstrip("/").rsplit("/", 1)[-1])
        entry = load(draft["after"], "vision")["benchmarks"][MATCH]
        own = [a for a in entry["assertions"] if a["path"] == path]
        self.assertEqual(len(own), 1)
        self.assertEqual(set(own[0]), {"path", "status", "sources"})
        self.assertEqual(entry["sources"][own[0]["sources"][0]],
                         {"kind": "other", "url": "https://example.org/section"})
        self.assertEqual(len(own[0]["sources"]), 1)
        findings = pr_check(self.text, draft["after"], path=HEBART_PATH)
        self.assertEqual(findings[-1]["status"], "valid")
        self.assertFalse([finding for finding in findings if "protected_fields" in finding])
        review = self.client.get(response.url, HTTP_X_METADATA_MODAL="1").content.decode()
        return own[0]["status"], review

    def section_status(self, path):
        from benchmarks.benchmark_metadata.editor import covering_assertion

        self.assertFalse([a for a in self.entry["assertions"] if a["path"] == path])
        return covering_assertion(self.entry, path)["status"]

    def test_description_under_an_undocumented_section_keeps_undocumented(self):
        self.assertEqual(self.section_status(DEGREES), "undocumented")
        status, review = self.propose(DEGREES, "description",
                                      self.entry["stimulus_presentation"]["visual_degrees_description"] + " Checked.")
        self.assertEqual(status, "undocumented")
        self.assertIn("undocumented (kept)", review)
        self.assertNotIn("&rarr;", review)

    def test_value_under_an_undocumented_section_becomes_probable(self):
        status, review = self.propose(DEGREES, "value", "6")
        self.assertEqual(status, "probable")
        self.assertIn("undocumented &rarr; probable", review)

    def test_description_under_a_probable_section_keeps_probable(self):
        self.assertEqual(self.section_status(OVERLAP), "probable")
        status, review = self.propose(OVERLAP, "description", "Disjoint images; checked in the code.")
        self.assertEqual(status, "probable")
        self.assertIn("probable (kept)", review)

    def test_field_without_any_cover_gets_probable(self):
        from copy import deepcopy
        from brainscore_core.metadata import validate
        from benchmarks.benchmark_metadata.editor import add_benchmark_evidence, describe_benchmark_changes

        document = deepcopy(self.document)
        entry = document["benchmarks"][MATCH]
        entry["assertions"] = [a for a in entry["assertions"] if a["path"] != "/stimulus_presentation"]
        before = deepcopy(entry)
        entry["stimulus_presentation"]["visual_degrees_description"] = "Checked."
        add_benchmark_evidence(entry, [DEGREES], set(), {"source_kind": "other", "source_url": "https://example.org/n"})
        own = [a for a in entry["assertions"] if a["path"] == DEGREES]
        self.assertEqual([a["status"] for a in own], ["probable"])
        validate(document, "vision")
        evidence = describe_benchmark_changes(before, entry, [DEGREES])[0]["evidence"]
        self.assertEqual((evidence["status_before"], evidence["status_after"]), ("none", "probable"))
