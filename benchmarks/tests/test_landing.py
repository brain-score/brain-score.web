import math
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings

from benchmarks.views.landing import PCA_BENCHMARKS, build_benchmark_space


def _model(model_id, values, rank=None):
    scores = [
        {"benchmark_type_id": identifier, "score_ceiled": value}
        for (identifier, _), value in zip(PCA_BENCHMARKS, values)
    ]
    scores.append({"benchmark_type_id": "average_vision", "score_ceiled": sum(values) / len(values)})
    return SimpleNamespace(
        model_id=model_id,
        name=f"model-{model_id}",
        rank=rank or model_id,
        scores=scores,
        submitter={"display_name": "Test Researcher"},
        timestamp=None,
    )


class BenchmarkSpaceTests(SimpleTestCase):
    def test_projects_complete_models_onto_three_components(self):
        models = [
            _model(1, [0.20, 0.24, 0.30, 0.35, 0.40]),
            _model(2, [0.23, 0.28, 0.31, 0.39, 0.42]),
            _model(3, [0.31, 0.25, 0.38, 0.44, 0.36]),
            _model(4, [0.37, 0.34, 0.45, 0.48, 0.50]),
            _model(5, [0.42, 0.39, 0.40, 0.52, 0.47]),
            _model(6, [0.48, 0.45, 0.54, 0.58, 0.56]),
        ]

        projection = build_benchmark_space(models)

        self.assertEqual(len(projection["points"]), len(models))
        self.assertEqual(projection["benchmarks"], ["V1", "V2", "V4", "IT", "Behavior"])
        self.assertTrue(all(math.isfinite(point["x"]) for point in projection["points"]))
        self.assertTrue(all(math.isfinite(point["y"]) for point in projection["points"]))
        self.assertTrue(all(math.isfinite(point["z"]) for point in projection["points"]))
        self.assertEqual(len(projection["variance"]), 3)
        self.assertGreater(projection["variance"][0], 0)
        self.assertGreaterEqual(projection["variance"][0], projection["variance"][1])
        self.assertGreaterEqual(projection["variance"][1], projection["variance"][2])

    def test_excludes_models_without_complete_nonzero_branch_scores(self):
        complete = _model(1, [0.20, 0.24, 0.30, 0.35, 0.40])
        second = _model(2, [0.25, 0.29, 0.36, 0.41, 0.46])
        third = _model(3, [0.32, 0.37, 0.42, 0.48, 0.52])
        incomplete = _model(4, [0.35, 0.39, 0, 0.50, 0.55])

        projection = build_benchmark_space([complete, second, third, incomplete])

        self.assertEqual([point["id"] for point in projection["points"]], [1, 2, 3])

    def test_reports_leaf_benchmark_completion_counts(self):
        models = [
            _model(1, [0.20, 0.24, 0.30, 0.35, 0.40]),
            _model(2, [0.25, 0.29, 0.36, 0.41, 0.46]),
            _model(3, [0.32, 0.37, 0.42, 0.48, 0.52]),
        ]
        models[0].scores += [
            {"benchmark_type_id": "leaf-a", "score_ceiled": "0"},
            {"benchmark_type_id": "leaf-b", "score_ceiled": "X"},
        ]
        models[1].scores += [
            {"benchmark_type_id": "leaf-a", "score_ceiled": ".3"},
            {"benchmark_type_id": "leaf-b", "score_ceiled": ".4"},
        ]

        projection = build_benchmark_space(models, {"leaf-a", "leaf-b"})

        self.assertEqual([point["completed"] for point in projection["points"]], [1, 2, 0])
        self.assertEqual(projection["benchmark_total"], 2)
        self.assertEqual(projection["points"][0]["behavior"], 0.40)


class LandingPageTests(SimpleTestCase):
    @patch("benchmarks.views.landing.landing_context")
    def test_homepage_exposes_dashboard_entry_points(self, context):
        context.return_value = {
            "comparison_data": "[]",
            "news_items": [],
            "recent_models": [],
            "leaderboard_models": [],
            "benchmark_space": {"points": [], "variance": [0, 0, 0], "benchmarks": []},
            "public_model_count": None,
            "benchmark_count": None,
        }

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Latest updates")
        self.assertContains(response, "The 2D benchmark space")
        self.assertContains(response, 'data-space-mode="2d"')
        self.assertContains(response, "Compare benchmarks")
        self.assertContains(response, "Compare models")
        self.assertContains(response, "Run locally")


HOME_PARTIALS = (
    "_home_hero", "_home_activity", "_home_onboarding", "_home_new_this_month", "_home_map",
    "_home_leaderboard", "_home_compare", "_home_quotes", "_home_blog", "_home_participate",
)
OPTIONAL_PARTIALS = ("_home_new_this_month", "_home_quotes", "_home_blog")
TEMPLATES = Path(__file__).resolve().parent.parent / "templates" / "benchmarks" / "home"
CSS = Path(__file__).resolve().parents[2] / "static" / "benchmarks" / "css"


class HomePartialTests(SimpleTestCase):
    def test_each_partial_renders_with_an_empty_context(self):
        for name in HOME_PARTIALS:
            with self.subTest(partial=name):
                render_to_string(f"benchmarks/home/{name}.html", {})

    def test_optional_partials_render_nothing_while_their_keys_are_empty(self):
        for name in OPTIONAL_PARTIALS:
            for context in ({}, {"new_this_month": [], "quotes": [], "blog_posts": []}):
                with self.subTest(partial=name, context=context):
                    self.assertEqual(render_to_string(f"benchmarks/home/{name}.html", context).strip(), "")

    def test_optional_partials_render_their_items(self):
        html = render_to_string("benchmarks/home/_home_new_this_month.html", {
            "new_this_month": [{"kind": "benchmark", "name": "Example2026", "url": "/b/", "date": None}]})
        self.assertIn("Example2026", html)
        html = render_to_string("benchmarks/home/_home_quotes.html", {
            "quotes": [{"quote": "Useful.", "name": "A Researcher", "institution": None,
                        "photo": None, "initials": "AR"}]})
        self.assertIn("Useful.", html)
        self.assertIn("AR", html)
        html = render_to_string("benchmarks/home/_home_blog.html", {
            "blog_posts": [{"title": "A post", "url": "/blog/a-post/", "date": None, "summary": None}]})
        self.assertIn('href="/blog/a-post/"', html)

    def test_partials_hold_no_inline_style(self):
        for path in TEMPLATES.glob("_home_*.html"):
            with self.subTest(partial=path.name):
                self.assertNotIn("style=", path.read_text())

    def test_no_direction_overrides_a_brand_token(self):
        for path in (CSS / "designs").glob("*.sass"):
            with self.subTest(direction=path.name):
                self.assertIsNone(re.search(r"^\s*--brand-[\w-]*\s*:", path.read_text(), re.M))


@patch("benchmarks.views.landing.landing_context", return_value={})
class DesignSwitchTests(SimpleTestCase):
    def _design(self, query):
        html = self.client.get("/" + query).content.decode()
        return re.search(r'<html[^>]*data-design="([^"]+)"', html).group(1)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "x"))
    def test_parameter_is_ignored_with_the_switch_off(self, _):
        self.assertEqual(self._design(""), "dashboard")
        self.assertEqual(self._design("?design=x"), "dashboard")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "x"))
    def test_parameter_is_honoured_with_the_switch_on(self, _):
        self.assertEqual(self._design("?design=x"), "x")

    @override_settings(DEBUG=True, HOME_DESIGN_SWITCH=False)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "x"))
    def test_parameter_is_honoured_in_debug(self, _):
        self.assertEqual(self._design("?design=x"), "x")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_unknown_name_falls_back_to_the_default(self, _):
        self.assertEqual(self._design("?design=nope"), "dashboard")
        self.assertEqual(self._design("?design=stub"), "dashboard")
