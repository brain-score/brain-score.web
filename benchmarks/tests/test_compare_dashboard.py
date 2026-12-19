import datetime
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from benchmarks.views.compare_models import (
    _build_benchmark_domain_map,
    _build_compare_dashboard_payload,
    _build_model_metadata,
)


class TestCompareDashboardPayload(SimpleTestCase):
    def setUp(self):
        patcher = patch("benchmarks.views.compare_models.get_compare_metadata", return_value={})
        self.compare_metadata = patcher.start()
        self.addCleanup(patcher.stop)

    def _benchmark(self, type_id, version=0, parent=None, children=0):
        return SimpleNamespace(
            benchmark_type_id=type_id,
            identifier=f"{type_id}_v{version}",
            version=version,
            parent={"identifier": parent} if parent else None,
            number_of_all_children=children,
            short_name=type_id,
            root_parent="average_vision",
            benchmark_id=1,
        )

    def _model(self, model_id, name, scores):
        return SimpleNamespace(
            model_id=model_id,
            name=name,
            rank=model_id,
            timestamp=None,
            scores=scores,
            user={"display_name": "Researcher"},
        )

    def test_normalizes_version_windows_and_model_score_timelines(self):
        benchmarks = [
            self._benchmark("average_vision", children=1),
            self._benchmark("neural_vision", parent="average_vision", children=1),
            self._benchmark("Example.V1-pls", version=2, parent="neural_vision"),
        ]
        models = [self._model(7, "example", [{
            "benchmark_type_id": "Example.V1-pls",
            "versioned_benchmark_identifier": "Example.V1-pls_v2",
            "score_ceiled": ".700",
            "error": 0.01,
            "end_timestamp": "2024-02-01T00:00:00Z",
            "version_valid_from": "2024-01-01T00:00:00Z",
            "version_valid_to": None,
            "historical_versions": {
                "1": {
                    "version": 1,
                    "value": 0.6,
                    "timestamp": "2023-02-01T00:00:00Z",
                    "version_valid_from": "2023-01-01T00:00:00Z",
                    "version_valid_to": "2024-01-01T00:00:00Z",
                }
            },
        }])]

        result = _build_compare_dashboard_payload(
            benchmarks,
            models,
            "vision",
            {"min_unix": 1, "max_unix": 2},
        )

        leaf = next(item for item in result["benchmarks"] if item["type_id"] == "Example.V1-pls")
        self.assertEqual([version["version"] for version in leaf["versions"]], [1, 2])
        self.assertEqual(leaf["parent_id"], "neural_vision_v0")
        self.assertFalse(leaf["is_engineering"])
        self.assertEqual(
            [version["value"] for version in result["models"][0]["scores"]["Example.V1-pls"]],
            [0.6, ".700"],
        )

    def _versioned_payload(self, changes):
        benchmarks = [self._benchmark("Example.V1-pls", version=2)]
        models = [self._model(7, "example", [{
            "benchmark_type_id": "Example.V1-pls",
            "versioned_benchmark_identifier": "Example.V1-pls_v2",
            "score_ceiled": 0.7,
            "version_valid_from": "2024-01-01T00:00:00Z",
            "historical_versions": {"1": {"version": 1, "value": 0.6}},
        }])]
        with patch("benchmarks.views.compare_models.load_benchmark_changes", return_value=changes):
            return _build_compare_dashboard_payload(benchmarks, models, "vision", {})

    def test_recorded_change_is_attached_to_its_version_only(self):
        changes = [
            {"date": datetime.date(2024, 1, 2), "version": 2, "summary": "Ceiling corrected.",
             "link": "/blog/example/", "benchmarks": ["Example.*-pls"]},
            {"date": datetime.date(2024, 1, 2), "version": 3, "summary": "Not this version.",
             "link": "/blog/other/", "benchmarks": ["Example.V1-pls"]},
        ]
        payload = self._versioned_payload(changes)
        baseline = self._versioned_payload([])

        versions = payload["benchmarks"][0]["versions"]
        self.assertNotIn("change", versions[0])
        self.assertEqual(versions[1]["change"], {
            "date": "2024-01-02", "summary": "Ceiling corrected.", "link": "/blog/example/"})
        # Without the change keys the payload is the same as with no record; scores are unchanged.
        for version in versions:
            version.pop("change", None)
        self.assertEqual(payload, baseline)
        self.assertTrue(all("change" not in v for v in baseline["benchmarks"][0]["versions"]))

    def test_unsafe_change_link_is_dropped(self):
        payload = self._versioned_payload([
            {"date": datetime.date(2024, 1, 2), "version": 2, "summary": "S.",
             "link": "//example.invalid/x", "benchmarks": ["Example.V1-pls"]}])
        self.assertEqual(payload["benchmarks"][0]["versions"][1]["change"]["link"], "")

    def test_architecture_attaches_to_exact_checkpoint_only(self):
        self.compare_metadata.return_value = {
            'vit_base_patch16_clip_224:openai_ft_in1k': {'architecture_family': 'vision_transformer'},
        }
        models = [
            self._model(1, 'vit_base_patch16_clip_224:openai_ft_in1k', []),
            self._model(2, 'vit_base_patch16_clip_224:openai_ft_in12k_in1k', []),
        ]
        payload = _build_compare_dashboard_payload([], models, 'vision', {})
        self.assertEqual(payload['models'][0]['architecture_family'], 'vision_transformer')
        self.assertEqual(payload['models'][0]['architecture_source'], 'metadata_record')
        self.assertIsNone(payload['models'][1]['architecture_family'])
        self.assertEqual([row['id'] for row in payload['models']], [1, 2])

    def test_dashboard_includes_documented_filter_tags(self):
        tags = {
            "parameter_count": 25000000,
            "supervision": "supervised",
            "training_data": "ImageNet",
        }
        self.compare_metadata.return_value = {"checkpoint": tags}
        payload = _build_compare_dashboard_payload(
            [], [self._model(1, " Checkpoint", [])], "vision", {})
        self.compare_metadata.assert_called_once_with("vision")
        for key, value in tags.items():
            self.assertEqual(payload["models"][0][key], value)

    def test_model_metadata_uses_ids_when_names_collide(self):
        models = [
            self._model(1, "same-name", []),
            self._model(2, "same-name", []),
        ]
        metadata = _build_model_metadata(models, "vision")
        self.assertEqual(set(metadata), {"1", "2"})
        self.assertEqual(metadata["1"]["name"], "same-name")
        self.assertEqual(metadata["2"]["name"], "same-name")

    def test_language_benchmarks_use_language_domain_groups(self):
        benchmarks = [
            self._benchmark("average_language", children=2),
            self._benchmark(
                "neural_language", parent="average_language", children=1
            ),
            self._benchmark("ExampleLanguage", parent="neural_language"),
            self._benchmark("engineering_language", children=1),
            self._benchmark("SyntaxGym", parent="engineering_language"),
        ]

        mapping = _build_benchmark_domain_map(benchmarks)

        self.assertEqual(mapping["ExampleLanguage_v0"], "Neural")
        self.assertEqual(mapping["SyntaxGym_v0"], "Engineering")

    @patch("benchmarks.views.compare.render")
    @patch("benchmarks.views.compare.get_context")
    def test_compare_view_references_dashboard_data_endpoint(self, get_context, render):
        benchmarks = [self._benchmark("average_vision")]
        models = [self._model(7, "example", [])]
        get_context.return_value = {
            "benchmarks": benchmarks,
            "models": models,
            "comparison_data": "[]",
        }
        from django.http import HttpResponse

        sentinel = HttpResponse()
        render.return_value = sentinel

        from benchmarks.views.compare import view

        # A logged-in request: the page cache of anonymous visitors does not take part.
        response = view(SimpleNamespace(user=SimpleNamespace(is_authenticated=True)), "vision")

        self.assertIs(response, sentinel)
        context = render.call_args.args[2]
        metadata = json.loads(context["model_metadata"])
        self.assertEqual(context["compare_dashboard_data_url"], "/vision/compare/data/")
        self.assertEqual(context["comparison_data"], "[]")
        self.assertEqual(metadata["7"]["name"], "example")

    @patch("benchmarks.views.compare.get_datetime_range")
    @patch("benchmarks.views.compare.get_context")
    def test_dashboard_data_endpoint_returns_payload(self, get_context, get_datetime_range):
        benchmarks = [self._benchmark("average_vision")]
        models = [self._model(7, "example", [])]
        get_context.return_value = {
            "benchmarks": benchmarks,
            "models": models,
            "comparison_data": "[]",
        }
        get_datetime_range.return_value = {
            "min": "2020-08-27T00:00:00+00:00",
            "max": "2026-08-02T00:00:00+00:00",
        }

        from benchmarks.views.compare import dashboard_data

        from django.core.cache import cache
        from django.test import RequestFactory

        cache.clear()  # the endpoint is page-cached
        response = dashboard_data(RequestFactory().get("/vision/compare/data/"), "vision")
        payload = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["models"][0]["id"], 7)
        self.assertEqual(payload["domain"], "vision")


class TestCompareDashboardDataConditionalGet(SimpleTestCase):
    """The data endpoint sends an ETag of its body and answers 304 to the same ETag."""

    def setUp(self):
        from django.core.cache import cache

        self.cache = cache
        cache.clear()
        self.addCleanup(cache.clear)
        patcher = patch("benchmarks.views.compare_models.get_compare_metadata", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("benchmarks.views.compare.get_datetime_range", return_value={
            "min": "2020-08-27T00:00:00+00:00",
            "max": "2026-08-02T00:00:00+00:00",
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("benchmarks.views.compare.get_context")
        self.get_context = patcher.start()
        self.addCleanup(patcher.stop)
        self.set_models("example")

    def set_models(self, name):
        benchmark = SimpleNamespace(
            benchmark_type_id="average_vision", identifier="average_vision_v0", version=0,
            parent=None, number_of_all_children=0, short_name="average_vision",
            root_parent="average_vision", benchmark_id=1,
        )
        model = SimpleNamespace(model_id=7, name=name, rank=1, timestamp=None, scores=[],
                                user={"display_name": "Researcher"})
        self.get_context.return_value = {"benchmarks": [benchmark], "models": [model],
                                         "comparison_data": "[]"}

    def get(self, etag=None, gzip=False, user=None, **params):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        from benchmarks.views.compare import dashboard_data

        headers = {}
        if etag:
            headers["HTTP_IF_NONE_MATCH"] = etag
        if gzip:
            headers["HTTP_ACCEPT_ENCODING"] = "gzip"
        request = RequestFactory().get("/vision/compare/data/", params, **headers)
        request.user = user or AnonymousUser()
        return dashboard_data(request, "vision")

    def test_same_payload_gets_304_and_keeps_revalidation(self):
        first = self.get()
        self.assertEqual(first.status_code, 200)
        etag = first["ETag"]
        self.assertTrue(etag)
        self.assertIn("max-age=0", first["Cache-Control"])
        repeat = self.get(etag=etag)
        self.assertEqual(repeat.status_code, 304)
        self.assertEqual(repeat.content, b"")
        self.assertEqual(repeat["ETag"], etag)
        self.assertIn("max-age=0", repeat["Cache-Control"])

    def test_gzip_body_has_its_own_etag_and_gets_304(self):
        plain = self.get()
        packed = self.get(gzip=True)
        self.assertEqual(packed["Content-Encoding"], "gzip")
        self.assertNotEqual(packed["ETag"], plain["ETag"])
        self.assertEqual(self.get(etag=packed["ETag"], gzip=True).status_code, 304)
        self.assertEqual(self.get(etag=plain["ETag"], gzip=True).status_code, 200)

    def test_refreshed_payload_gets_a_new_etag_and_the_full_body(self):
        old = self.get()
        self.set_models("renamed")
        # Until the cache is cleared, the cached payload and its ETag stay.
        self.assertEqual(self.get(etag=old["ETag"]).status_code, 304)
        self.cache.clear()  # what refresh_cache does to this page cache
        new = self.get(etag=old["ETag"])
        self.assertEqual(new.status_code, 200)
        self.assertNotEqual(new["ETag"], old["ETag"])
        self.assertEqual(json.loads(new.content)["models"][0]["name"], "renamed")

    def test_user_view_request_is_not_served_from_cache_and_matches_only_its_own_body(self):
        anonymous = self.get()
        self.set_models("only-fresh")
        user = SimpleNamespace(is_authenticated=True)
        fresh = self.get(etag=anonymous["ETag"], user=user, user_view="true")
        self.assertEqual(fresh.status_code, 200)
        self.assertEqual(json.loads(fresh.content)["models"][0]["name"], "only-fresh")
        self.assertNotEqual(fresh["ETag"], anonymous["ETag"])
        # The anonymous page cache is not changed by the user_view request.
        self.assertEqual(json.loads(self.get().content)["models"][0]["name"], "example")


class TestComparePageCache(SimpleTestCase):
    """The compare page shell: cached for anonymous visitors only, purged by refresh_cache."""

    def setUp(self):
        from django.core.cache import cache

        self.cache = cache
        cache.clear()
        self.addCleanup(cache.clear)
        self.renders = 0
        patcher = patch("benchmarks.views.compare.get_context", side_effect=self.context)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The body names the render and who it was for; the template is not part of this test.
        patcher = patch("benchmarks.views.compare.render", side_effect=self.render)
        patcher.start()
        self.addCleanup(patcher.stop)

    def context(self, **kwargs):
        self.renders += 1
        model = SimpleNamespace(model_id=7, name="render-%d" % self.renders, rank=1, timestamp=None,
                                scores=[], user={"display_name": "Researcher"})
        return {"benchmarks": [], "models": [model], "comparison_data": "[]"}

    def render(self, request, template, context):
        from django.http import HttpResponse

        name = json.loads(context["model_metadata"])["7"]["name"]
        who = "user-%s" % request.user.pk if request.user.is_authenticated else "anonymous"
        return HttpResponse("%s %s %s" % (template, name, who))

    def response(self, user=None, **params):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        from benchmarks.views.compare import view

        request = RequestFactory().get("/vision/compare/", params)
        request.user = user or AnonymousUser()
        return view(request, "vision")

    def get(self, user=None, **params):
        return self.response(user, **params).content.decode()

    def test_browsers_revalidate_and_the_server_keeps_five_minutes(self):
        import time

        from django.utils.cache import get_max_age

        for user in (None, self.user(5)):
            response = self.response(user)
            self.assertEqual(get_max_age(response), 0)
            self.assertFalse(response.has_header("Expires"))
        cached = self.response()  # from the server cache: the same browser headers
        self.assertEqual(get_max_age(cached), 0)
        self.assertFalse(cached.has_header("Expires"))
        self.assertEqual(self.renders, 2)
        page_keys = [key for key in self.cache._cache if "cache_page" in key]
        self.assertTrue(page_keys)
        left = max(self.cache._expire_info[key] for key in page_keys) - time.time()
        self.assertTrue(250 < left <= 300, left)

    def user(self, pk):
        return SimpleNamespace(pk=pk, is_authenticated=True)

    def test_anonymous_visitors_share_one_cached_render(self):
        first = self.get()
        self.assertEqual(first, "benchmarks/compare.html render-1 anonymous")
        self.assertEqual(self.get(), first)
        self.assertEqual(self.renders, 1)

    def test_logged_in_user_never_gets_the_cached_anonymous_page(self):
        self.get()
        self.assertEqual(self.get(user=self.user(5)), "benchmarks/compare.html render-2 user-5")
        self.assertEqual(self.get(user=self.user(5), user_view="true"),
                         "benchmarks/compare.html render-3 user-5")
        self.assertEqual(self.renders, 3)

    def test_anonymous_visitor_never_gets_a_logged_in_page(self):
        self.assertEqual(self.get(user=self.user(5)), "benchmarks/compare.html render-1 user-5")
        self.assertEqual(self.get(), "benchmarks/compare.html render-2 anonymous")
        self.get(user=self.user(6))
        self.assertEqual(self.get(), "benchmarks/compare.html render-2 anonymous")

    def test_model_filter_addresses_are_cached_apart(self):
        plain = self.get()
        filtered = self.get(models="7,8", model_mode="include")
        self.assertNotEqual(filtered, plain)
        self.assertEqual(self.get(models="7,8", model_mode="include"), filtered)
        self.assertEqual(self.get(), plain)
        self.assertEqual(self.renders, 2)

    def test_refresh_cache_purges_the_page(self):
        import fnmatch

        from django.test import RequestFactory, override_settings

        from benchmarks.utils import refresh_cache

        locmem = self.cache

        class Client:
            """The Redis calls of invalidate_domain_cache, on the test's local memory cache."""

            def scan_iter(self, match="*", count=None):
                return [key for key in list(locmem._cache) if fnmatch.fnmatch(key, match)]

            def delete(self, *keys):
                for key in keys:
                    key = key.decode() if isinstance(key, bytes) else key
                    locmem._cache.pop(key, None)
                    locmem._expire_info.pop(key, None)
                return len(keys)

            def __getattr__(self, name):
                return lambda *args, **kwargs: None

        backend = SimpleNamespace(client=SimpleNamespace(get_client=lambda write=True: Client()),
                                  get=locmem.get, set=locmem.set)
        self.assertEqual(self.get(), "benchmarks/compare.html render-1 anonymous")
        self.assertEqual(self.get(), "benchmarks/compare.html render-1 anonymous")
        self.assertTrue(any("cache_page" in key for key in locmem._cache))
        with override_settings(CACHE_REFRESH_TOKEN="page-cache-test-token"), \
                patch("benchmarks.utils.caches", {"redis": backend}), \
                patch("benchmarks.views.leaderboard.get_ag_grid_context", return_value={}):
            response = refresh_cache(RequestFactory().get("/refresh_cache/vision/", {"token": "page-cache-test-token"}),
                                     domain="vision")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(any("cache_page" in key for key in locmem._cache))
        self.assertEqual(self.get(), "benchmarks/compare.html render-2 anonymous")


class TestTemplateComments(SimpleTestCase):
    """A Django {# #} comment ends on its own line; one over two lines renders as page text."""

    def test_no_template_comment_spans_lines(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / "templates"
        faults = []
        for template in sorted(root.rglob("*.html")):
            for number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), 1):
                rest = line
                while "{#" in rest:
                    rest = rest[rest.index("{#") + 2:]
                    if "#}" not in rest:
                        faults.append("%s:%d" % (template.relative_to(root), number))
                        break
                    rest = rest[rest.index("#}") + 2:]
        self.assertEqual(faults, [], "Use {% comment %} for a comment over more lines")
