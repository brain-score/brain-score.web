"""Homepage community activity (benchmarks/views/activity.py): numbers row, "New this month",
blog teaser. Pure rules run with a fixed "now"; the database tests create their own rows with
unique names and hosts, so they also pass on a populated database."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.core.cache.backends.base import DEFAULT_TIMEOUT
from django_redis.exceptions import ConnectionInterrupted
from django.db import DatabaseError, connection
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings

from benchmarks import home_cache
from benchmarks.models import (BenchmarkInstance, BenchmarkType, FinalModelContext, Model, Score,
                               Submission, User)
from benchmarks.views import activity
from benchmarks.views.activity import (
    activity_stats, blog_teaser, build_activity, count_institutions, new_this_month,
    registrable_domain,
)
from benchmarks.views.landing import landing_context

NOW = datetime(2031, 3, 18, 12, 0, tzinfo=timezone.utc)
def _payload():
    """The cached homepage payload of the current generation, or None."""
    ok, generation = home_cache.read_generation()
    return home_cache.read_payload(generation)[1] if ok else None


LOCAL_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                           "LOCATION": "home-activity-tests"}}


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


WEEK_START = NOW - timedelta(days=7)
WINDOW_START = NOW - timedelta(days=30)


class ActivityStatsTests(SimpleTestCase):
    def test_seven_and_thirty_day_counts_with_singular_and_plural(self):
        models = [_model(1, NOW - timedelta(days=1)), _model(2, NOW - timedelta(days=10)),
                  _model(3, NOW - timedelta(days=29))]
        self.assertEqual(_labels(activity_stats(models, [], 0, NOW)), [
            "1 new model in the last 7 days", "3 new models in the last 30 days"])

    def test_window_starts_are_inclusive(self):
        models = [_model(1, WEEK_START), _model(2, WEEK_START - timedelta(seconds=1)),
                  _model(3, WINDOW_START), _model(4, WINDOW_START - timedelta(seconds=1))]
        self.assertEqual(_labels(activity_stats(models, [], 0, NOW)), [
            "1 new model in the last 7 days", "3 new models in the last 30 days"])

    def test_a_month_boundary_does_not_hide_a_count(self):
        # review case: one model on March 2 and one three days earlier
        march2 = datetime(2031, 3, 2, 12, tzinfo=timezone.utc)
        models = [_model(1, march2), _model(2, march2 - timedelta(days=3))]
        self.assertEqual(_labels(activity_stats(models, [], 0, march2)), [
            "2 new models in the last 7 days"])
        models.append(_model(3, march2 - timedelta(days=20)))
        self.assertEqual(_labels(activity_stats(models, [], 0, march2)), [
            "2 new models in the last 7 days", "3 new models in the last 30 days"])

    def test_later_rows_than_now_do_not_count(self):
        later = [_model(1, NOW + timedelta(seconds=1))]
        self.assertEqual(activity_stats(later, [_news(date(2031, 3, 19))], 0, NOW), [])
        self.assertEqual(new_this_month(later, [_news(date(2031, 3, 19))], {101: NOW}, NOW), {})

    def test_thirty_days_are_shown_when_seven_are_zero(self):
        stats = activity_stats([_model(1, NOW - timedelta(days=12))], [], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new model in the last 30 days"])

    def test_zero_values_are_left_out(self):
        old = _model(1, WINDOW_START - timedelta(days=1))
        self.assertEqual(activity_stats([old], [], 0, NOW), [])
        self.assertEqual(activity_stats([], [_news(date(2031, 2, 15))], 0, NOW), [])

    def test_benchmarks_count_news_entries_of_thirty_days(self):
        news = [
            _news(date(2031, 3, 10), slug="newest"), _news(date(2031, 2, 16), slug="first-day"),
            _news(date(2031, 2, 15), slug="too-old"),
            {"date": date(2031, 3, 12), "text": "Blog: a story", "link": "/blog/x/", "slug": None,
             "benchmarks": []},
            {"date": None, "text": "Undated benchmarks added", "link": None, "slug": "u",
             "benchmarks": ["U*"]},
        ]
        stats = activity_stats([], news, 0, NOW)
        self.assertEqual(_labels(stats), ["2 new benchmarks in the last 30 days"])
        self.assertEqual(stats[0]["link"], "/vision/leaderboard?new=newest")
        stats = activity_stats([], news[1:2], 0, NOW)
        self.assertEqual(_labels(stats), ["1 new benchmark in the last 30 days"])

    def test_institutions(self):
        self.assertEqual(_labels(activity_stats([], [], 47, NOW)), ["47 institutions participating"])
        self.assertEqual(_labels(activity_stats([], [], 1, NOW)), ["1 institution participating"])


class NewInThirtyDaysTests(SimpleTestCase):
    def _models(self, count, start=NOW - timedelta(days=5)):
        return [_model(index, start + timedelta(hours=index)) for index in range(1, count + 1)]

    def test_items_newest_first_at_most_six(self):
        models = sorted(self._models(8), key=lambda model: model["timestamp"], reverse=True)
        section = new_this_month(models, [], {}, NOW)
        self.assertEqual(section["title"], "New in the last 30 days")
        self.assertEqual([model["id"] for model in section["models"]], [8, 7, 6, 5, 4, 3])
        self.assertEqual(section["models"][0]["url"], "/model/vision/8")
        self.assertEqual(section["models"][0]["date"], (NOW - timedelta(days=5) + timedelta(hours=8)).date())

    def test_models_of_the_feed_are_not_repeated(self):
        models = sorted(self._models(4), key=lambda model: model["timestamp"], reverse=True)
        section = new_this_month(models, [_news(date(2031, 3, 2))], {}, NOW, feed_ids={4, 3})
        self.assertEqual([model["id"] for model in section["models"]], [2, 1])

    def test_language_models_link_to_their_domain(self):
        models = [_model(1, NOW, domain="language")] + self._models(2)
        section = new_this_month(models, [], {}, NOW)
        self.assertEqual(section["models"][0]["url"], "/model/language/1")

    def test_the_window_is_thirty_days_with_an_inclusive_start(self):
        early = datetime(2031, 3, 3, 12, tzinfo=timezone.utc)
        models = [_model(1, early - timedelta(days=1)), _model(2, early - timedelta(days=30)),
                  _model(3, early - timedelta(days=30, seconds=1))]
        news = [_news(date(2031, 2, 1)), _news(date(2031, 1, 31), slug="old")]
        section = new_this_month(models, news, {}, early)
        self.assertEqual(section["title"], "New in the last 30 days")
        self.assertEqual([model["id"] for model in section["models"]], [1, 2])
        self.assertEqual([item["url"] for item in section["benchmarks"]],
                         ["/vision/leaderboard?new=example"])

    def test_empty_window_gives_an_empty_section(self):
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
            _model(7, NOW, submitter_id=15, submitter="Edge Person"),   # first exactly at start
            _model(8, NOW, submitter_id=16, submitter="Before Person"),  # first just before
        ]
        firsts = {11: NOW - timedelta(days=2), 12: NOW - timedelta(days=200),
                  13: WINDOW_START, 14: NOW - timedelta(days=1),
                  activity.SERVICE_ACCOUNT_ID: NOW - timedelta(days=3),
                  15: WINDOW_START, 16: WINDOW_START - timedelta(seconds=1)}
        section = new_this_month(models, [], firsts, NOW)
        self.assertEqual(section["contributors"], ["New Person", "Edge Person"])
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
            {"value": 3, "label": "new models in the last 7 days", "link": None},
            {"value": 2, "label": "new benchmarks in the last 30 days", "link": "/vision/leaderboard?new=x"},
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
        self.assertIn("New in the last 30 days", html)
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


class ActivityRows(TestCase):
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


class ActivityDatabaseTests(ActivityRows):
    def test_models_first_submissions_and_institutions(self):
        baseline = count_institutions(activity.institution_hosts())
        new = _user("New Researcher", f"cs.u{self.tag}.edu")
        returning = _user("Returning Researcher", f"u{self.tag}.edu")      # same institution
        hidden = _user("Anonymous User", f"lab{self.tag}.ac.uk")
        public_mail = _user("Mail Person", "gmail.com")
        staff = _user("Team Tester", f"team{self.tag}.org", is_staff=True)
        inactive = _user("Old Account", f"old{self.tag}.org", is_active=False)
        _user("No Submission", f"none{self.tag}.org")

        self._submission(returning, NOW - timedelta(days=300))
        new_model = self._scored_model(new, NOW - timedelta(days=2))
        self._scored_model(new, NOW - timedelta(days=3), public=False)
        returning_model = self._scored_model(returning, NOW - timedelta(days=10))
        hidden_model = self._scored_model(hidden, NOW - timedelta(hours=3), domain="vision")
        self._scored_model(public_mail, NOW - timedelta(days=60))
        for user in (staff, inactive, self.service):
            self._submission(user, NOW - timedelta(days=1))
        self._refresh()

        self.assertEqual(count_institutions(activity.institution_hosts()), baseline + 2)

        with self.assertNumQueries(4):  # visibility, window models, first submissions, hosts
            result = build_activity(NOW, [_news(date(2031, 3, 4))])
        stats = {stat["label"]: stat["value"] for stat in result["activity_stats"]}
        self.assertEqual(stats["new models in the last 7 days"], 2)
        self.assertEqual(stats["new models in the last 30 days"], 3)
        self.assertEqual(stats["new benchmark in the last 30 days"], 1)
        self.assertEqual(stats["institutions participating"], baseline + 2)

        section = result["new_this_month"]
        self.assertEqual(section["title"], "New in the last 30 days")
        self.assertEqual([model["id"] for model in section["models"]],
                         [hidden_model.id, new_model.id, returning_model.id])
        self.assertEqual(section["models"][0]["submitter"], None)
        self.assertEqual(section["models"][1]["submitter"], "New Researcher")
        self.assertEqual(section["contributors"], ["New Researcher"])
        self.assertEqual(section["contributors_hidden"], 1)

        text = repr({key: result[key] for key in ("activity_stats", "new_this_month")})
        for host in (f"u{self.tag}.edu", f"lab{self.tag}.ac.uk", "gmail", "@", "activity-"):
            self.assertNotIn(host, text.replace(f"activity-{self.tag}", ""))

    @override_settings(CACHES=LOCAL_CACHE)
    def test_cached_object_holds_no_domain_and_a_cold_build_runs_seven_queries(self):
        user = _user("Cache Person", f"cache{self.tag}.edu")
        self._scored_model(user, NOW - timedelta(days=1))
        self._refresh()
        cache.clear()
        # visibility, view rows, leaf ids, benchmark count, window models, first submissions,
        # institution hosts
        with self.assertNumQueries(7):
            context = landing_context(NOW)
        cached = _payload()
        self.assertIsNotNone(cached)
        for key in ("activity_stats", "new_this_month", "blog_posts"):
            self.assertIn(key, cached)
        self.assertNotIn(f"cache{self.tag}", repr(cached))
        self.assertNotIn("@", repr({key: cached[key] for key in ("activity_stats", "new_this_month")}))
        self.assertEqual(context["new_this_month"]["contributors"], ["Cache Person"])
        with self.assertNumQueries(0):
            landing_context(NOW)
        cache.clear()

    @override_settings(CACHES=LOCAL_CACHE)
    def test_owner_toggle_to_private_hides_the_model_without_a_view_refresh(self):
        owner = _user("Toggle Person", f"toggle{self.tag}.edu")
        model = self._scored_model(owner, NOW - timedelta(days=1))
        self._refresh()
        cache.clear()
        before = landing_context(NOW)  # warm entry with the model
        self.assertIn(model.id, [summary["id"] for summary in before["recent_models"]])
        self.assertEqual(before["new_this_month"]["contributors"], ["Toggle Person"])

        self.client.force_login(owner)
        response = self.client.post("/profile/public-ajax/", content_type="application/json",
                                    data=json.dumps({"id": model.id, "public": False}))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(_payload())  # the toggle started a new generation

        after = landing_context(NOW)  # cold build; the view still says public
        self.assertTrue(FinalModelContext.objects.get(model_id=model.id).public)
        for key in ("recent_models", "leaderboard_models"):
            self.assertNotIn(model.id, [summary["id"] for summary in after[key]])
        self.assertNotIn(model.id, [point["id"] for point in after["benchmark_space"]["points"]])
        section = after["new_this_month"] or {}
        self.assertNotIn(model.id, [item["id"] for item in section.get("models", [])])
        self.assertNotIn("Toggle Person", repr(after))
        self.assertNotIn(model.name, repr(after))
        self.assertNotIn("Toggle Person", self.client.get("/").content.decode())
        cache.clear()

    @override_settings(CACHES=LOCAL_CACHE)
    def test_a_renamed_submitter_shows_the_current_name(self):
        user = _user("Old Name", f"rename{self.tag}.edu")
        self._scored_model(user, NOW - timedelta(days=1))
        self._refresh()
        User.objects.filter(id=user.id).update(display_name="New Name")
        cache.clear()
        context = landing_context(NOW)
        self.assertEqual(context["recent_models"][0]["submitter"], "New Name")
        self.assertEqual(context["new_this_month"]["contributors"], ["New Name"])
        self.assertNotIn("Old Name", repr(context))
        cache.clear()

    @override_settings(CACHES=LOCAL_CACHE)
    def test_a_changed_email_with_the_domain_as_name_is_never_shown(self):
        user = _user("Domain Person", f"first{self.tag}.edu")
        self._scored_model(user, NOW - timedelta(days=1))
        self._refresh()
        domain = f"second{self.tag}.org"
        User.objects.filter(id=user.id).update(email=f"person-{self.tag}@{domain}", display_name=domain)
        cache.clear()
        context = landing_context(NOW)  # no view refresh: the view keeps the old email
        self.assertNotIn(domain, repr(context))
        self.assertNotIn(domain, repr(_payload()))
        self.assertNotIn(domain, self.client.get("/").content.decode())
        cache.clear()

    @override_settings(CACHES=LOCAL_CACHE)
    def test_an_old_cold_request_cannot_publish_after_an_invalidation(self):
        owner = _user("Race Person", f"race{self.tag}.edu")
        model = self._scored_model(owner, NOW - timedelta(days=1))
        self._refresh()
        cache.clear()
        self.client.force_login(owner)
        real_write = home_cache.write_payload
        paused = []

        def write_after_the_toggle(generation, payload):
            if not paused:  # request A: paused just before its write
                paused.append(generation)
                landing_context(NOW)  # request B fills the cache
                self.assertEqual(self.client.post(
                    "/profile/public-ajax/", content_type="application/json",
                    data=json.dumps({"id": model.id, "public": False})).status_code, 200)
            return real_write(generation, payload)  # A writes its old result

        with patch("benchmarks.views.landing.write_payload", side_effect=write_after_the_toggle):
            request_a = landing_context(NOW)
        self.assertIn(model.id, [summary["id"] for summary in request_a["recent_models"]])
        self.assertIsNotNone(home_cache.read_payload(paused[0])[1])  # A wrote to the old key

        after = landing_context(NOW)
        self.assertNotIn(model.id, [summary["id"] for summary in after["recent_models"]])
        self.assertNotIn("Race Person", repr(after))
        self.assertNotIn("Race Person", self.client.get("/").content.decode())
        cache.clear()

    @override_settings(CACHES=LOCAL_CACHE)
    def test_a_failed_invalidation_keeps_the_toggle(self):
        owner = _user("Delete Person", f"delete{self.tag}.edu")
        model = self._scored_model(owner, NOW - timedelta(days=1))
        self.client.force_login(owner)
        broken = patch("benchmarks.home_cache._store")
        with broken as store, self.assertLogs("benchmarks.home_cache", level="WARNING") as logs:
            store.return_value.set.side_effect = RuntimeError("marker.invalid")
            response = self.client.post("/profile/public-ajax/", content_type="application/json",
                                        data=json.dumps({"id": model.id, "public": False}))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Model.objects.get(id=model.id).public)
        self.assertIn("RuntimeError", "\n".join(logs.output))
        self.assertNotIn("marker.invalid", "\n".join(logs.output))

    @override_settings(CACHES=LOCAL_CACHE)
    def test_leaderboard_cache_refresh_starts_a_new_generation(self):
        from django.conf import settings
        cache.clear()
        generation = home_cache.read_generation()[1]
        home_cache.write_payload(generation, {"recent_models": []})
        response = self.client.get(f"/refresh_cache/vision/?token={settings.CACHE_REFRESH_TOKEN}")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(home_cache.read_generation()[1], generation)
        self.assertIsNone(_payload())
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


@override_settings(CACHES=LOCAL_CACHE)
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
        cache.clear()
        with patch("benchmarks.views.landing.FinalModelContext.objects.filter",
                   side_effect=DatabaseError("marker.invalid")), \
                patch("benchmarks.views.landing.blog_teaser", return_value=[{"title": "T"}]), \
                self.assertLogs("benchmarks.views.landing", level="WARNING") as logs:
            context = landing_context(NOW)
        cache.clear()
        self.assertEqual(context["activity_stats"], [])
        self.assertEqual(context["new_this_month"], {})
        self.assertEqual(context["blog_posts"], [{"title": "T"}])
        self.assertIn("DatabaseError", "\n".join(logs.output))
        self.assertNotIn("marker.invalid", "\n".join(logs.output))



def _redis_client(fail=()):
    """Patches django_redis's DefaultClient with an in-memory store (no live Redis); the
    methods named in ``fail`` raise ConnectionInterrupted, as the client does on a lost
    connection. The RedisCache wrapper (IGNORE_EXCEPTIONS) would swallow these."""
    store = {}

    def interrupted():
        try:
            raise RuntimeError("marker.invalid")
        except RuntimeError as cause:
            raise ConnectionInterrupted(connection=None) from cause

    def get(self, key, default=None, version=None, client=None):
        if "get" in fail:
            interrupted()
        return store.get(key, default)

    def set(self, key, value, timeout=DEFAULT_TIMEOUT, version=None, client=None, nx=False, xx=False):
        if "set" in fail:
            interrupted()
        if nx and key in store:
            return False
        store[key] = value
        return True

    def add(self, key, value, timeout=DEFAULT_TIMEOUT, version=None, client=None):
        if "add" in fail:
            interrupted()
        if key in store:
            return False
        store[key] = value
        return True

    def delete(self, key, version=None, prefix=None, client=None):
        if "delete" in fail:
            interrupted()
        return int(store.pop(key, None) is not None)

    return patch.multiple("django_redis.client.DefaultClient", get=get, set=set, add=add, delete=delete)


REDIS_IGNORING = {"default": {
    "BACKEND": "django_redis.cache.RedisCache", "LOCATION": "redis://127.0.0.1:6399/0",
    "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient", "IGNORE_EXCEPTIONS": True}}}


@override_settings(CACHES=REDIS_IGNORING)
class RedisOutageTests(ActivityRows):
    """The production backend policy: RedisCache with IGNORE_EXCEPTIONS, errors injected in
    its client. Real SQL is counted; nothing is replaced in the homepage code."""

    def _homepage_with_rows(self):
        user = _user("Outage Person", f"outage{self.tag}.edu")
        self._scored_model(user, NOW - timedelta(days=1))
        self._refresh()

    def _no_message(self, logs):
        self.assertNotIn("marker.invalid", "\n".join(logs.output))

    def test_read_failure_runs_only_the_shared_queries(self):
        self._homepage_with_rows()
        with _redis_client(fail={"get", "add", "set"}), \
                self.assertLogs("benchmarks.home_cache", level="WARNING") as logs:
            # visibility, view rows, leaf ids, benchmark count: no activity query
            with self.assertNumQueries(4):
                context = landing_context(NOW)
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(context["activity_stats"], [])
        self.assertEqual(context["new_this_month"], {})
        self.assertTrue(context["blog_posts"])
        self.assertTrue(context["recent_models"])
        self.assertIn("ConnectionInterrupted", "\n".join(logs.output))
        self._no_message(logs)

    def test_write_only_failure_shows_no_activity(self):
        self._homepage_with_rows()
        with _redis_client(fail={"set"}), \
                self.assertLogs("benchmarks.home_cache", level="WARNING") as logs:
            # accepted limit: the activity queries of this request run
            with self.assertNumQueries(7):
                context = landing_context(NOW)
        self.assertEqual(context["activity_stats"], [])
        self.assertEqual(context["new_this_month"], {})
        self.assertTrue(context["blog_posts"])
        self.assertIn("write failed: ConnectionInterrupted", "\n".join(logs.output))
        self._no_message(logs)

    def test_working_backend_caches_the_payload(self):
        self._homepage_with_rows()
        with _redis_client():
            with self.assertNumQueries(7):
                landing_context(NOW)
            with self.assertNumQueries(0):
                context = landing_context(NOW)
        self.assertEqual(context["new_this_month"]["contributors"], ["Outage Person"])

    def test_invalidation_failure_is_logged_and_keeps_the_toggle(self):
        owner = _user("Toggle Outage", f"toggleout{self.tag}.edu")
        model = self._scored_model(owner, NOW - timedelta(days=1))
        self.client.force_login(owner)
        with _redis_client(fail={"set"}), \
                self.assertLogs("benchmarks.home_cache", level="WARNING") as logs:
            self.assertFalse(home_cache.invalidate_landing_cache())
            response = self.client.post("/profile/public-ajax/", content_type="application/json",
                                        data=json.dumps({"id": model.id, "public": False}))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Model.objects.get(id=model.id).public)
        self.assertIn("invalidation failed: ConnectionInterrupted", "\n".join(logs.output))
        self._no_message(logs)
