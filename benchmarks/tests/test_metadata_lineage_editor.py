"""Parent suggestions in the "Model lineage" rows of the model metadata editor.

Site models and records carry the ``zzle_`` prefix so that they do not collide
with the real rows of a populated test database.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest import skipIf, skipUnless
from unittest.mock import patch

from bs4 import BeautifulSoup
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from benchmarks.model_metadata.github import GitHub, metadata_available
from benchmarks.model_metadata.repository import _parent_name_key
from benchmarks.models import ModelMetadataRecord, ModelMetadataRelationship, User

REGISTRY = {
    "vision": {
        "repository": "brain-score/vision",
        "branch": "master",
        "model_root": "brainscore_vision/models",
    }
}
PATH = "brainscore_vision/models/zzle/metadata.yaml"
EDITED = "zzle_resnet50_edited"
SECRET = "zzle_secret_parent"


def document(name=EDITED, lineage=None, verified=False):
    entry = {
        "model": {"parameter_count": 100},
        "sources": {"source": {"kind": "other", "url": "https://example.org/paper"}},
        "assertions": [
            {"path": "/model/parameter_count", "status": "probable", "sources": ["source"]}
        ],
    }
    if lineage is not None:
        entry["lineage"] = {"base_models": lineage}
        entry["assertions"].append({
            "path": "/lineage/base_models",
            "status": "verified" if verified else "probable",
            "sources": ["source"],
        })
    return {"schema_version": "2.0", "domain": "vision", "models": {name: entry}}


@skipUnless(metadata_available(), "Install core with metadata support")
@skipIf(settings.TEST_RUNNER.endswith("ExistingDatabaseTestRunner"),
        "Run materialized view tests with web.metadata_test_settings on disposable PostgreSQL")
@override_settings(
    MODEL_METADATA_REPOSITORIES=REGISTRY,
    MODEL_METADATA_EDIT_ENABLED=True,
    METADATA_GITHUB_CLIENT_ID="client",
    METADATA_GITHUB_CLIENT_SECRET="secret",
    METADATA_GITHUB_APP_ID="1",
    METADATA_GITHUB_APP_PRIVATE_KEY="test-key",
    METADATA_GITHUB_CALLBACK_URL="http://testserver/metadata/github/callback/",
)
class LineageSuggestionEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.utils import timezone
        from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score

        owner = User.objects.create(email="lineage-editor-owner@example.invalid", is_active=True)
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier="average_vision", defaults=dict(owner=owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier="zzle-lineage-editor-leaf", owner=owner,
                                            visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        cls.site = {}
        for name, public in [(EDITED, True), ("zzle_resnet50_other", True),
                             ("zzle_plainthing", True), (SECRET, False)]:
            cls.site[name] = Model.objects.create(name=name, owner=owner, public=public)
            Score.objects.create(model=cls.site[name], benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
        for identifier, base_identifier, base_name in [
                ("zzle_rec_a", "zzle_base_net", "ZZLE-Base-Net"),
                ("zzle_rec_b", "zzle_base_net", "zzle base net"),
                ("zzle_rec_c", None, "ZZLE-Base-Net"),
                ("zzle_rec_d", "zzle_multi_1", "ZZLE Multi"),
                ("zzle_rec_e", "zzle_multi_2", "ZZLE-Multi"),
                ("zzle_rec_f", None, SECRET),
                ("zzle_rec_g", SECRET, "ZZLE Hidden Id"),
                ("zzle_rec_h", None, EDITED)]:
            record = ModelMetadataRecord.objects.create(
                domain="vision", identifier=identifier, display_name=identifier)
            ModelMetadataRelationship.objects.create(
                record=record, ordinal=0, base_identifier=base_identifier,
                base_name=base_name, relationship="variant_of")
        with connection.cursor() as cursor:
            cursor.execute("SELECT refresh_all_materialized_views()")

    def setUp(self):
        cache.clear()
        self.user = User.objects._create_user(
            "lineage-editor@example.invalid", "test-password", is_active=True)
        self.client.force_login(self.user)
        reader = patch(
            "benchmarks.views.metadata_edit.GitHub.reader",
            side_effect=lambda config: GitHub("read-token", read_only=True),
        )
        reader.start()
        self.addCleanup(reader.stop)

    @contextmanager
    def editing(self, doc, name=EDITED):
        from brainscore_core.metadata import dump

        model = SimpleNamespace(name=name, model_id=self.site[name].pk, domain="vision", public=True)
        publication = SimpleNamespace(repository="brain-score/vision", path=PATH,
                                      identifier=name, document=doc["models"][name])
        with patch("benchmarks.views.metadata_edit.lookup",
                   return_value=(model, publication, REGISTRY["vision"])), \
                patch("benchmarks.views.metadata_edit.GitHub.file", return_value=(dump(doc), "blob")):
            yield f"/model/vision/{model.model_id}/metadata/edit/"

    def editor(self, doc, name=EDITED):
        with self.editing(doc, name) as url:
            response = self.client.get(url, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 200)
        request_user = response.wsgi_request.user  # a signed-in, active contributor
        self.assertTrue(request_user.is_authenticated)
        self.assertEqual(request_user.pk, self.user.pk)
        return response.content.decode()

    @staticmethod
    def options(html):
        datalist = BeautifulSoup(html, "html.parser").select("datalist#metadata-lineage-names")
        if not datalist:
            return None
        options = datalist[0].select("option")
        # names only: no option carries an identifier for the script
        assert all(set(option.attrs) == {"value"} for option in options), options
        return [option["value"] for option in options]

    def test_options_hold_public_models_and_recorded_parent_names(self):
        html = self.editor(document())
        options = self.options(html)
        self.assertIn("zzle_resnet50_other", options)
        self.assertIn("zzle_plainthing", options)
        # one option for each normalized parent name, with the most used spelling
        self.assertIn("ZZLE-Base-Net", options)
        self.assertNotIn("zzle base net", options)
        self.assertEqual(len([value for value in options if _parent_name_key(value) == "zzlebasenet"]), 1)
        multi = [value for value in options if _parent_name_key(value) == "zzlemulti"]
        self.assertEqual(len(multi), 1)
        # never the edited model, never a private-only model (also not as a recorded identifier)
        self.assertNotIn(EDITED, options)
        self.assertIn("ZZLE Hidden Id", options)
        self.assertNotIn(SECRET, html)
        self.assertNotIn("data-identifier", html)
        # the lineage name fields use the list, other list rows do not
        soup = BeautifulSoup(html, "html.parser")
        names = soup.select('input[list="metadata-lineage-names"]')
        self.assertTrue(names)
        self.assertTrue(all(field["name"].endswith("-name") for field in names))
        self.assertIn('list="metadata-lineage-names"', "".join(
            str(template) for template in soup.select("template[data-empty-row]")))
        self.assertIn("a parent name alone already groups this model with its siblings", html)

    def test_suggestion_from_the_model_name_only_without_a_recorded_parent(self):
        soup = BeautifulSoup(self.editor(document()), "html.parser")
        line = soup.select_one(".metadata-lineage-suggestion")
        self.assertIsNotNone(line)
        button = line.select_one("button[data-lineage-suggest]")
        self.assertEqual(button["data-lineage-suggest-relationship"], "variant_of")
        self.assertEqual(_parent_name_key(button["data-lineage-suggest-name"]), "resnet50")
        self.assertIn("Suggested from the model name:", line.get_text(" ", strip=True))

        recorded = document(lineage=[{"name": "ResNet-50", "relationship": "variant_of"}])
        html = self.editor(recorded)
        self.assertNotIn("metadata-lineage-suggestion", html)
        self.assertIsNotNone(self.options(html))  # suggestions for the names stay

        html = self.editor(document(name="zzle_plainthing"), name="zzle_plainthing")
        self.assertNotIn("metadata-lineage-suggestion", html)
        self.assertIn("zzle_resnet50_other", self.options(html))

    def test_suggestion_uses_the_most_used_recorded_spelling(self):
        from benchmarks.model_metadata.name_architecture import Architecture

        with patch("benchmarks.model_metadata.lineage_suggestions.architecture_for_name",
                   return_value=Architecture("zzlebasenet", "ZZLE base label")):
            soup = BeautifulSoup(self.editor(document()), "html.parser")
        button = soup.select_one("button[data-lineage-suggest]")
        self.assertEqual(button["data-lineage-suggest-name"], "ZZLE-Base-Net")
        with patch("benchmarks.model_metadata.lineage_suggestions.architecture_for_name",
                   return_value=Architecture("zzlesecretparent", SECRET)):
            html = self.editor(document())
        self.assertNotIn("metadata-lineage-suggestion", html)
        self.assertNotIn(SECRET, html)

    def test_locked_lineage_shows_no_suggestions_and_reads_nothing(self):
        locked = document(lineage=[{"name": "ResNet-50", "relationship": "variant_of"}], verified=True)
        with CaptureQueriesContext(connection) as queries:
            html = self.editor(locked)
        self.assertNotIn("metadata-lineage-names", html)
        self.assertNotIn("data-lineage-suggest", html)
        self.assertNotIn("a parent name alone", html)
        sql = " ".join(query["sql"] for query in queries.captured_queries)
        self.assertNotIn("mv_final_model_context", sql)
        self.assertNotIn("brainscore_model_metadata_relationship", sql)

    def test_at_most_one_more_query(self):
        with CaptureQueriesContext(connection) as with_suggestions:
            self.editor(document())
        with patch("benchmarks.model_metadata.lineage_suggestions._site_names_and_parents",
                   return_value=[]), CaptureQueriesContext(connection) as without:
            self.editor(document())
        self.assertEqual(len(with_suggestions) - len(without), 1)

    def test_site_page_failure_gives_the_editor_without_suggestions(self):
        def fail(execute, sql, params, many, context):
            if "UNION" in sql and "brainscore_model_metadata_relationship" in sql:
                raise RuntimeError("site pages are unavailable")
            return execute(sql, params, many, context)

        with self.assertLogs("benchmarks.model_metadata.lineage_suggestions", level="ERROR"), \
                connection.execute_wrapper(fail):
            html = self.editor(document())
        self.assertIn("Review changes", html)
        self.assertIsNone(self.options(html))
        self.assertNotIn("data-lineage-suggest", html)
        self.assertNotIn('list="metadata-lineage-names"', html)
        self.assertIn("a parent name alone already groups this model with its siblings", html)

    def test_submitted_rows_are_stored_exactly_as_sent(self):
        from brainscore_core.metadata import load

        html = self.editor(document())
        soup = BeautifulSoup(html, "html.parser")
        prefix = soup.select_one('input[list="metadata-lineage-names"]')["name"].rsplit("-", 2)[0]
        values = {}
        for field in soup.select("form input, form textarea, form select"):
            name = field.get("name")
            if not name or field.has_attr("disabled") or field.get("type") == "checkbox":
                continue
            if field.name == "select":
                choice = field.select_one("option[selected]") or field.select_one("option")
                values[name] = choice.get("value", "")
            elif field.name == "textarea":
                values[name] = field.get_text().removeprefix("\n")
            else:
                values[name] = field.get("value", "")
        values.update({
            f"{prefix}-TOTAL_FORMS": "2",
            # a known parent name with a different identifier, and a name alone:
            # the server keeps both as sent and fills nothing
            f"{prefix}-0-name": "ZZLE-Base-Net", f"{prefix}-0-identifier": "my_own_identifier",
            f"{prefix}-0-relationship": "fine_tuned_from",
            f"{prefix}-1-name": "zzle_resnet50_other", f"{prefix}-1-identifier": "",
            f"{prefix}-1-relationship": "variant_of",
            "reason": "Record the parent", "source_url": "https://example.org/parent",
            "source_kind": "other",
        })
        with self.editing(document()) as url:
            response = self.client.post(url, values, HTTP_X_METADATA_MODAL="1")
        self.assertEqual(response.status_code, 302, response.content.decode())
        key = response.url.rstrip("/").rsplit("/", 1)[-1]
        after = load(cache.get("metadata-draft:" + key)["after"])["models"][EDITED]
        self.assertEqual(after["lineage"]["base_models"], [
            {"identifier": "my_own_identifier", "name": "ZZLE-Base-Net",
             "relationship": "fine_tuned_from"},
            # an empty identifier is stored as null, as before this change
            {"identifier": None, "name": "zzle_resnet50_other", "relationship": "variant_of"},
        ])
        self.assertFalse(ModelMetadataRecord.objects.filter(identifier=EDITED).exists())
