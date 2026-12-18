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


@override_settings(DEBUG=False)
class HomepageQuotesTests(TestimonialFileMixin, SimpleTestCase):
    """GET / with the ORM and the cache replaced, as in test_landing.HomepageDataTests."""

    def get_home(self, database_error=False):
        with patch("benchmarks.views.landing.cache") as cache, \
                patch("benchmarks.views.landing.FinalModelContext") as model_context, \
                patch("benchmarks.views.landing.FinalBenchmarkContext") as benchmark_context:
            cache.get.return_value = None
            if database_error:
                model_context.objects.filter.side_effect = DatabaseError("unavailable")
            else:
                model_context.objects.filter.return_value.order_by.return_value = []
                benchmark_context.objects.filter.return_value.values_list.return_value = []
                benchmark_context.objects.filter.return_value.count.return_value = 0
            response = self.client.get("/")
            self.cached = cache.set.call_args[0][1] if cache.set.called else None
        return response

    def test_the_empty_file_shows_no_section(self):
        self.write("[]\n")
        response = self.get_home()
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "home-quotes")
        self.assertNotContains(response, "Who's using Brain-Score")
        self.assertEqual(self.cached["quotes"], [])

    def test_quotes_sit_after_the_hero_and_before_the_latest_updates(self):
        self.write_entries([sample(number) for number in range(1, 7)])
        response = self.get_home()
        html = response.content.decode()
        hero = html.index("landing-dashboard__intro")
        quotes = html.index('class="home-quotes')
        updates = html.index("Latest updates")
        self.assertLess(hero, quotes)
        self.assertLess(quotes, updates)
        self.assertEqual(len(self.cached["quotes"]), 6)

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

    def test_cached_quotes_are_served_without_reading_the_file(self):
        cached = {"quotes": [{"quote": "Cached sample quote.", "name": "Sample Researcher",
                              "institution": "Example University", "role": None,
                              "photo": None, "link": None, "initials": "SR"}]}
        with patch("benchmarks.views.landing.cache") as cache, \
                patch("benchmarks.views.landing.load_testimonials") as loader:
            cache.get.return_value = cached
            response = self.client.get("/")
        loader.assert_not_called()
        self.assertContains(response, "Cached sample quote.")
