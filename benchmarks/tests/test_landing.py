import math
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings

from benchmarks.public_names import public_display_name
from benchmarks.tests.home_cache_fakes import FakeHomeCache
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
            for context in ({}, {"new_this_month": {}, "quotes": [], "blog_posts": []}):
                with self.subTest(partial=name, context=context):
                    self.assertEqual(render_to_string(f"benchmarks/home/{name}.html", context).strip(), "")

    def test_optional_partials_render_their_items(self):
        html = render_to_string("benchmarks/home/_home_new_this_month.html", {
            "new_this_month": {"title": "New in the last 30 days", "contributors": [],
                               "contributors_hidden": 0, "total": 1, "more_models": None,
                               "more_benchmarks": None,
                               "items": [{"kind": "benchmark", "name": "Example2026",
                                          "domain": None, "url": "/b/", "date": None}]}})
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
    """Contract: production has "lab" on the homepage; the switch gates the alternatives."""

    def _design(self, query, path="/"):
        html = self.client.get(path + query).content.decode()
        return re.search(r'<html[^>]*data-design="([^"]+)"', html).group(1)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    def test_production_homepage_is_lab(self, _):
        from django.conf import settings
        self.assertEqual(settings.HOME_DEFAULT_DESIGN, "lab")
        self.assertEqual(self._design(""), "lab")
        self.assertEqual(self._design("", path="//"), "lab")  # the second homepage route

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "lab", "x"))
    def test_parameter_is_ignored_with_the_switch_off(self, _):
        for query in ("?design=x", "?design=dashboard", "?design=default", "?design=nope", "?design="):
            with self.subTest(query=query):
                self.assertEqual(self._design(query), "lab")
                self.assertEqual(self._design(query, path="/faq/"), "default")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "lab", "x"))
    def test_parameter_is_honoured_with_the_switch_on(self, _):
        self.assertEqual(self._design("?design=x"), "x")
        self.assertEqual(self._design("?design=dashboard"), "dashboard")
        self.assertEqual(self._design("?design=default"), "default")

    @override_settings(DEBUG=True, HOME_DESIGN_SWITCH=False)
    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "lab", "x"))
    def test_parameter_is_honoured_in_debug(self, _):
        self.assertEqual(self._design("?design=x"), "x")
        self.assertEqual(self._design("?design=default"), "default")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_unknown_name_gives_lab_with_the_switch_on(self, _):
        for query in ("?design=nope", "?design=stub", "?design=editorial", "?design=", ""):
            with self.subTest(query=query):
                self.assertEqual(self._design(query), "lab")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    def test_the_setting_rolls_the_homepage_back(self, _):
        with override_settings(HOME_DEFAULT_DESIGN="default"):
            self.assertEqual(self._design(""), "default")
            self.assertEqual(self._design("?design=lab"), "default")
        with override_settings(HOME_DEFAULT_DESIGN="dashboard"):
            self.assertEqual(self._design(""), "dashboard")
            self.assertEqual(self._design("", path="/faq/"), "default")

    @patch("benchmarks.context_processors.DESIGNS", ("dashboard", "lab", "x"))
    def test_no_other_page_takes_a_direction_in_any_state_of_the_switch(self, _):
        for debug, switch in ((False, False), (False, True), (True, False), (True, True)):
            for default in ("lab", "dashboard", "default"):
                with override_settings(DEBUG=debug, HOME_DESIGN_SWITCH=switch, HOME_DEFAULT_DESIGN=default):
                    for query in ("", "?design=lab", "?design=dashboard", "?design=x", "?design=default"):
                        with self.subTest(debug=debug, switch=switch, default=default, query=query):
                            self.assertEqual(self._design(query, path="/faq/"), "default")
                            self.assertEqual(self._design(query, path="/sponsors/"), "default")

    def test_the_homepage_data_and_its_cache_hold_no_direction_and_no_mode(self, _):
        """The shared landing cache stores data only. The direction comes from the context
        processor on each request and the mode from the browser, so no cached value depends
        on either. The homepage view has no page cache."""
        import inspect
        from benchmarks import home_cache
        from benchmarks.views import activity, landing
        for module in (home_cache, landing, activity):
            source = inspect.getsource(module)
            with self.subTest(module=module.__name__):
                for word in ("site_design", "HOME_DEFAULT_DESIGN", "HOME_DESIGN_SWITCH",
                             "data-design", "data-mode", "brainscore-lab-mode", "cache_page"):
                    self.assertNotIn(word, source)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    def test_an_invalid_setting_falls_back_to_the_default_look(self, _):
        from django.conf import settings
        for value in ("nope", "", None, "LAB", 3, ("lab",)):
            with self.subTest(value=value), override_settings(HOME_DEFAULT_DESIGN=value):
                self.assertEqual(self._design(""), "default")
        with override_settings():
            del settings.HOME_DEFAULT_DESIGN
            self.assertEqual(self._design(""), "default")


class DesignAndPageCacheTests(SimpleTestCase):
    """The anonymous page cache (benchmarks.utils.cache_page_for_anonymous: explore, model,
    compare) and the public one (leaderboard) store rendered HTML. A cached page must not
    depend on the direction: a page other than the homepage never takes one, so a preview
    request with the switch on cannot leave a direction in the cache."""

    CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                         "LOCATION": "design-page-cache-test"}}

    def _cached_page(self, decorator):
        from django.contrib.auth.models import AnonymousUser
        from django.shortcuts import render
        from django.test import RequestFactory
        from django.urls import resolve
        calls = []

        @decorator
        def page(request):
            calls.append(request.get_full_path())
            return render(request, "benchmarks/base.html", {})

        def get(path):
            request = RequestFactory().get(path)
            request.user = AnonymousUser()
            request.resolver_match = resolve(request.path)
            return page(request).content.decode(), len(calls)
        return get

    def _decorators(self):
        from benchmarks.utils import cache_page_for_anonymous, cache_page_for_public_only
        return {"anonymous": cache_page_for_anonymous(300), "public": cache_page_for_public_only(300)}

    def test_a_preview_request_leaves_no_direction_in_a_cached_page(self):
        from django.core.cache import cache
        for name, decorator in self._decorators().items():
            for path in ("/vision/explore/?design=lab", "/vision/compare/?design=dashboard",
                         "/model/vision/1?design=lab", "/vision/explore/"):
                with self.subTest(cache=name, path=path), override_settings(CACHES=self.CACHE):
                    cache.clear()
                    get = self._cached_page(decorator)
                    with override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True):
                        warm, renders = get(path)
                    self.assertEqual(renders, 1)
                    with override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False):
                        cold, renders = get(path)
                    self.assertEqual(renders, 1)  # the second response came from the cache
                    for html in (warm, cold):
                        self.assertEqual(re.findall(r'data-design="([^"]*)"', html), ["default"])
                        for part in ("data-mode", "brainscore-lab-mode", "landing-mode-toggle"):
                            self.assertNotIn(part, html)

    def test_the_homepage_has_no_page_cache(self):
        """The homepage takes a direction, so its HTML must never be in a page cache: the
        view is a plain class and each GET renders."""
        import inspect
        from django.core.cache import cache
        from benchmarks.views import landing
        self.assertNotIn("cache_page", inspect.getsource(landing))
        with override_settings(CACHES=self.CACHE), \
                patch("benchmarks.views.landing.landing_context", return_value={}) as context:
            cache.clear()
            with override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True):
                first = self.client.get("/?design=dashboard").content.decode()
            with override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False):
                second = self.client.get("/?design=dashboard").content.decode()
            self.assertEqual(context.call_count, 2)
            self.assertIn('data-design="dashboard"', first)
            self.assertIn('data-design="lab"', second)
            self.assertEqual([key for key in cache._cache if "cache_page" in key or "cache_header" in key], [])


# What the direction "lab" adds for its two modes; no other page may hold one of these.
MODE_PARTS = ("data-mode", "brainscore-lab-mode", "landing-mode-toggle")
# Pages that are not the homepage and render without a database in these tests.
OTHER_PAGES = ("/faq/", "/sponsors/")


@patch("benchmarks.views.landing.landing_context", return_value={})
class DesignDirectionTests(SimpleTestCase):
    """Each registered direction: its files exist, and the homepage and a shell page render."""

    def _html(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_two_directions_are_registered(self, _):
        from benchmarks.context_processors import DEFAULT_DESIGN, DESIGNS, HOME_URL_NAMES
        from django.urls import resolve
        self.assertEqual(DESIGNS, ("dashboard", "lab"))
        self.assertEqual(DEFAULT_DESIGN, "default")
        self.assertNotIn(DEFAULT_DESIGN, DESIGNS)
        self.assertIn(resolve("/").url_name, HOME_URL_NAMES)
        self.assertNotIn(resolve("/faq/").url_name, HOME_URL_NAMES)

    def test_no_stylesheet_selects_the_default_value(self, _):
        from benchmarks.context_processors import DEFAULT_DESIGN
        for path in CSS.rglob("*.sass"):
            with self.subTest(stylesheet=path.name):
                self.assertNotIn(f'[data-design="{DEFAULT_DESIGN}"]', path.read_text())
                self.assertNotIn(f"[data-design={DEFAULT_DESIGN}]", path.read_text())

    def test_each_direction_has_a_stylesheet_and_each_graphic_a_direction(self, _):
        from benchmarks.context_processors import DESIGNS
        main = (CSS / "main.sass").read_text()
        for name in DESIGNS:
            with self.subTest(direction=name):
                self.assertIn(f'[data-design="{name}"]', (CSS / "designs" / f"_{name}.sass").read_text())
                self.assertIn(f'@import "designs/{name}"', main)
        self.assertLess(main.index('@import "app-shell"'), main.index('@import "designs/'))
        for path in (TEMPLATES / "hero").glob("*.html"):
            with self.subTest(graphic=path.name):
                self.assertIn(path.stem.lstrip("_"), DESIGNS)
                self.assertNotIn("style=", path.read_text())

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_each_direction_renders_the_homepage_and_no_other_page(self, _):
        from benchmarks.context_processors import DESIGNS
        for name in DESIGNS:
            with self.subTest(direction=name):
                home = self._html(f"/?design={name}")
                self.assertIn(f'data-design="{name}"', home)
                self.assertIn("landing-hero__art", home)
                self.assertEqual(home.count("home-motion.js"), 1)
                if name != "dashboard":
                    self.assertIn(f"landing-hero__graphic--{name}", home)
                else:
                    self.assertNotIn("landing-hero__graphic", home)
                # a direction exists on the homepage only: a shell page ignores the parameter
                self._assert_default_look(f"/faq/?design={name}", homepage=False)
                self.assertIn("app-shell-page", self._html(f"/faq/?design={name}"))

    def _assert_default_look(self, path, homepage):
        html = self._html(path)
        self.assertEqual(re.findall(r'data-design="([^"]*)"', html), ["default"])
        self.assertNotIn("home-motion.js", html)
        self.assertNotIn("landing-hero__graphic", html)
        for part in MODE_PARTS:  # no mode attribute, no mode script, no mode button
            self.assertNotIn(part, html)
        if homepage:
            self.assertIn("landing-hero__art", html)

    def _assert_lab_homepage(self, path):
        html = self._html(path)
        # the browser sets the mode: the server writes no data-mode attribute
        self.assertEqual(re.findall(r"<html[^>]*>", html), ['<html lang="en" data-design="lab">'])
        self.assertEqual(html.count("home-motion.js"), 1)
        self.assertIn("landing-hero__graphic--lab", html)
        self.assertEqual(html.count("<script>"), html.count("</script>") - html.count("<script "))
        self.assertEqual(html.count("localStorage.getItem('brainscore-lab-mode')"), 1)
        self.assertEqual(html.count("setAttribute('data-mode', mode)"), 1)
        # light is the default: with no stored choice the script sets light, and it does not
        # read the system setting
        self.assertEqual(html.count("if (mode !== 'dark' && mode !== 'light') { mode = 'light'; }"), 1)
        self.assertNotIn("prefers-color-scheme", html)
        # before the stylesheet, so the first paint has the mode
        self.assertLess(html.index("brainscore-lab-mode"), html.index("main.sass"))
        self.assertEqual(len(re.findall(r'<button class="landing-mode-toggle"[^>]* hidden>', html)), 1)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    def test_production_renders_the_lab_homepage_for_each_parameter(self, _):
        from benchmarks.context_processors import DEFAULT_DESIGN, DESIGNS
        self._assert_lab_homepage("/")
        for name in DESIGNS + (DEFAULT_DESIGN, "nope", ""):
            with self.subTest(parameter=name):
                self._assert_lab_homepage(f"/?design={name}")

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False)
    def test_production_renders_the_default_look_on_each_other_page(self, _):
        from benchmarks.context_processors import DEFAULT_DESIGN, DESIGNS
        for page in OTHER_PAGES:
            self._assert_default_look(page, homepage=False)
            for name in DESIGNS + (DEFAULT_DESIGN, "nope"):
                with self.subTest(page=page, parameter=name):
                    self._assert_default_look(f"{page}?design={name}", homepage=False)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_switch_on_keeps_lab_as_the_homepage_and_default_as_an_alternative(self, _):
        for path in ("/", "/?design=nope", "/?design=editorial"):
            self._assert_lab_homepage(path)
        self._assert_default_look("/?design=default", homepage=True)
        for path in ("/faq/", "/faq/?design=nope", "/faq/?design=editorial", "/faq/?design=default"):
            self._assert_default_look(path, homepage=False)

    @override_settings(DEBUG=True, HOME_DESIGN_SWITCH=False)
    def test_debug_without_a_name_renders_the_lab_homepage(self, _):
        self._assert_lab_homepage("/")
        self._assert_default_look("/faq/", homepage=False)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=False, HOME_DEFAULT_DESIGN="default")
    def test_the_rollback_setting_renders_the_default_look(self, _):
        self._assert_default_look("/", homepage=True)
        self._assert_default_look("/?design=lab", homepage=True)
        self._assert_default_look("/faq/", homepage=False)

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_the_mode_exists_only_on_the_lab_homepage(self, _):
        self._assert_lab_homepage("/?design=lab")
        for path in ("/?design=dashboard", "/?design=default", "/faq/?design=lab", "/faq/",
                     "/sponsors/?design=lab"):
            with self.subTest(path=path):
                html = self._html(path)
                for part in MODE_PARTS:
                    self.assertNotIn(part, html)

    def test_the_mode_has_one_storage_key_and_one_stylesheet(self, _):
        script = (CSS.parent / "js" / "home-motion.js").read_text()
        self.assertIn("var MODE_KEY = 'brainscore-lab-mode';", script)
        self.assertIn("'brainscore-lab-mode'", (TEMPLATES.parent / "landing_page.html").read_text())
        lab = (CSS / "designs" / "_lab.sass").read_text()
        self.assertIn('[data-design="lab"][data-mode="dark"]', lab)
        # light is the default, also without script: only a stored choice of dark gives the dark
        # mode, so no stylesheet and no script reads the system setting for it
        hero = (CSS / "designs" / "_lab_hero.sass").read_text()
        self.assertIn('[data-design="lab"][data-mode="dark"]', hero)
        for text in (lab, hero, script, (TEMPLATES.parent / "landing_page.html").read_text()):
            self.assertNotIn("prefers-color-scheme", text)
            self.assertNotIn(":not([data-mode])", text)
        self.assertNotIn("matchMedia", script)
        for path in CSS.rglob("*.sass"):
            if path.name not in ("_lab.sass", "_lab_hero.sass"):
                with self.subTest(stylesheet=path.name):
                    self.assertNotIn("data-mode", path.read_text())

    @override_settings(DEBUG=False, HOME_DESIGN_SWITCH=True)
    def test_the_lab_hero_is_one_graphic_without_a_variant(self, _):
        import benchmarks.context_processors as processors
        for name in ("HERO_VARIANTS", "DEFAULT_HERO", "hero_variant"):
            self.assertFalse(hasattr(processors, name))
        self.assertNotIn("site_hero", processors.site_design(None))
        home = self._html("/?design=lab")
        self.assertEqual(re.findall(r'class="(landing-hero__graphic[^"]*)"', home),
                         ["landing-hero__graphic landing-hero__graphic--lab"])
        self.assertEqual(home.count("<svg viewBox="), 1)
        # a ?hero= parameter selects nothing
        graphic = home[home.index('<div class="landing-hero__graphic'):home.index("</svg>")]
        other = self._html("/?design=lab&hero=b")
        self.assertEqual(other[other.index('<div class="landing-hero__graphic'):other.index("</svg>")], graphic)
        self.assertEqual(sorted(path.name for path in (TEMPLATES / "hero").glob("*.html")), ["_lab.html"])
        for text in (graphic, (CSS / "designs" / "_lab_hero.sass").read_text()):
            for part in ("hero-front", "hero-bridge", "hero-level", "site_hero", "graphic--lab-"):
                self.assertNotIn(part, text)

    def test_each_cell_of_the_lab_graphic_has_its_dots_and_its_levels(self, _):
        graphic = (TEMPLATES / "hero" / "_lab.html").read_text()
        dots = re.findall(r'<path id="hero-cell-(\w)" d="[^"]+"/>', graphic)
        levels = re.findall(r"@include lab-cell\((\w), ", (CSS / "designs" / "_lab_hero.sass").read_text())
        self.assertEqual(dots, levels)
        self.assertGreater(len(dots), 0)
        # the predicted map, the recorded map and the dots that agree show the same cells
        self.assertEqual(re.findall(r'{% for cell in "(\w+)" %}', graphic), ["".join(dots)] * 3)

    @staticmethod
    def _lab_brain_group(graphic):
        """The group that holds every part of the brain, and its one transform as a function
        from the coordinates of the outline to the coordinates of the box."""
        group = re.search(r'<g class="hero-head" transform="translate\((-?[\d.]+) (-?[\d.]+)\) scale\(([\d.]+)\)">\n'
                          r'(.*?)\n        </g>\n', graphic, re.S)
        move_x, move_y, scale = (float(number) for number in group.groups()[:3])
        return group.group(4), scale, lambda x, y: (scale * x + move_x, scale * y + move_y)

    def test_the_lab_brain_is_one_outline_inside_the_head_art(self, _):
        """The head art and the graphic share one box (viewBox 670 x 400): the image fills the
        height of the box at its right edge. The brain outline must fill the cranium of that image,
        and each brain part (surface, glow, predicted brain, agreement line) must draw that outline
        inside one group with one transform, so the parts cannot drift apart."""
        import struct
        graphic = (TEMPLATES / "hero" / "_lab.html").read_text()
        parts, scale, to_box = self._lab_brain_group(graphic)
        box_width, box_height = map(int, re.search(r'<svg viewBox="0 0 (\d+) (\d+)"', graphic).groups())
        lab = (CSS / "designs" / "_lab.sass").read_text()
        box = lab[lab.index("  .landing-hero__art, .landing-hero__graphic\n"):lab.index("  .landing-hero__graphic svg\n")]
        self.assertIn(f"aspect-ratio: {box_width} / {box_height}", box)
        art = box[box.index("    img\n"):]
        for rule in ("top: 0", "right: 0", "height: 100%"):
            self.assertIn(rule, art)
        with open(CSS.parent / "img" / "head_art_1.png", "rb") as image:
            width, height = struct.unpack(">II", image.read(24)[16:24])
        left = box_width - box_height * width / height            # the image in the box
        outline = re.search(r'<path id="hero-brain" pathLength="100" d="(M[^"]+Z)"/>', graphic).group(1)
        self.assertNotRegex(outline, r"[a-zA-BD-LN-Y]")              # M, C and Z: absolute points only
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", outline)]
        points = [to_box(x, y) for x, y in zip(numbers[0::2], numbers[1::2])]
        xs, ys = [x for x, _ in points], [y for _, y in points]
        # Measured on head_art_1 in box units: the forehead is most forward at x 336.3 (y 120); the
        # box cuts the crown at its top edge (x 405 to 634) and the back of the head at its right
        # edge (y 28 to 300). The brain fills the cranium with a thin margin and is not cut.
        forehead = 336.3
        self.assertGreater(forehead, left + 0.05 * (box_width - left))
        self.assertTrue(6 <= min(xs) - forehead <= 14, min(xs))          # close behind the forehead
        self.assertTrue(6 <= min(ys) <= 12, min(ys))                     # under the crown
        self.assertTrue(6 <= box_width - max(xs) <= 12, max(xs))         # close to the back of the head
        self.assertLess(max(ys), 0.72 * box_height)                      # above jaw and neck
        self.assertGreater(max(xs) - min(xs), 0.8 * (box_width - left))  # fills the skull
        dots = [float(n) for d in re.findall(r'<path id="hero-cell-\w" d="([^"]+)"/>', graphic)
                for n in re.findall(r"M(-?[\d.]+) (-?[\d.]+)h", d) for n in n]
        dots = [to_box(x, y) for x, y in zip(dots[0::2], dots[1::2])]
        self.assertTrue(all(min(xs) < x < max(xs) for x, _ in dots))
        self.assertTrue(all(min(ys) < y < max(ys) for _, y in dots))
        # the dots keep their size: the scale of the group stays small
        self.assertTrue(1 <= scale <= 1.15, scale)
        for part in ("hero-glow", "hero-lens", "hero-outline", "hero-ring", "hero-ring hero-ring--level"):
            with self.subTest(part=part):
                self.assertEqual(graphic.count(f'<use class="{part}" href="#hero-brain"/>'), 1)
                self.assertEqual(parts.count(f'<use class="{part}" href="#hero-brain"/>'), 1)
        # every part of the brain is in the group, and no other transform moves a part
        for part in ('<path class="hero-sulci"', 'class="hero-map hero-map--model"', 'class="hero-map hero-map--brain"',
                     'class="hero-map hero-map--match"'):
            self.assertEqual(parts.count(part), 1, part)
        self.assertEqual(graphic.count("transform="), 1)
        self.assertEqual(graphic.count("href=\"#hero-"), parts.count("href=\"#hero-"))
        self.assertNotIn("<circle class=\"hero-lens\"", graphic)
        # under reduced motion the agreement line rests at the agreement: its rule must be as
        # strong as the rule of the moving line
        hero = (CSS / "designs" / "_lab_hero.sass").read_text()
        still = hero[hero.index("@media (prefers-reduced-motion: reduce)"):hero.index("@keyframes")]
        self.assertIn("    .hero-ring.hero-ring--level\n      stroke-dashoffset: calc(101px - 101px * var(--a0))", still)
        self.assertIn("&.hero-ring--level", hero[:hero.index("@media (prefers-reduced-motion: reduce)")])

    def test_the_lab_stimulus_paths_are_mirror_image_curves_on_the_level_of_the_brain(self, _):
        """The network, the predicted brain and the recorded brain lie on one level line. The
        stimulus is between the network and the brain, and its two paths are smooth curves and
        mirror images: one ends on the top node of the input layer, the other on the outline of the
        brain."""
        graphic = (TEMPLATES / "hero" / "_lab.html").read_text()
        hero = (CSS / "designs" / "_lab_hero.sass").read_text()
        outline = re.search(r'<path id="hero-brain" pathLength="100" d="(M[^"]+Z)"/>', graphic).group(1)
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", outline)]
        points = list(zip(numbers[0::2], numbers[1::2]))
        _, group_scale, to_box = self._lab_brain_group(graphic)
        curve = []                                                   # points on the outline, in the box
        for start in range(0, len(points) - 3, 3):
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points[start:start + 4]
            for step in range(201):
                t = step / 200
                u = 1 - t
                curve.append(to_box(u ** 3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t ** 3 * x3,
                                    u ** 3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t ** 3 * y3))
        brain_left = min(x for x, _ in curve)
        level = (min(y for _, y in curve) + max(y for _, y in curve)) / 2

        # one level line: the middle of the network and the origin of the predicted brain
        nodes = [(float(x), float(y), float(r)) for x, y, r in re.findall(
            r'<circle class="hero-node hero-node--model" cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"/>', graphic)]
        layers = sorted({x for x, _, _ in nodes})
        self.assertEqual([sum(1 for x, _, _ in nodes if x == layer) for layer in layers], [4, 5, 3])
        heights = [y for _, y, _ in nodes]
        self.assertAlmostEqual((min(heights) + max(heights)) / 2, level, delta=0.5)
        # the predicted brain is a part of the brain group: its origin and its slide are in the
        # coordinates of the outline, so at the end of the slide it lies exactly on the recorded brain
        origin = tuple(map(float, re.search(r"transform-origin: ([\d.]+)px ([\d.]+)px", hero).groups()))
        origin_x, origin_y = to_box(*origin)
        self.assertAlmostEqual(origin_y, level, delta=0.5)
        slides = re.findall(r"transform: translate\((-?[\d.]+)px, (-?[\d.]+)(?:px)?\) scale\(([\d.]+)\)", hero)
        self.assertEqual(len(slides), 2)                             # the rule and the keyframe
        self.assertEqual(len(set(slides)), 1)
        shift, rise, scale = map(float, slides[0])
        self.assertEqual(rise, 0)                                    # the predicted brain slides level
        shift *= group_scale                                         # in box units
        predicted_left = origin_x + shift - scale * (origin_x - brain_left)
        self.assertGreater(predicted_left, max(layers) + nodes[0][2])    # right of the output layer
        # at rest it is left of the face (the tip of the nose of head_art_1 is at x 290.6)
        self.assertLess(origin_x + shift + scale * (origin_x - brain_left), 290)
        self.assertIn("transform: translate(0, 0) scale(1)", hero)   # the slide ends on the recorded brain

        # the two paths: one smooth curve each (one quadratic segment), mirror images about the stimulus
        paths = re.findall(r'<path class="hero-pulse hero-pulse--input" pathLength="100" d="([^"]+)"/>', graphic)
        self.assertEqual(len(paths), 2)
        curves = []
        for path in paths:
            self.assertEqual(graphic.count(f'<path class="hero-wire" d="{path}"/>'), 1)
            match = re.fullmatch(r"M([\d.]+) ([\d.]+)Q([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)", path)
            self.assertIsNotNone(match, path)
            curves.append([float(n) for n in match.groups()])
        left, right = sorted(curves, key=lambda numbers: numbers[4])
        stimulus = float(re.search(r'<text class="hero-label" x="([\d.]+)"', graphic).group(1))
        for index in (0, 2, 4):                                      # start, bend point, end
            self.assertAlmostEqual((left[index] + right[index]) / 2, stimulus, delta=0.05)
            self.assertEqual(left[index + 1], right[index + 1])
        start_x, start_y, bend_x, bend_y, model_x, model_y = left
        brain_x, brain_y = right[4:]
        # a path leaves the stimulus sign level and bends down to its end, with no turn back
        self.assertEqual(bend_y, start_y)
        self.assertLess(model_x, bend_x)
        self.assertLess(bend_x, start_x)
        self.assertLess(start_y, model_y)                            # the stimulus is above the level line
        self.assertLess(max(layers), stimulus)                       # and between the network and the brain
        self.assertLess(stimulus, brain_left)
        # the ends: the edge of the top node of the input layer, and the outline of the brain
        top_x, top_y, radius = min((node for node in nodes if node[0] == layers[0]), key=lambda node: node[1])
        self.assertAlmostEqual(math.hypot(model_x - top_x, model_y - top_y), radius, delta=1)
        self.assertLess(min(math.hypot(brain_x - x, brain_y - y) for x, y in curve), 0.5)

        def points(numbers):
            x0, y0, x1, y1, x2, y2 = numbers
            return [((1 - t) ** 2 * x0 + 2 * t * (1 - t) * x1 + t * t * x2,
                     (1 - t) ** 2 * y0 + 2 * t * (1 - t) * y1 + t * t * y2) for t in (step / 400 for step in range(401))]

        # the path to the network passes clear of the other layers
        for layer in layers[1:]:
            top = min(y for x, y, _ in nodes if x == layer)
            above = [y for x, y in points(left) if abs(x - layer) <= radius + 1]
            self.assertTrue(above)
            self.assertLess(max(above), top - radius - 6)
        # the path to the brain passes clear of the label "recorded" (8 bold letters of 9px with
        # wide spacing, at most 66 wide, which end at x)
        label_x, label_y = map(float, re.search(
            r'<text class="hero-label hero-label--brain" x="([\d.]+)" y="([\d.]+)" text-anchor="end">', graphic).groups())
        below = [y for x, y in points(right) if label_x - 66 <= x <= label_x + 4]
        self.assertTrue(below)
        self.assertGreater(min(below), label_y + 6)

    def test_the_pause_rule_is_the_last_animation_rule_of_lab(self, _):
        lab = (CSS / "designs" / "_lab.sass").read_text()
        rules = lab.split("@media (prefers-reduced-motion: reduce)")[0]
        self.assertGreater(rules.index("animation-play-state: paused"), rules.rindex("animation: "))
        # the hero graphic has its own file: it comes first and holds no play state
        main = (CSS / "main.sass").read_text()
        self.assertLess(main.index('@import "designs/lab_hero"'), main.index('@import "designs/lab"'))
        self.assertNotIn("animation-play-state", (CSS / "designs" / "_lab_hero.sass").read_text())
        script = (CSS.parent / "js" / "home-motion.js").read_text()
        self.assertIn(".landing-dashboard__intro, .landing-opening, .home-quotes", script)


def _homepage_model(model_id, display_name, email=None, scores=None):
    submitter = {"display_name": display_name}
    if email is not None:
        submitter["email"] = email
    return SimpleNamespace(
        model_id=model_id, name=f"homepage-model-{model_id}", rank=model_id,
        scores=[{"benchmark_type_id": "average_vision", "score_ceiled": 0.5}] if scores is None else scores,
        submitter=submitter, timestamp=datetime(2026, 1, 28 - model_id, tzinfo=timezone.utc),  # newest first
    )


def _current(models):
    """The current_public_models map for these rows: all public, the current name passed
    through public_display_name with the current email, as the real query does."""
    return {model.model_id: (100 + model.model_id, public_display_name(
        model.submitter.get("display_name"), model.submitter.get("email"))) for model in models}


class HomepageDataTests(SimpleTestCase):
    """The real landing_context() through GET /, with the ORM and the cache replaced."""

    def get_home(self, models):
        with FakeHomeCache() as cache, \
                patch("benchmarks.views.landing.current_public_models", return_value=_current(models)), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            model_context.objects.filter.return_value.order_by.return_value = models
            benchmark_context.objects.filter.return_value.values_list.return_value = []
            benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
            self.cached = cache.written
        return response

    @override_settings(DEBUG=False)
    def test_display_names_without_letters_do_not_break_the_homepage(self):
        for name in ("___", "   ", "-", ""):
            with self.subTest(name=name):
                response = self.get_home([_homepage_model(1, name), _homepage_model(2, "Ada Lovelace")])
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Ada Lovelace")
                self.assertEqual(self.cached["recent_models"][0]["submitter"], "Brain-Score community")

    @override_settings(DEBUG=False)
    def test_a_bad_row_is_skipped_and_logged_without_personal_data(self):
        bad = _homepage_model(7, "Secret Person", scores=5)
        with self.assertLogs("benchmarks.views.landing", level="WARNING") as logs:
            response = self.get_home([bad, _homepage_model(2, "Ada Lovelace")])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ada Lovelace")
        self.assertNotContains(response, "homepage-model-7")
        self.assertIn("model 7", "\n".join(logs.output))
        self.assertNotIn("Secret Person", "\n".join(logs.output))

    @override_settings(DEBUG=False)
    def test_unsafe_names_reach_neither_list_nor_the_cache(self):
        unsafe = [
            _homepage_model(1, "ada@example.org"),
            _homepage_model(2, "ada \uff20 example . org"),
            _homepage_model(3, "example.org", email="ada@example.org"),
            _homepage_model(4, "ada@example.org", email="ada@example.org"),
            _homepage_model(5, "Anonymous User"),
        ]
        response = self.get_home(unsafe)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertNotIn("example", html)
        for key in ("recent_models", "leaderboard_models"):
            for summary in self.cached[key]:
                with self.subTest(list=key, model=summary["id"]):
                    self.assertEqual(summary["submitter"], "Brain-Score community")
                    self.assertEqual(summary["initials"], "BS")

    @override_settings(DEBUG=False)
    def test_invisible_at_signs_reach_neither_list_nor_the_cache(self):
        response = self.get_home([
            _homepage_model(1, "ada\U000e0040example.invalid", email="ada@example.invalid"),
            _homepage_model(2, "ada\u200b@\u200dexample.invalid"),
        ])
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("example", response.content.decode())
        for key in ("recent_models", "leaderboard_models"):
            for summary in self.cached[key]:
                with self.subTest(list=key, model=summary["id"]):
                    self.assertEqual(summary["submitter"], "Brain-Score community")
                    self.assertEqual(summary["initials"], "BS")

    @override_settings(DEBUG=False)
    def test_the_local_part_alone_is_shown_in_both_lists(self):
        self.get_home([_homepage_model(1, "ada", email="ada@example.org")])
        self.assertEqual(self.cached["recent_models"][0]["submitter"], "ada")
        self.assertEqual(self.cached["leaderboard_models"][0]["initials"], "AD")

    def test_summaries_use_a_new_cache_key(self):
        from benchmarks.home_cache import payload_key
        self.assertEqual(payload_key("abc"), "landing_dashboard_data_v14:abc")
        with patch("benchmarks.views.landing.read_generation", return_value=(True, "abc")), \
                patch("benchmarks.views.landing.read_payload", return_value=(True, None)) as read, \
                patch("benchmarks.views.landing.write_payload", return_value=True) as write, \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext"):
            model_context.objects.filter.return_value.order_by.return_value = []
            from benchmarks.views.landing import landing_context
            landing_context()
        self.assertEqual(read.call_args[0][0], "abc")
        self.assertEqual(write.call_args[0][0], "abc")


class BenchmarkTotalTests(SimpleTestCase):
    def test_small_sample_reports_the_leaf_count(self):
        models = [_model(1, [0.20, 0.24, 0.30, 0.35, 0.40]), _model(2, [0.25, 0.29, 0.36, 0.41, 0.46])]
        projection = build_benchmark_space(models, {"leaf-a", "leaf-b"})
        self.assertEqual(projection["points"], [])
        self.assertEqual(projection["benchmark_total"], 2)

    def test_degenerate_scores_report_the_leaf_count(self):
        models = [_model(index, [0.3, 0.3, 0.3, 0.3, 0.3]) for index in range(1, 5)]
        projection = build_benchmark_space(models, {"leaf-a", "leaf-b", "leaf-c"})
        self.assertEqual(projection["points"], [])
        self.assertEqual(projection["benchmark_total"], 3)

    def test_database_fallback_reports_zero(self):
        from django.db import DatabaseError
        from benchmarks.views.landing import landing_context
        with FakeHomeCache(), \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context:
            model_context.objects.filter.side_effect = DatabaseError("unavailable")
            context = landing_context()
        self.assertEqual(context["benchmark_space"]["benchmark_total"], 0)
        self.assertEqual(context["benchmark_space"]["points"], [])
