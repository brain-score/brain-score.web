"""The model page follows the live ``Model.public`` flag, not the materialized view.

The view ``FinalModelContext`` changes only at its next refresh. After a model goes from
public to private (``PublicAjax``), the page must give every visitor who is not the owner,
the submitter or a superuser the response of a private model, also from the anonymous page
cache. Model names start with ``zzvis`` and emails end in ``.invalid``, so real rows do not
collide. The class refreshes the materialized views: it is skipped on the shared Jenkins
database.
"""
import json
import os
import re
from unittest import mock, skipIf

from django.conf import settings
from django.core.cache import cache, caches
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, User

# The production cache options (web/settings.py) against a port where no server listens.
_DEAD_REDIS = {
    'BACKEND': 'django_redis.cache.RedisCache',
    'LOCATION': 'redis://127.0.0.1:1/0',
    'OPTIONS': {
        'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        'CONNECTION_POOL_KWARGS': {'socket_timeout': 1, 'socket_connect_timeout': 1},
        'IGNORE_EXCEPTIONS': True,
    },
}
_CSRF = re.compile(r'(csrfmiddlewaretoken" value="|csrf_token = ")[^"]*')


def _refresh_views():
    with connection.cursor() as cursor:
        cursor.execute('SELECT refresh_all_materialized_views()')


def _body(response):
    """The page body without the per-request CSRF value."""
    return _CSRF.sub(r'\1', response.content.decode())


def _hero(name):
    return f'<h1 class="title">{name}</h1>'


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Refreshes the materialized views: run with web.metadata_test_settings on a disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class ModelPageVisibilityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create(email='vis-owner@example.invalid', display_name='Vis Owner',
                                        is_active=True)
        cls.other = User.objects.create(email='vis-other@example.invalid', display_name='Vis Other',
                                        is_active=True)
        cls.admin = User.objects.create(email='vis-admin@example.invalid', display_name='Vis Admin',
                                        is_active=True, is_superuser=True, is_staff=True)
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier='average_vision', defaults=dict(owner=cls.owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier='zzvis-leaf', owner=cls.owner, visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)

        def model(name, public):
            created = Model.objects.create(name=name, owner=cls.owner, public=public)
            Score.objects.create(model=created, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
            return created

        cls.public = model('zzvis_public', True)
        cls.private = model('zzvis_private', False)
        cls.toggled = model('zzvis_toggled', True)  # public in the view; tests make it private
        _refresh_views()

    def setUp(self):
        cache.clear()
        # benchmarks.utils warns once per page that the test settings have no 'redis' cache
        env = mock.patch.dict(os.environ, {'DJANGO_ENV': 'test'})
        env.start()
        self.addCleanup(env.stop)

    def client_for(self, user):
        client = Client()
        if user is not None:
            client.force_login(user)
        return client

    def get(self, model, user=None, client=None):
        response = (client or self.client_for(user)).get(f'/model/vision/{model.pk}')
        self.assertEqual(response.status_code, 200)
        return response

    def toggle(self, model, public):
        response = self.client_for(self.owner).post(
            '/profile/public-ajax/', data=json.dumps({'id': model.pk, 'public': public}),
            content_type='application/json')
        self.assertEqual(response.status_code, 200)

    def assert_private_page(self, response, model):
        html = response.content.decode()
        self.assertIn(f'Anonymous Model #{model.pk}', html)
        self.assertIn('was not made public', html)
        self.assertNotIn(_hero(model.name), html)
        self.assertNotIn(f'<title>Brain-Score - {model.name}', html)
        self.assertIsNone(response.context['metadata_edit_url'])

    # Public and always-private models (today's behavior, kept)

    def test_public_model_shows_its_name(self):
        for user in (None, self.other, self.owner, self.admin):
            with self.subTest(user=user):
                self.assertIn(_hero('zzvis_public'), self.get(self.public, user).content.decode())

    def test_private_model_is_redacted_for_every_visitor(self):
        for user in (None, self.other, self.owner, self.admin):
            with self.subTest(user=user):
                self.assert_private_page(self.get(self.private, user), self.private)

    def test_private_model_details_only_for_owner_and_superuser(self):
        for user, visible in ((None, False), (self.other, False), (self.owner, True), (self.admin, True)):
            with self.subTest(user=user):
                response = self.get(self.private, user)
                self.assertEqual(bool(response.context['submission_details_visible']), visible)
                self.assertEqual(response.context['model_metadata'] is not None, visible)

    # Public to private while the view is stale

    def test_now_private_model_gives_the_private_page(self):
        Model.objects.filter(pk=self.toggled.pk).update(public=False)  # the view still says public
        for user in (None, self.other, self.owner, self.admin):
            with self.subTest(user=user):
                response = self.get(self.toggled, user)
                self.assert_private_page(response, self.toggled)
                self.assertEqual(response.context['submitter_badges'], [])
                self.assertFalse(response.context['model'].public)

    def test_now_private_page_equals_the_page_after_the_refresh(self):
        Model.objects.filter(pk=self.toggled.pk).update(public=False)
        users = (None, self.other, self.owner, self.admin)
        stale = {user: _body(self.get(self.toggled, user)) for user in users}
        _refresh_views()  # the view now says private
        cache.clear()
        for user in users:
            with self.subTest(user=user):
                self.assertEqual(stale[user], _body(self.get(self.toggled, user)))

    def test_now_private_model_keeps_the_details_for_owner_and_superuser(self):
        Model.objects.filter(pk=self.toggled.pk).update(public=False)
        for user, visible in ((None, False), (self.other, False), (self.owner, True), (self.admin, True)):
            with self.subTest(user=user):
                response = self.get(self.toggled, user)
                self.assertEqual(bool(response.context['submission_details_visible']), visible)

    def test_cached_anonymous_page_is_not_served_after_the_toggle(self):
        anonymous = self.client_for(None)
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled, client=anonymous).content.decode())
        self.toggle(self.toggled, False)  # no cache clear; the view still says public
        self.assert_private_page(self.get(self.toggled, client=anonymous), self.toggled)
        self.toggle(self.toggled, True)
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled, client=anonymous).content.decode())

    def test_anonymous_cache_hit_costs_one_query(self):
        anonymous = self.client_for(None)
        for model in (self.public, self.private):
            with self.subTest(model=model.name):
                first = _body(self.get(model, client=anonymous))  # fills the page cache
                with CaptureQueriesContext(connection) as captured:
                    self.assertEqual(first, _body(self.get(model, client=anonymous)))
                statements = [q['sql'] for q in captured.captured_queries if 'SAVEPOINT' not in q['sql'].upper()]
                self.assertEqual(len(statements), 1, statements)
                self.assertIn('"brainscore_model"', statements[0])

    def test_cached_private_page_is_not_served_after_the_model_is_public_again(self):
        anonymous = self.client_for(None)
        self.get(self.toggled, client=anonymous)  # cached under "public"
        self.toggle(self.toggled, False)
        self.assert_private_page(self.get(self.toggled, client=anonymous), self.toggled)  # cached under "private"
        self.toggle(self.toggled, True)
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled, client=anonymous).content.decode())

    def test_live_check_adds_one_query_to_a_render(self):
        with CaptureQueriesContext(connection) as captured:
            self.get(self.private, self.owner)
        live = [q['sql'] for q in captured.captured_queries
                if 'FROM "brainscore_model" WHERE "brainscore_model"."id" =' in q['sql']
                and 'SELECT "brainscore_model"."public"' in q['sql']]
        self.assertEqual(len(live), 1, live)

    # Private to public while the view is stale: today's behavior, kept

    def test_now_public_model_keeps_the_private_page_until_the_refresh(self):
        Model.objects.filter(pk=self.toggled.pk).update(public=False)
        _refresh_views()  # the view says private
        Model.objects.filter(pk=self.toggled.pk).update(public=True)  # the view still says private
        self.assert_private_page(self.get(self.toggled), self.toggled)
        _refresh_views()
        cache.clear()
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled).content.decode())

    # Redis failure

    @override_settings(CACHES={'default': _DEAD_REDIS, 'redis': _DEAD_REDIS})
    def test_redis_failure_fails_closed_and_public_page_still_renders(self):
        from django_redis.exceptions import ConnectionInterrupted
        self.assertIsNone(caches['default'].get('zzvis-probe'))  # IGNORE_EXCEPTIONS: a miss
        with self.assertRaises(ConnectionInterrupted):
            caches['default'].client.get('zzvis-probe')  # the server is down
        self.assertIn(_hero('zzvis_public'), self.get(self.public).content.decode())
        with self.assertLogs('benchmarks.home_cache', level='WARNING'):
            self.toggle(self.toggled, False)  # the homepage cache invalidation fails and logs
        self.assert_private_page(self.get(self.toggled), self.toggled)
