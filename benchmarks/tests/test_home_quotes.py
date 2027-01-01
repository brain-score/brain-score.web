"""Homepage researcher quotes: testimonials.yaml loader, _home_quotes partial and placement.

All entries are fictional sample content ("Sample Researcher", "Example University").
"""
import os
import re
import tempfile
from unittest.mock import patch

import yaml

from django.db import DatabaseError
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings

from benchmarks import utils
from benchmarks.tests.home_cache_fakes import FakeHomeCache
from benchmarks.utils import TESTIMONIAL_QUOTE_LIMIT, load_testimonials


def sample(number, **fields):
    entry = {
        "name": f"Sample Researcher {number}",
        "institution": "Example University",
        "quote": f"Sample quote number {number} for tests only.",
        "consent": "yes",
    }
    entry.update(fields)
    return entry


def as_yaml(entries):
    return yaml.safe_dump(entries, allow_unicode=True, sort_keys=False)


class TestimonialFileMixin:
    def setUp(self):
        super().setUp()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "testimonials.yaml")
        patcher = patch.object(utils, "TESTIMONIALS_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        # each test starts and ends with an empty per-process memo of load_testimonials
        utils._testimonials_memo.clear()
        self.addCleanup(utils._testimonials_memo.clear)

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def write_entries(self, entries):
        self.write(as_yaml(entries))


class LoaderTests(TestimonialFileMixin, SimpleTestCase):
    def test_the_committed_file_is_valid_and_empty(self):
        with patch.object(utils, "TESTIMONIALS_FILE",
                          os.path.join(utils.settings.BASE_DIR, "testimonials.yaml")):
            self.assertTrue(os.path.exists(utils.TESTIMONIALS_FILE))
            self.assertEqual(load_testimonials(), [])

    def test_missing_and_empty_files_give_no_quotes(self):
        self.assertEqual(load_testimonials(), [])
        self.write("# only comments\n")
        self.assertEqual(load_testimonials(), [])
        self.write("[]\n")
        self.assertEqual(load_testimonials(), [])

    def test_broken_yaml_gives_no_quotes_and_logs_no_content(self):
        self.write("- name: Sample Researcher\n  quote: [unclosed\n")
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertNotIn("Sample Researcher", "\n".join(logs.output))

    def test_a_top_level_mapping_gives_no_quotes(self):
        self.write("name: Sample Researcher\n")
        with self.assertLogs("benchmarks.utils", level="WARNING"):
            self.assertEqual(load_testimonials(), [])

    def test_a_valid_entry_keeps_its_fields_and_gets_initials(self):
        self.write_entries([sample(1, role="Postdoctoral fellow", link="https://example.org/lab")])
        self.assertEqual(load_testimonials(), [{
            "quote": "Sample quote number 1 for tests only.",
            "name": "Sample Researcher 1",
            "institution": "Example University",
            "role": "Postdoctoral fellow",
            "photo": None,
            "link": "https://example.org/lab",
            "initials": "S1",
        }])

    def test_yaml_yes_and_quoted_yes_both_give_consent(self):
        self.write("- name: Sample Researcher\n  institution: Example University\n"
                   "  quote: Sample quote.\n  consent: yes\n"
                   "- name: Sample Researcher Two\n  institution: Example University\n"
                   "  quote: Sample quote.\n  consent: 'Yes'\n")
        self.assertEqual(len(load_testimonials()), 2)

    def test_an_entry_without_consent_is_skipped_with_index_and_reason_only(self):
        no_consent = sample(1)
        del no_consent["consent"]
        self.write_entries([no_consent, sample(2, consent=False), sample(3)])
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            entries = load_testimonials()
        self.assertEqual([entry["name"] for entry in entries], ["Sample Researcher 3"])
        output = "\n".join(logs.output)
        self.assertIn("entry 0: no consent", output)
        self.assertIn("entry 1: no consent", output)
        self.assertNotIn("Sample", output)

    def test_a_quote_longer_than_the_limit_is_skipped(self):
        self.write_entries([
            sample(1, quote="a" * TESTIMONIAL_QUOTE_LIMIT),
            sample(2, quote="a" * (TESTIMONIAL_QUOTE_LIMIT + 1)),
        ])
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            entries = load_testimonials()
        self.assertEqual([entry["name"] for entry in entries], ["Sample Researcher 1"])
        self.assertIn("entry 1: quote longer than 280 characters", "\n".join(logs.output))

    def test_missing_required_fields_skip_the_entry(self):
        for field in ("name", "institution", "quote"):
            with self.subTest(field=field):
                entry = sample(1)
                entry[field] = "   "
                self.write_entries([entry])
                with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
                    self.assertEqual(load_testimonials(), [])
                self.assertIn(f"missing {field}", "\n".join(logs.output))

    def test_a_number_in_a_text_field_skips_the_entry(self):
        self.write("- name: Sample Researcher\n  institution: 42\n  quote: Sample quote.\n"
                   "  consent: yes\n")
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertIn("institution is not text", "\n".join(logs.output))

    def test_a_name_that_may_not_be_shown_skips_the_entry(self):
        self.write_entries([sample(1, name="sample@example.org"), sample(2, name="Anonymous User")])
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        output = "\n".join(logs.output)
        self.assertIn("entry 0: name may not be shown", output)
        self.assertNotIn("example.org", output)

    def test_a_link_without_http_or_https_is_dropped_and_the_quote_kept(self):
        self.write_entries([
            sample(1, link="javascript:alert(1)"),
            sample(2, link="ftp://example.org/file"),
            sample(3, link="//example.org/lab"),
            sample(4, link="HTTPS://example.org/lab"),
        ])
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            entries = load_testimonials()
        self.assertEqual([entry["link"] for entry in entries],
                         [None, None, None, "HTTPS://example.org/lab"])
        self.assertIn("entry 0: link is not an http or https address", "\n".join(logs.output))

    def test_a_missing_or_unsafe_photo_falls_back_to_initials(self):
        with tempfile.TemporaryDirectory() as base:
            photos = os.path.join(base, "static", "benchmarks", "img", "testimonials")
            os.makedirs(photos)
            open(os.path.join(photos, "sample.webp"), "wb").close()
            self.write_entries([
                sample(1, photo="sample.webp"),
                sample(2, photo="absent.webp"),
                sample(3, photo="../../img/colored_logo.png"),
                sample(4, photo=".hidden.webp"),
            ])
            with override_settings(BASE_DIR=base), \
                    self.assertLogs("benchmarks.utils", level="WARNING") as logs:
                entries = load_testimonials()
        self.assertEqual([entry["photo"] for entry in entries],
                         ["benchmarks/img/testimonials/sample.webp", None, None, None])
        output = "\n".join(logs.output)
        self.assertIn("entry 1: photo file not found", output)
        self.assertIn("entry 2: photo is not a plain file name", output)


class PartialTests(TestimonialFileMixin, SimpleTestCase):
    def render(self, entries):
        self.write_entries(entries)
        return render_to_string("benchmarks/home/_home_quotes.html", {"quotes": load_testimonials()})

    def test_no_quotes_render_nothing(self):
        self.assertEqual(self.render([]).strip(), "")
        self.assertEqual(render_to_string("benchmarks/home/_home_quotes.html", {}).strip(), "")

    def test_one_and_three_quotes_form_a_static_row(self):
        for count in (1, 3):
            with self.subTest(count=count):
                html = self.render([sample(number) for number in range(1, count + 1)])
                self.assertIn("Who's using Brain-Score", html)
                self.assertIn("home-quotes--static", html)
                self.assertEqual(html.count('class="home-quotes__item"'), count)
                self.assertNotIn("data-quotes-controls", html)
                self.assertNotIn("home-quotes.js", html)
                self.assertNotIn("aria-roledescription", html)

    def test_four_and_six_quotes_rotate_with_controls_hidden_until_the_script_runs(self):
        for count in (4, 6):
            with self.subTest(count=count):
                html = self.render([sample(number) for number in range(1, count + 1)])
                self.assertIn("home-quotes--rotating", html)
                self.assertIn('aria-roledescription="carousel"', html)
                self.assertRegex(html, r'class="home-quotes__controls"[^>]*\bhidden\b')
                for label in ("Previous quote", "Pause quotes", "Next quote"):
                    self.assertIn(label, html)
                self.assertIn("benchmarks/js/home-quotes.js", html)
                # every quote is in the list, none hidden from readers
                self.assertEqual(len(re.findall(r'<li class="home-quotes__item"', html)), count)
                for number in range(1, count + 1):
                    self.assertIn(f"Sample quote number {number} for tests only.", html)
                    self.assertIn(f'aria-label="{number} of {count}"', html)

    def test_markup_in_every_field_is_escaped(self):
        html = self.render([sample(
            1, name="Sample <b>Researcher</b>", institution="Example <i>University</i>",
            role="<script>alert(1)</script>", quote='Sample "quote" <img src=x onerror=alert(1)>',
            link="https://example.org/?a=1&b=<x>",
        )])
        self.assertNotIn("<b>", html)
        self.assertNotIn("<i>", html)
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("Sample &lt;b&gt;Researcher&lt;/b&gt;", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn('href="https://example.org/?a=1&amp;b=&lt;x&gt;"', html)

    def test_a_link_has_rel_noopener_and_a_photo_has_fixed_size_lazy_loading(self):
        with tempfile.TemporaryDirectory() as base:
            photos = os.path.join(base, "static", "benchmarks", "img", "testimonials")
            os.makedirs(photos)
            open(os.path.join(photos, "sample.webp"), "wb").close()
            with override_settings(BASE_DIR=base):
                html = self.render([sample(1, photo="sample.webp", link="https://example.org/lab"),
                                    sample(2)])
        self.assertIn('<a class="home-quotes__name" href="https://example.org/lab" rel="noopener">', html)
        self.assertRegex(html, r'<img class="home-quotes__photo" src="[^"]*benchmarks/img/'
                               r'testimonials/sample.webp" alt="" width="160" height="160" '
                               r'loading="lazy"')
        # the entry without a photo gets the initials avatar
        self.assertIn('<span class="landing-avatar home-quotes__avatar" aria-hidden="true">S2</span>', html)

    def test_role_and_institution_are_shown_together(self):
        html = self.render([sample(1, role="PhD student")])
        self.assertIn('<span class="home-quotes__role">PhD student</span>, '
                      '<span class="home-quotes__institution">Example University</span>', html)


@override_settings(DEBUG=False, HOME_QUOTES_ENABLED=True)
class HomepageQuotesTests(TestimonialFileMixin, SimpleTestCase):
    """GET / with the ORM and the cache replaced, as in test_landing.HomepageDataTests."""

    def get_home(self, database_error=False):
        with FakeHomeCache() as cache, \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            if database_error:
                model_context.objects.filter.side_effect = DatabaseError("unavailable")
            else:
                model_context.objects.filter.return_value.order_by.return_value = []
                benchmark_context.objects.filter.return_value.values_list.return_value = []
                benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
            self.cached = cache.written
        return response

    def test_the_empty_file_shows_no_section(self):
        self.write("[]\n")
        response = self.get_home()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "home-quotes")
        self.assertNotContains(response, "Who's using Brain-Score")
        self.assertNotIn("quotes", self.cached)

    def test_quotes_sit_after_the_hero_and_before_the_latest_updates(self):
        self.write_entries([sample(number) for number in range(1, 7)])
        response = self.get_home()
        html = response.content.decode()
        hero = html.index("landing-dashboard__intro")
        quotes = html.index('class="home-quotes')
        updates = html.index("Latest updates")
        self.assertLess(hero, quotes)
        self.assertLess(quotes, updates)
        self.assertNotIn("quotes", self.cached)

    def test_quotes_still_show_when_the_database_fails(self):
        self.write_entries([sample(1), sample(2)])
        response = self.get_home(database_error=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sample Researcher 2")

    def test_a_loader_failure_gives_an_empty_section_not_an_error(self):
        with patch("benchmarks.views.landing.load_testimonials", side_effect=RuntimeError("boom")):
            response = self.get_home()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "home-quotes")

    def test_a_cache_hit_reads_the_quotes_from_the_file_not_the_payload(self):
        self.write_entries([sample(1)])
        stale = {"benchmark_count": 0,
                 "quotes": [{"quote": "Stale sample quote.", "name": "Stale Researcher",
                             "institution": "Example University", "role": None,
                             "photo": None, "link": None, "initials": "SR"}]}
        with FakeHomeCache(cached=stale):
            response = self.client.get("/")
        self.assertNotContains(response, "Stale")
        self.assertContains(response, "Sample Researcher 1")


TEXT_FIELDS = ("name", "institution", "quote", "role", "photo", "link")
BASE_ENTRY = ("  name: Sample Researcher\n  institution: Example University\n"
              "  quote: Sample quote.\n  consent: yes\n")


def entry_with(field, raw_value):
    """One YAML entry whose ``field`` line is written as given (unquoted or escaped)."""
    lines = [line for line in BASE_ENTRY.splitlines() if not line.startswith(f"  {field}:")]
    lines.append(f"  {field}: {raw_value}")
    return "- " + "\n".join(lines)[2:] + "\n"


class BadContentLoaderTests(TestimonialFileMixin, SimpleTestCase):
    """A mistake in testimonials.yaml skips the entry or the file; the loader never raises."""

    def assert_skipped(self, text, reason):
        self.write(text)
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertIn(f"entry 0: {reason}", "\n".join(logs.output))
        return "\n".join(logs.output)

    def test_a_lone_surrogate_in_any_text_field_skips_the_entry(self):
        for field in TEXT_FIELDS:
            for escape in (r'"\uD800"', r'"Sample \uDC00 text"'):
                with self.subTest(field=field, escape=escape):
                    self.assert_skipped(entry_with(field, escape), f"{field} is not valid text")

    def test_an_invisible_or_control_character_skips_the_entry(self):
        for escape in (r'"Sample\u200bquote"', r'"Sample\u0007quote"', r'"Sample\uE000quote"',
                       r'"Sample\u202equote"'):
            with self.subTest(escape=escape):
                self.assert_skipped(entry_with("quote", escape),
                                    "quote holds an invisible or control character")

    def test_tabs_and_newlines_are_normal_whitespace(self):
        self.write(entry_with("quote", r'"Sample\tquote\nwith lines."'))
        self.assertEqual(load_testimonials()[0]["quote"], "Sample quote with lines.")

    def test_unquoted_dates_numbers_lists_and_mappings_skip_the_entry(self):
        cases = [("quote", "2026-01-05"), ("institution", "1989"), ("role", "3.5"),
                 ("name", "[Sample, Researcher]"), ("link", "{url: https://example.org}"),
                 ("photo", "true")]
        for field, raw in cases:
            with self.subTest(field=field, raw=raw):
                self.assert_skipped(entry_with(field, raw), f"{field} is not text")

    def test_a_null_required_field_skips_the_entry(self):
        self.assert_skipped(entry_with("quote", "null"), "missing quote")

    def test_a_malformed_date_scalar_gives_no_quotes_and_one_warning(self):
        self.write(BASE_ENTRY.replace("  name", "- name", 1)
                   + entry_with("quote", "2026-19-52"))
        with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("Could not load testimonials.yaml: ValueError", logs.output[0])

    def test_an_unexpected_error_gives_no_quotes_and_one_warning(self):
        self.write_entries([sample(1)])
        with patch.object(utils, "_testimonial", side_effect=TypeError("Sample Researcher")), \
                self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertEqual(logs.output, ["WARNING:benchmarks.utils:Could not load "
                                       "testimonials.yaml: TypeError"])

    def test_a_malformed_link_logs_the_index_and_a_fixed_reason_only(self):
        for link in ("https://[MARKER", "https://[MARKER]:x/", "https://MARKER\uff20example.org:99999"):
            with self.subTest(link=link):
                self.write_entries([sample(1), sample(2, link=link)])
                with self.assertLogs("benchmarks.utils", level="WARNING") as logs:
                    entries = load_testimonials()
                self.assertEqual(len(entries), 2)
                self.assertIsNone(entries[1]["link"])
                output = "\n".join(logs.output)
                self.assertIn("entry 1: link is not an http or https address", output)
                self.assertNotIn("MARKER", output)

    def test_a_symbolic_link_as_photo_is_rejected(self):
        with tempfile.TemporaryDirectory() as base:
            photos = os.path.join(base, "static", "benchmarks", "img", "testimonials")
            os.makedirs(photos)
            outside = os.path.join(base, "outside.webp")
            open(outside, "wb").close()
            os.symlink(outside, os.path.join(photos, "linked.webp"))
            os.symlink(os.path.join(photos, "absent-target.webp"), os.path.join(photos, "dangling.webp"))
            os.makedirs(os.path.join(photos, "folder.webp"))
            self.write_entries([sample(1, photo="linked.webp"), sample(2, photo="dangling.webp"),
                                sample(3, photo="folder.webp")])
            with override_settings(BASE_DIR=base), \
                    self.assertLogs("benchmarks.utils", level="WARNING") as logs:
                entries = load_testimonials()
        self.assertEqual([entry["photo"] for entry in entries], [None, None, None])
        output = "\n".join(logs.output)
        self.assertIn("entry 0: photo is a symbolic link", output)
        self.assertIn("entry 1: photo is a symbolic link", output)
        self.assertIn("entry 2: photo file not found", output)


@override_settings(DEBUG=False, HOME_QUOTES_ENABLED=True)
class BadContentHomepageTests(TestimonialFileMixin, SimpleTestCase):
    """GET / stays HTTP 200 for any content of testimonials.yaml, cold and from the cache."""

    def cold(self):
        with FakeHomeCache() as cache, \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            model_context.objects.filter.return_value.order_by.return_value = []
            benchmark_context.objects.filter.return_value.values_list.return_value = []
            benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
            cached = cache.written
        return response, cached

    def from_cache(self, quotes):
        """A warm cache; the quotes reach the view through the loader, as on every request."""
        with FakeHomeCache(cached={"benchmark_count": 0}), \
                patch("benchmarks.views.landing.load_testimonials", return_value=quotes):
            return self.client.get("/")

    def test_lone_surrogates_in_each_field_on_a_cold_request(self):
        for field in TEXT_FIELDS:
            with self.subTest(field=field):
                self.write(entry_with(field, r'"\uD800"'))
                with self.assertLogs("benchmarks.utils", level="WARNING"):
                    response, cached = self.cold()
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "home-quotes")
                self.assertNotIn("quotes", cached)

    def test_lone_surrogates_in_each_field_on_a_cache_hit(self):
        for field in ("name", "institution", "quote", "role", "link", "initials"):
            with self.subTest(field=field):
                quote = {"quote": "Sample quote.", "name": "Sample Researcher",
                         "institution": "Example University", "role": "PhD student",
                         "photo": None, "link": "https://example.org/lab", "initials": "SR"}
                quote[field] = "bad \udc00 text"
                with self.assertLogs("benchmarks.views.landing", level="WARNING") as logs:
                    response = self.from_cache([quote])
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "home-quotes")
                self.assertIn("Rendered the homepage without quotes: UnicodeEncodeError",
                              "\n".join(logs.output))

    def test_broken_yaml_and_malformed_scalars_keep_the_homepage(self):
        for text in ("- name: [unclosed\n", entry_with("quote", "2026-19-52"), "just text\n",
                     entry_with("institution", "2026-01-05")):
            with self.subTest(text=text):
                self.write(text)
                with self.assertLogs("benchmarks.utils", level="WARNING"):
                    response, _ = self.cold()
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "home-quotes")

    def test_a_render_error_without_quotes_is_not_hidden(self):
        with patch("benchmarks.views.landing.landing_context", return_value={"quotes": []}), \
                patch("benchmarks.views.landing.render", side_effect=RuntimeError("boom")):
            with self.assertLogs("django.request", level="ERROR") as logs, \
                    self.assertRaises(RuntimeError):
                self.client.get("/")
        self.assertIn("Internal Server Error: /", logs.output[0])


@override_settings(DEBUG=False)
class QuotesSwitchTests(TestimonialFileMixin, SimpleTestCase):
    """HOME_QUOTES_ENABLED (web/settings.py) hides the section; it is off by default."""

    def cold(self):
        with FakeHomeCache() as cache, \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            model_context.objects.filter.return_value.order_by.return_value = []
            benchmark_context.objects.filter.return_value.values_list.return_value = []
            benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
            cached = cache.written
        return response, cached

    def test_the_switch_is_off_by_default(self):
        # read the file, not the module: importing web.settings fetches secrets
        path = os.path.join(os.path.dirname(utils.__file__), os.pardir, "web", "settings.py")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertRegex(text, r"(?m)^HOME_QUOTES_ENABLED = False$")
        self.assertNotRegex(text, r"(?m)^HOME_QUOTES_ENABLED = .*getenv")

    def test_switch_off_shows_no_section_and_no_script_for_a_valid_file(self):
        self.write_entries([sample(number) for number in range(1, 7)])
        with override_settings(HOME_QUOTES_ENABLED=False), \
                patch("benchmarks.views.landing.load_testimonials",
                      wraps=load_testimonials) as loader:
            response, cached = self.cold()
        self.assertEqual(response.status_code, 200)
        loader.assert_not_called()
        self.assertNotContains(response, "home-quotes")
        self.assertNotContains(response, "Who's using Brain-Score")
        self.assertNotContains(response, "Sample Researcher")
        self.assertNotIn("quotes", cached)

    def test_switch_off_hides_quotes_of_a_payload_cached_while_it_was_on(self):
        cached = {"quotes": [{"quote": "Cached sample quote.", "name": "Sample Researcher",
                              "institution": "Example University", "role": None,
                              "photo": None, "link": None, "initials": "SR"}]}
        with override_settings(HOME_QUOTES_ENABLED=False), FakeHomeCache(cached=cached):
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "home-quotes")
        self.assertNotContains(response, "Cached sample quote.")

    def test_switch_on_shows_the_section_and_the_script(self):
        self.write_entries([sample(number) for number in range(1, 5)])
        with override_settings(HOME_QUOTES_ENABLED=True):
            response, cached = self.cold()
        self.assertContains(response, "Who's using Brain-Score")
        self.assertContains(response, "Sample Researcher 4")
        self.assertContains(response, "benchmarks/js/home-quotes.js")
        self.assertNotIn("quotes", cached)


LOCAL_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                           "LOCATION": "home-quotes-persistent"}}


@override_settings(DEBUG=False, CACHES=LOCAL_CACHE)
class PersistentCacheQuotesTests(TestimonialFileMixin, SimpleTestCase):
    """GET / with the real landing cache (benchmarks.home_cache) on one local memory cache that
    persists across the requests of a test; no cache mock and no cache clear between steps.
    Only the ORM is replaced."""

    def setUp(self):
        super().setUp()
        from django.core.cache import caches
        self.cache = caches["default"]
        self.cache.clear()
        self.addCleanup(self.cache.clear)

    def get_home(self):
        with patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.build_activity", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            model_context.objects.filter.return_value.order_by.return_value = []
            benchmark_context.objects.filter.return_value.values_list.return_value = []
            benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        return response

    def payload(self):
        from benchmarks import home_cache
        ok, generation = home_cache.read_generation()
        self.assertTrue(ok)
        return home_cache.read_payload(generation)[1]

    def assert_no_quotes(self, response, *texts):
        self.assertNotContains(response, "home-quotes")
        self.assertNotContains(response, "Who's using Brain-Score")
        for text in texts:
            self.assertNotContains(response, text)

    def test_off_to_on_shows_the_section_on_the_first_request_after_the_change(self):
        self.write_entries([sample(number) for number in range(1, 5)])
        with override_settings(HOME_QUOTES_ENABLED=False):
            self.assert_no_quotes(self.get_home(), "Sample Researcher")
        payload = self.payload()
        self.assertIsNotNone(payload)
        self.assertNotIn("quotes", payload)
        with override_settings(HOME_QUOTES_ENABLED=True):
            response = self.get_home()
        self.assertContains(response, "Who's using Brain-Score")
        self.assertContains(response, "Sample Researcher 4")
        self.assertContains(response, "benchmarks/js/home-quotes.js")
        self.assertNotIn("quotes", self.payload())

    def test_withdrawn_consent_never_shows_again_after_off_and_on(self):
        entries = [sample(number) for number in range(1, 5)]
        self.write_entries(entries)
        with override_settings(HOME_QUOTES_ENABLED=True):
            response = self.get_home()
        self.assertContains(response, "Sample quote number 3 for tests only.")
        self.assertContains(response, "benchmarks/js/home-quotes.js")
        self.write_entries([dict(entry, consent="no") for entry in entries])
        with override_settings(HOME_QUOTES_ENABLED=False):
            self.assert_no_quotes(self.get_home(), "Sample Researcher", "home-quotes.js")
        with override_settings(HOME_QUOTES_ENABLED=True):
            self.assert_no_quotes(self.get_home(), "Sample Researcher", "Sample quote number",
                                  "home-quotes.js")
        self.assertNotIn("quotes", self.payload())

    def test_a_changed_file_shows_on_the_next_request_with_a_warm_cache(self):
        self.write_entries([sample(number) for number in range(1, 5)])
        with override_settings(HOME_QUOTES_ENABLED=True):
            self.assertContains(self.get_home(), "Sample Researcher 4")
            self.assertIsNotNone(self.payload())
            self.write_entries([sample(number) for number in range(1, 4)])
            response = self.get_home()
        self.assertContains(response, "Sample Researcher 3")
        self.assertNotContains(response, "Sample Researcher 4")
        # three quotes form a static row: no rotation script
        self.assertNotContains(response, "home-quotes.js")

    def test_switch_off_reads_no_file_on_a_miss_and_on_a_hit(self):
        self.write_entries([sample(1)])
        with override_settings(HOME_QUOTES_ENABLED=False), \
                patch("benchmarks.views.landing.load_testimonials") as loader, \
                patch.object(utils, "_parse_testimonials") as parser:
            self.assertIsNone(self.payload())
            self.get_home()
            self.assertIsNotNone(self.payload())
            self.get_home()
        loader.assert_not_called()
        parser.assert_not_called()


class TestimonialMemoTests(TestimonialFileMixin, SimpleTestCase):
    """load_testimonials parses the file once per content (SHA-256 of its bytes) inside the
    process; modification time and size play no part in the decision."""

    def keep_stat(self, write):
        """Run ``write`` and give the file its earlier modification time back."""
        before = os.stat(self.path)
        write()
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = os.stat(self.path)
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))

    def test_an_unchanged_file_is_not_parsed_again(self):
        self.write_entries([sample(1), sample(2)])
        with patch.object(utils.yaml, "safe_load", wraps=yaml.safe_load) as parser:
            first = load_testimonials()
            second = load_testimonials()
            third = load_testimonials()
        self.assertEqual(parser.call_count, 1)
        self.assertEqual(len(first), 2)
        self.assertEqual(first, second)
        self.assertEqual(first, third)

    def test_a_changed_file_is_parsed_again(self):
        self.write_entries([sample(1), sample(2)])
        with patch.object(utils.yaml, "safe_load", wraps=yaml.safe_load) as parser:
            self.assertEqual(len(load_testimonials()), 2)
            self.write_entries([sample(1)])
            self.assertEqual([entry["name"] for entry in load_testimonials()],
                             ["Sample Researcher 1"])
        self.assertEqual(parser.call_count, 2)

    def test_a_change_with_the_same_size_and_time_is_parsed_again(self):
        self.write_entries([sample(1)])
        self.assertEqual(load_testimonials()[0]["name"], "Sample Researcher 1")
        self.keep_stat(lambda: self.write_entries([sample(2)]))
        self.assertEqual(load_testimonials()[0]["name"], "Sample Researcher 2")

    def test_withdrawn_consent_with_the_same_size_and_time_gives_no_quote(self):
        entries = [sample(number) for number in range(1, 5)]
        self.write_entries(entries)
        self.assertEqual(len(load_testimonials()), 4)
        withdrawn = as_yaml(entries).replace("consent: 'yes'", "consent: 'no '")
        self.assertNotEqual(withdrawn, as_yaml(entries))
        self.assertEqual(len(withdrawn), len(as_yaml(entries)))
        self.keep_stat(lambda: self.write(withdrawn))
        with self.assertLogs("benchmarks.utils", level="WARNING"):
            self.assertEqual(load_testimonials(), [])

    def test_withdrawn_consent_with_the_same_size_and_time_hides_the_homepage_section(self):
        entries = [sample(number) for number in range(1, 5)]
        self.write_entries(entries)
        with override_settings(DEBUG=False, HOME_QUOTES_ENABLED=True), \
                patch("benchmarks.views.landing.read_generation", return_value=(False, None)), \
                patch("benchmarks.views.landing.current_public_models", return_value={}), \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            model_context.objects.filter.side_effect = DatabaseError("unavailable")
            self.assertContains(self.client.get("/"), "Sample Researcher 4")
            withdrawn = as_yaml(entries).replace("consent: 'yes'", "consent: 'no '")
            self.keep_stat(lambda: self.write(withdrawn))
            with self.assertLogs("benchmarks.utils", level="WARNING"):
                response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Sample Researcher")
        self.assertNotContains(response, "home-quotes")

    def test_a_missing_file_gives_an_empty_list_and_clears_the_memo(self):
        self.write_entries([sample(1)])
        self.assertEqual(len(load_testimonials()), 1)
        os.remove(self.path)
        self.assertEqual(load_testimonials(), [])
        self.assertEqual(utils._testimonials_memo, {})

    def test_an_unreadable_file_gives_an_empty_list_and_clears_the_memo(self):
        self.write_entries([sample(1)])
        self.assertEqual(len(load_testimonials()), 1)
        with patch("builtins.open", side_effect=PermissionError("denied")), \
                self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        self.assertIn("Could not load testimonials.yaml: PermissionError", "\n".join(logs.output))
        self.assertNotIn("denied", "\n".join(logs.output))
        self.assertEqual(utils._testimonials_memo, {})

    def test_a_file_over_the_size_limit_is_not_parsed(self):
        self.write_entries([sample(1)])
        self.assertEqual(len(load_testimonials()), 1)
        self.write("#" * utils.TESTIMONIALS_MAX_BYTES + "\n" + as_yaml([sample(2)]))
        with patch.object(utils.yaml, "safe_load", wraps=yaml.safe_load) as parser, \
                self.assertLogs("benchmarks.utils", level="WARNING") as logs:
            self.assertEqual(load_testimonials(), [])
        parser.assert_not_called()
        self.assertIn("Could not load testimonials.yaml: FileTooLarge", "\n".join(logs.output))
        self.assertEqual(utils._testimonials_memo, {})

    def test_the_memo_holds_only_entries_with_consent(self):
        self.write_entries([sample(1), sample(2, consent="no")])
        self.assertEqual([entry["name"] for entry in load_testimonials()],
                         ["Sample Researcher 1"])
        (_, entries), = utils._testimonials_memo.values()
        self.assertEqual([entry["name"] for entry in entries], ["Sample Researcher 1"])

    def test_a_caller_cannot_change_the_memo(self):
        self.write_entries([sample(1)])
        load_testimonials()[0]["name"] = "Changed"
        self.assertEqual(load_testimonials()[0]["name"], "Sample Researcher 1")

    def test_broken_yaml_is_not_parsed_again_and_gives_an_empty_list(self):
        self.write("- name: [unclosed\n")
        with patch.object(utils.yaml, "safe_load", wraps=yaml.safe_load) as parser, \
                self.assertLogs("benchmarks.utils", level="WARNING"):
            self.assertEqual(load_testimonials(), [])
            self.assertEqual(load_testimonials(), [])
        self.assertEqual(parser.call_count, 1)
