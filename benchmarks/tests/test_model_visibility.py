"""The model page follows the live ``Model.public`` flag, not the materialized view.

The view ``FinalModelContext`` changes only at its next refresh. A visitor without rights (not
the owner, not the submitter, not a superuser) who asks for the page of a model that is private
now gets exactly the response of an unknown model id (404), also when the view row still says
public and also when the anonymous page cache holds the public page. Visitors with rights keep
the private page. Model names start with ``zzvis`` and emails end in ``.invalid``, so real rows
do not collide. The class refreshes the materialized views: it is skipped on the shared Jenkins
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

from benchmarks.models import BenchmarkInstance, BenchmarkType, Model, Score, Submission, User
from benchmarks.views.model import MODEL_PAGE_CACHE_CONTROL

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


def _statements(captured):
    return [q['sql'] for q in captured.captured_queries if 'SAVEPOINT' not in q['sql'].upper()]


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Refreshes the materialized views: run with web.metadata_test_settings on a disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class ModelPageVisibilityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        def user(key, **extra):
            return User.objects.create(email=f'vis-{key}@example.invalid', display_name=f'Vis {key.title()}',
                                       is_active=True, **extra)
        cls.owner = user('owner')
        cls.submitter = user('submitter')  # submitted the private models of the owner
        cls.other = user('other')
        cls.admin = user('admin', is_superuser=True, is_staff=True)
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier='average_vision', defaults=dict(owner=cls.owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier='zzvis-leaf', owner=cls.owner, visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        submission = Submission.objects.create(submitter=cls.submitter, jenkins_id=0)

        def model(name, public):
            created = Model.objects.create(name=name, owner=cls.owner, public=public, submission=submission)
            Score.objects.create(model=created, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
            return created

        cls.public = model('zzvis_public', True)
        cls.private = model('zzvis_private', False)
        cls.toggled = model('zzvis_toggled', True)  # public in the view; tests make it private
        _refresh_views()
        cls.absent_id = Model.objects.order_by('-pk').values_list('pk', flat=True).first() + 100000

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

    def make_private(self, model):
        Model.objects.filter(pk=model.pk).update(public=False)  # the view row stays as it is

    def toggle(self, model, public):
        response = self.client_for(self.owner).post(
            '/profile/public-ajax/', data=json.dumps({'id': model.pk, 'public': public}),
            content_type='application/json')
        self.assertEqual(response.status_code, 200)

    def assert_like_unknown_id(self, model, client):
        """Status, headers and body equal to the response of an id that does not exist."""
        with override_settings(DEBUG=False):
            response = client.get(f'/model/vision/{model.pk}')
            unknown = client.get(f'/model/vision/{self.absent_id}')
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(dict(response.headers), dict(unknown.headers))
        self.assertEqual(response.content, unknown.content)
        for secret in (model.name, 'Vis Owner', 'vis-owner@', 'Vis Submitter', 'vis-submitter@'):
            self.assertNotIn(secret, response.content.decode())

    def assert_private_page(self, response, model):
        html = response.content.decode()
        self.assertIn(_hero(f'Anonymous Model #{model.pk}'), html)
        self.assertIn('was not made public', html)
        self.assertNotIn(_hero(model.name), html)
        self.assertIsNone(response.context['metadata_edit_url'])
        self.assertTrue(response.context['submission_details_visible'])
        self.assertIsNotNone(response.context['model_metadata'])

    # Public models

    def test_public_model_shows_its_name(self):
        for user in (None, self.other, self.owner, self.submitter, self.admin):
            with self.subTest(user=user):
                self.assertIn(_hero('zzvis_public'), self.get(self.public, user).content.decode())

    # Visitors without rights: the response of an unknown id

    def test_private_model_is_not_found_for_visitors_without_rights(self):
        for user in (None, self.other):
            with self.subTest(user=user):
                self.assert_like_unknown_id(self.private, self.client_for(user))

    def test_now_private_model_with_a_stale_public_row_is_not_found(self):
        self.make_private(self.toggled)
        for user in (None, self.other):
            with self.subTest(user=user):
                self.assert_like_unknown_id(self.toggled, self.client_for(user))

    def test_cached_anonymous_page_is_not_served_after_the_toggle(self):
        anonymous = self.client_for(None)
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled, client=anonymous).content.decode())
        self.toggle(self.toggled, False)  # no cache clear; the view still says public
        self.assert_like_unknown_id(self.toggled, anonymous)
        self.toggle(self.toggled, True)
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled, client=anonymous).content.decode())

    # Visitors with rights: today's private page

    def test_private_model_page_for_owner_submitter_and_superuser(self):
        self.make_private(self.toggled)
        for model in (self.private, self.toggled):
            for user in (self.owner, self.submitter, self.admin):
                with self.subTest(model=model.name, user=user):
                    response = self.get(model, user)
                    self.assert_private_page(response, model)
                    self.assertEqual(response.context['submitter_badges'], [])
                    self.assertFalse(response.context['model'].public)

    def test_now_private_page_for_rights_equals_the_page_after_the_refresh(self):
        self.make_private(self.toggled)
        users = (self.owner, self.submitter, self.admin)
        stale = {user: _body(self.get(self.toggled, user)) for user in users}
        _refresh_views()  # the view now says private
        cache.clear()
        for user in users:
            with self.subTest(user=user):
                self.assertEqual(stale[user], _body(self.get(self.toggled, user)))

    # Private to public while the view is stale: today's behavior, kept

    def test_now_public_model_keeps_the_private_presentation_until_the_refresh(self):
        self.make_private(self.toggled)
        _refresh_views()  # the view says private
        Model.objects.filter(pk=self.toggled.pk).update(public=True)  # the view still says private
        html = self.get(self.toggled).content.decode()
        self.assertIn(_hero(f'Anonymous Model #{self.toggled.pk}'), html)
        _refresh_views()
        cache.clear()
        self.assertIn(_hero('zzvis_toggled'), self.get(self.toggled).content.decode())

    # Cost

    def test_anonymous_cache_hit_costs_one_query(self):
        anonymous = self.client_for(None)
        first = _body(self.get(self.public, client=anonymous))  # fills the page cache
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(first, _body(self.get(self.public, client=anonymous)))
        statements = _statements(captured)
        self.assertEqual(len(statements), 1, statements)
        self.assertIn('"brainscore_model"', statements[0])

    def test_not_found_costs_one_query_and_builds_no_context(self):
        with CaptureQueriesContext(connection) as captured, \
                mock.patch('benchmarks.views.model.get_context') as get_context:
            response = self.client_for(None).get(f'/model/vision/{self.private.pk}')
        self.assertEqual(response.status_code, 404)
        get_context.assert_not_called()
        self.assertEqual(len(_statements(captured)), 1, _statements(captured))

    def test_live_check_is_one_query_in_a_render(self):
        with CaptureQueriesContext(connection) as captured:
            self.get(self.private, self.owner)
        live = [sql for sql in _statements(captured)
                if sql.startswith('SELECT "brainscore_model"."public" AS "public", "brainscore_model"."owner_id"')]
        self.assertEqual(len(live), 1, live)

    # Cache headers

    def test_every_page_requires_revalidation(self):
        anonymous = self.client_for(None)
        responses = {
            'anonymous public, rendered': self.get(self.public, client=anonymous),
            'anonymous public, from the server cache': self.get(self.public, client=anonymous),
            'owner, private': self.get(self.private, self.owner),
            'other user, public': self.get(self.public, self.other),
        }
        for label, response in responses.items():
            with self.subTest(label):
                self.assertEqual(response['Cache-Control'], MODEL_PAGE_CACHE_CONTROL)
                self.assertFalse(response.has_header('Expires'))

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
        self.assert_like_unknown_id(self.toggled, self.client_for(None))
