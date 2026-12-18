"""Homepage community activity (benchmarks/views/activity.py): numbers row, "New this month",
blog teaser. Pure rules run with a fixed "now"; the database tests create their own rows with
unique names and hosts, so they also pass on a populated database."""
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.db import DatabaseError, connection
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings

from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, Submission, User
from benchmarks.views import activity
from benchmarks.views.activity import (
    activity_stats, blog_teaser, build_activity, count_institutions, new_this_month,
    registrable_domain,
)

NOW = datetime(2031, 3, 18, 12, 0, tzinfo=timezone.utc)
MARCH = datetime(2031, 3, 1, tzinfo=timezone.utc)


def _model(model_id, timestamp, submitter_id=None, submitter="Ada Lovelace", domain="vision"):
    return {"id": model_id, "name": f"model-{model_id}", "domain": domain, "timestamp": timestamp,
            "submitter_id": submitter_id if submitter_id is not None else 100 + model_id,
            "submitter": submitter}


def _news(day, text="Example2031 benchmarks added", slug="example", benchmarks=("Example2031*",)):
    link = f"/vision/leaderboard?new={slug}" if slug else None
    return {"date": day, "text": text, "link": link, "slug": slug, "benchmarks": list(benchmarks)}


def _labels(stats):
    return [f"{stat['value']} {stat['label']}" for stat in stats]


class RegistrableDomainTests(SimpleTestCase):
    def test_reduces_hosts_to_the_registrable_domain(self):
        cases = {
            "mit.edu": "mit.edu", "cs.stanford.edu": "stanford.edu", "MAIL.CS.MIT.EDU": "mit.edu",
            "ethz.ch": "ethz.ch", "student.ethz.ch": "ethz.ch", "ox.ac.uk": "ox.ac.uk",
            "cs.ox.ac.uk": "ox.ac.uk", "mails.tsinghua.edu.cn": "tsinghua.edu.cn",
            "unimelb.edu.au": "unimelb.edu.au", "brain.riken.jp": "riken.jp",
            "lab.example.co.uk": "example.co.uk", "": "", "localhost": "", None: "",
        }
        for host, expected in cases.items():
            with self.subTest(host=host):
                self.assertEqual(registrable_domain(host), expected)

    def test_counts_distinct_institutions_without_public_mail(self):
        hosts = [
            "mit.edu", "cs.mit.edu", "csail.mit.edu",            # one institution
            "ox.ac.uk", "eng.ox.ac.uk",                          # one institution
            "tsinghua.edu.cn", "ethz.ch",
            "gmail.com", "googlemail.com", "yahoo.co.uk", "outlook.de", "hotmail.fr",
            "web.de", "mail.ru", "qq.com", "163.com", "icloud.com", "me.com", "proton.me",
            "protonmail.com", "naver.com", "gmx.net", "", "nohost",
        ]
        self.assertEqual(count_institutions(hosts), 4)

    def test_public_mail_rule_keeps_institutions_with_a_similar_label(self):
        # "mail" excludes mail.com, but not a university host whose subdomain is "mail"
        self.assertEqual(count_institutions(["mail.com", "mail.uni-example.de"]), 1)


class ActivityStatsTests(SimpleTestCase):
    def test_week_and_month_counts_with_singular_and_plural(self):
        models = [_model(1, NOW - timedelta(days=1)), _model(2, MARCH + timedelta(hours=1)),
                  _model(3, MARCH + timedelta(days=2))]
        self.assertEqual(_labels(activity_stats(models, [], 0, NOW)), [
            "1 new model submitted this week", "3 new models submitted this month"])

    def test_week_boundary_is_seven_days_before_now(self):
        models = [_model(1, NOW - timedelta(days=7)), _model(2, NOW - timedelta(days=7, seconds=1))]
        stats = activity_stats(models, [], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new model submitted this week",
                                          "2 new models submitted this month"])

    def test_month_boundary_is_utc(self):
        # 2031-03-01 02:00 UTC is still February in New York (TIME_ZONE): it counts for March.
        in_march = _model(1, datetime(2031, 3, 1, 2, 0, tzinfo=timezone.utc))
        in_february = _model(2, datetime(2031, 2, 28, 23, 59, 59, tzinfo=timezone.utc))
        stats = activity_stats([in_march, in_february], [], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new model submitted this month"])

    def test_later_rows_than_now_do_not_count(self):
        later = [_model(1, NOW + timedelta(seconds=1))]
        self.assertEqual(activity_stats(later, [_news(date(2031, 3, 19))], 0, NOW), [])
        self.assertEqual(new_this_month(later, [_news(date(2031, 3, 19))], {101: NOW}, NOW), {})

    def test_month_is_shown_when_the_week_is_zero(self):
        stats = activity_stats([_model(1, MARCH + timedelta(days=1))], [], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new model submitted this month"])

    def test_month_equal_to_week_shows_the_week_only(self):
        early = datetime(2031, 3, 5, tzinfo=timezone.utc)
        stats = activity_stats([_model(1, early - timedelta(days=1)), _model(2, early)], [], 0, early)
        self.assertEqual(_labels(stats), ["2 new models submitted this week"])

    def test_zero_values_are_left_out(self):
        old = _model(1, MARCH - timedelta(days=1))
        self.assertEqual(activity_stats([old], [], 0, NOW), [])
        self.assertEqual(activity_stats([], [_news(date(2031, 2, 27))], 0, NOW), [])

    def test_benchmarks_count_news_entries_of_the_month(self):
        news = [
            _news(date(2031, 3, 10), slug="newest"), _news(date(2031, 3, 1), slug="first-day"),
            _news(date(2031, 2, 28), slug="february"),
            {"date": date(2031, 3, 12), "text": "Blog: a story", "link": "/blog/x/", "slug": None,
             "benchmarks": []},
            {"date": None, "text": "Undated benchmarks added", "link": None, "slug": "u",
             "benchmarks": ["U*"]},
        ]
        stats = activity_stats([], news, 0, NOW)
        self.assertEqual(_labels(stats), ["2 new benchmarks added this month"])
        self.assertEqual(stats[0]["link"], "/vision/leaderboard?new=newest")
        stats = activity_stats([], news[1:2], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new benchmark added this month"])

    def test_institutions(self):
        self.assertEqual(_labels(activity_stats([], [], 47, NOW)), ["47 institutions participating"])
        self.assertEqual(_labels(activity_stats([], [], 1, NOW)), ["1 institution participating"])


class NewThisMonthTests(SimpleTestCase):
    def _models(self, count, start=MARCH + timedelta(days=1)):
        return [_model(index, start + timedelta(hours=index)) for index in range(1, count + 1)]

    def test_current_month_items_newest_first_at_most_six(self):
        models = sorted(self._models(8), key=lambda model: model["timestamp"], reverse=True)
        section = new_this_month(models, [], {}, NOW)
        self.assertEqual(section["title"], "New this month")
        self.assertEqual([model["id"] for model in section["models"]], [8, 7, 6, 5, 4, 3])
        self.assertEqual(section["models"][0]["url"], "/model/vision/8")
        self.assertEqual(section["models"][0]["date"], (MARCH + timedelta(days=1, hours=8)).date())

    def test_models_of_the_feed_are_not_repeated(self):
        models = sorted(self._models(4), key=lambda model: model["timestamp"], reverse=True)
        section = new_this_month(models, [_news(date(2031, 3, 2))], {}, NOW, feed_ids={4, 3})
        self.assertEqual([model["id"] for model in section["models"]], [2, 1])

    def test_language_models_link_to_their_domain(self):
        models = [_model(1, NOW, domain="language")] + self._models(2)
        section = new_this_month(models, [], {}, NOW)
        self.assertEqual(section["models"][0]["url"], "/model/language/1")

    def test_fewer_than_three_items_falls_back_to_thirty_days(self):
        early = datetime(2031, 3, 3, 12, tzinfo=timezone.utc)
        models = [_model(1, early - timedelta(days=1)), _model(2, early - timedelta(days=20)),
                  _model(3, early - timedelta(days=31))]
        news = [_news(date(2031, 2, 14))]
        section = new_this_month(models, news, {}, early)
        self.assertEqual(section["title"], "New in the last 30 days")
        self.assertEqual([model["id"] for model in section["models"]], [1, 2])
        self.assertEqual([item["name"] for item in section["benchmarks"]], ["Example2031"])

    def test_three_items_keep_the_calendar_month(self):
        early = datetime(2031, 3, 3, 12, tzinfo=timezone.utc)
        models = [_model(1, early), _model(2, early - timedelta(days=1)),
                  _model(3, early - timedelta(days=10))]
        section = new_this_month(models, [_news(date(2031, 3, 1))], {}, early)
        self.assertEqual(section["title"], "New this month")
        self.assertEqual([model["id"] for model in section["models"]], [1, 2])

    def test_empty_period_gives_an_empty_section(self):
        self.assertEqual(new_this_month([], [], {}, NOW), {})
        old = [_model(1, NOW - timedelta(days=40))]
        self.assertEqual(new_this_month(old, [], {}, NOW), {})

    def test_first_time_rule(self):
        models = [
            _model(1, NOW, submitter_id=11, submitter="New Person"),
            _model(2, NOW, submitter_id=12, submitter="Returning Person"),
            _model(3, NOW, submitter_id=13, submitter=None),            # hidden name
            _model(4, NOW, submitter_id=14, submitter=None),            # hidden name
            _model(5, NOW, submitter_id=activity.SERVICE_ACCOUNT_ID, submitter="Service"),
            _model(6, NOW - timedelta(hours=1), submitter_id=11, submitter="New Person"),
        ]
        firsts = {11: MARCH + timedelta(days=2), 12: MARCH - timedelta(days=200),
                  13: MARCH, 14: MARCH + timedelta(days=1),
                  activity.SERVICE_ACCOUNT_ID: MARCH + timedelta(days=3)}
        section = new_this_month(models, [], firsts, NOW)
        self.assertEqual(section["contributors"], ["New Person"])
        self.assertEqual(section["contributors_hidden"], 2)

    def test_a_submitter_without_a_known_first_submission_is_not_new(self):
        section = new_this_month(self._models(3), [], {}, NOW)
        self.assertEqual(section["contributors"], [])
        self.assertEqual(section["contributors_hidden"], 0)

    def test_benchmark_names_drop_the_announcement_suffix(self):
        news = [_news(date(2031, 3, 2), text="V4 single-unit (Cowley2026) benchmark added"),
                _news(date(2031, 3, 3), text="Plain text", slug=None)]
        section = new_this_month(self._models(2), news, {}, NOW)
        self.assertEqual(section["benchmarks"], [
            {"name": "Plain text", "url": None, "date": date(2031, 3, 3)},
            {"name": "V4 single-unit (Cowley2026)", "url": "/vision/leaderboard?new=example",
             "date": date(2031, 3, 2)}])


def _post(index, excerpt="A short excerpt."):
    return SimpleNamespace(title=f"Post {index}", created_at=datetime(2031, 1, index),
                           excerpt=excerpt, get_absolute_url=lambda: f"/blog/post-{index}/")


class BlogTeaserTests(SimpleTestCase):
    def test_latest_three_posts(self):
        posts = blog_teaser(lambda: [_post(5), _post(4), _post(3), _post(2)])
        self.assertEqual([post["title"] for post in posts], ["Post 5", "Post 4", "Post 3"])
        self.assertEqual(posts[0], {"title": "Post 5", "url": "/blog/post-5/",
                                    "date": date(2031, 1, 5), "summary": "A short excerpt."})

    def test_long_excerpts_are_shortened_on_a_word(self):
        summary = blog_teaser(lambda: [_post(1, "word " * 100)])[0]["summary"]
        self.assertLessEqual(len(summary), activity.BLOG_SUMMARY_CHARS + 1)
        self.assertTrue(summary.endswith("word\u2026"))
        self.assertIsNone(blog_teaser(lambda: [_post(1, "")])[0]["summary"])

    def test_loader_failure_gives_an_empty_section(self):
        def broken():
            raise OSError("disk")
        with self.assertLogs("benchmarks.views.activity", level="WARNING"):
            self.assertEqual(blog_teaser(broken), [])

    def test_real_blog_posts_load(self):
        posts = blog_teaser()
        self.assertLessEqual(len(posts), 3)
        for post in posts:
            self.assertTrue(post["url"].startswith("/blog/"))


class ActivityPartialTests(SimpleTestCase):
    def test_numbers_row(self):
        html = render_to_string("benchmarks/home/_home_activity.html", {"activity_stats": [
            {"value": 3, "label": "new models submitted this week", "link": None},
            {"value": 2, "label": "new benchmarks added this month", "link": "/vision/leaderboard?new=x"},
        ]})
        self.assertIn('class="home-stats"', html)
        self.assertIn('<span class="home-stats__value">3</span>', html)
        self.assertIn('href="/vision/leaderboard?new=x"', html)
        self.assertNotIn("home-stats", render_to_string("benchmarks/home/_home_activity.html", {}))

    def test_new_this_month_groups(self):
        section = new_this_month(
            [_model(1, NOW, submitter_id=11, submitter="New Person"),
             _model(2, NOW, submitter_id=12, submitter=None)],
            [_news(date(2031, 3, 2))], {11: NOW, 12: NOW}, NOW)
        html = render_to_string("benchmarks/home/_home_new_this_month.html", {"new_this_month": section})
        self.assertIn("New this month", html)
        self.assertIn('href="/model/vision/1"', html)
        self.assertIn("First-time submitters", html)
        self.assertIn("New Person", html)
        self.assertIn("+1 more", html)
        self.assertIn('href="/vision/leaderboard?new=example"', html)

    def test_only_hidden_submitters(self):
        section = new_this_month([_model(1, NOW, submitter_id=12, submitter=None)], [], {12: NOW}, NOW)
        html = render_to_string("benchmarks/home/_home_new_this_month.html", {"new_this_month": section})
        self.assertIn("1 new submitter<", html)
        self.assertNotIn(" more<", html)


def _user(name, host, **fields):
    token = uuid.uuid4().hex[:12]
    return User.objects.create(email=f"activity-{token}@{host}", display_name=name,
                               is_active=fields.pop("is_active", True), **fields)


class ActivityDatabaseTests(TestCase):
    """Own rows only (unique names, hosts and a "now" in 2031); counts are compared with a
    baseline, so real rows of a populated database do not change the result."""

    @classmethod
    def setUpTestData(cls):
        cls.service, created = User.objects.get_or_create(
            id=activity.SERVICE_ACCOUNT_ID,
            defaults={"email": f"activity-service-{uuid.uuid4().hex[:8]}@service.invalid",
                      "display_name": "Brain-Score", "is_active": True})
        if created:  # empty database: move the id sequence past the explicit id
            with connection.cursor() as cursor:
                cursor.execute("SELECT setval(pg_get_serial_sequence('brainscore_user', 'id'), "
                               "(SELECT MAX(id) FROM brainscore_user))")
        cls.root, _ = BenchmarkType.objects.get_or_create(
            identifier="average_vision",
            defaults={"domain": "vision", "visible": True, "order": 0, "owner": cls.service})
        cls.leaf = BenchmarkType.objects.create(
            identifier=f"ActivityTest{uuid.uuid4().hex[:8]}", domain="vision", visible=True,
            parent=cls.root, order=0, owner=cls.service)
        cls.instance = BenchmarkInstance.objects.create(benchmark_type=cls.leaf, version=1, ceiling=1)
        cls.tag = uuid.uuid4().hex[:8]

    def _submission(self, user, timestamp):
        submission = Submission.objects.create(submitter=user, jenkins_id=0, status="successful")
        Submission.objects.filter(id=submission.id).update(timestamp=timestamp)
        return submission

    def _scored_model(self, user, timestamp, public=True, domain="vision", submission=None):
        submission = submission or self._submission(user, timestamp)
        model = Model.objects.create(name=f"activity-{self.tag}-{Model.objects.count()}", owner=user,
                                     submission=submission, public=public, domain=domain)
        Score.objects.create(benchmark=self.instance, model=model, score_raw=0.5, score_ceiled=0.5,
                             error=0, start_timestamp=timestamp)
        return model

    def _refresh(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT refresh_all_materialized_views()")

    def test_models_first_submissions_and_institutions(self):
        baseline = count_institutions(activity.institution_hosts())
        new = _user("New Researcher", f"cs.u{self.tag}.edu")
        returning = _user("Returning Researcher", f"u{self.tag}.edu")      # same institution
        hidden = _user("Anonymous User", f"lab{self.tag}.ac.uk")
        public_mail = _user("Mail Person", "gmail.com")
        staff = _user("Team Tester", f"team{self.tag}.org", is_staff=True)
        inactive = _user("Old Account", f"old{self.tag}.org", is_active=False)
        _user("No Submission", f"none{self.tag}.org")

        self._submission(returning, MARCH - timedelta(days=300))
        new_model = self._scored_model(new, NOW - timedelta(days=2))
        self._scored_model(new, NOW - timedelta(days=3), public=False)
        returning_model = self._scored_model(returning, MARCH + timedelta(days=1))
        hidden_model = self._scored_model(hidden, NOW - timedelta(hours=3), domain="vision")
        self._scored_model(public_mail, MARCH - timedelta(days=60))
        for user in (staff, inactive, self.service):
            self._submission(user, NOW - timedelta(days=1))
        self._refresh()

        self.assertEqual(count_institutions(activity.institution_hosts()), baseline + 2)

        with self.assertNumQueries(3):
            result = build_activity(NOW, [_news(date(2031, 3, 4))])
        stats = {stat["label"]: stat["value"] for stat in result["activity_stats"]}
        self.assertEqual(stats["new models submitted this week"], 2)
        self.assertEqual(stats["new models submitted this month"], 3)
        self.assertEqual(stats["new benchmark added this month"], 1)
        self.assertEqual(stats["institutions participating"], baseline + 2)

        section = result["new_this_month"]
        self.assertEqual(section["title"], "New this month")
        self.assertEqual([model["id"] for model in section["models"]],
                         [hidden_model.id, new_model.id, returning_model.id])
        self.assertEqual(section["models"][0]["submitter"], None)
        self.assertEqual(section["models"][1]["submitter"], "New Researcher")
        self.assertEqual(section["contributors"], ["New Researcher"])
        self.assertEqual(section["contributors_hidden"], 1)

        text = repr({key: result[key] for key in ("activity_stats", "new_this_month")})
        for host in (f"u{self.tag}.edu", f"lab{self.tag}.ac.uk", "gmail", "@", "activity-"):
            self.assertNotIn(host, text.replace(f"activity-{self.tag}", ""))

    @override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                           "LOCATION": "home-activity-tests"}})
    def test_cached_object_holds_no_domain_and_the_page_renders(self):
        from benchmarks.views.landing import CACHE_KEY, landing_context
        user = _user("Cache Person", f"cache{self.tag}.edu")
        self._scored_model(user, NOW - timedelta(days=1))
        self._refresh()
        cache.clear()
        context = landing_context(NOW)
        cached = cache.get(CACHE_KEY)
        self.assertIsNotNone(cached)
        for key in ("activity_stats", "new_this_month", "blog_posts"):
            self.assertIn(key, cached)
        self.assertNotIn(f"cache{self.tag}", repr(cached))
        self.assertNotIn("@", repr({key: cached[key] for key in ("activity_stats", "new_this_month")}))
        self.assertEqual(context["new_this_month"]["contributors"], ["Cache Person"])
        cache.clear()

    def test_database_failure_gives_empty_sections(self):
        with patch.object(activity.FinalModelContext.objects, "filter",
                          side_effect=DatabaseError("unavailable")), \
                self.assertLogs("benchmarks.views.activity", level="WARNING") as logs:
            result = build_activity(NOW, [_news(date(2031, 3, 4))])
        self.assertEqual(result["activity_stats"], [])
        self.assertEqual(result["new_this_month"], {})
        self.assertIn("DatabaseError", "\n".join(logs.output))
        self.assertNotIn("unavailable", "\n".join(logs.output))


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                                       "LOCATION": "home-activity-empty"}})
class EmptyHomepageTests(TestCase):
    def test_homepage_without_activity_renders_no_empty_section(self):
        cache.clear()
        empty = {"activity_stats": [], "new_this_month": {}, "blog_posts": []}
        with patch("benchmarks.views.landing.build_activity", return_value=empty), \
                patch("benchmarks.views.landing.blog_teaser", return_value=[]):
            response = self.client.get("/")
        cache.clear()
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for name in ("home-stats", "home-new", "home-blog"):
            self.assertNotIn(name, html)

    def test_landing_database_failure_keeps_the_blog(self):
        from benchmarks.views.landing import landing_context
        cache.clear()
        with patch("benchmarks.views.landing.FinalModelContext.objects.filter",
                   side_effect=DatabaseError("unavailable")), \
                patch("benchmarks.views.landing.blog_teaser", return_value=[{"title": "T"}]):
            context = landing_context(NOW)
        cache.clear()
        self.assertEqual(context["activity_stats"], [])
        self.assertEqual(context["new_this_month"], {})
        self.assertEqual(context["blog_posts"], [{"title": "T"}])
