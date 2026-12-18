"""Hall of Fame: reign rules (no database) and the page and helpers on a disposable PostgreSQL.

The database tests run with ``web.metadata_test_settings`` only. They write users, models and
monthly aggregates inside the test transaction. Their months are in 2099, later than any real
month, and their model names start with ``HofTest``, so the newest reigns are the test rows also
on a database that holds real rows.
"""
from unittest import skipIf
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError, connection
from django.test.utils import CaptureQueriesContext
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from benchmarks.models import Model, ModelMonthlyAggregate, User
from benchmarks.views import hall_of_fame
from benchmarks.views.hall_of_fame import (build_reigns, champion_history, champion_model_ids,
                                           compute_champion_history, month_label)


class ReignRuleTests(SimpleTestCase):
    def test_consecutive_months_merge_into_one_reign(self):
        months = ['2020-01', '2020-02', '2020-03', '2020-04']
        tied = {'2020-01': {1: 0.4}, '2020-02': {1: 0.5}, '2020-03': {2: 0.6}, '2020-04': {2: 0.55}}
        reigns = build_reigns(months, tied)
        self.assertEqual([(r['model_id'], r['first_month'], r['last_month'], r['months']) for r in reigns],
                         [(1, '2020-01', '2020-02', 2), (2, '2020-03', '2020-04', 2)])
        self.assertEqual((reigns[0]['start_score'], reigns[0]['end_score']), (0.4, 0.5))
        self.assertEqual((reigns[1]['start_score'], reigns[1]['end_score']), (0.6, 0.55))

    def test_model_can_reign_more_than_once(self):
        months = ['2020-01', '2020-02', '2020-03']
        tied = {'2020-01': {1: 0.4}, '2020-02': {2: 0.5}, '2020-03': {1: 0.6}}
        self.assertEqual([r['model_id'] for r in build_reigns(months, tied)], [1, 2, 1])

    def test_tie_previous_holder_keeps_the_spot(self):
        months = ['2020-01', '2020-02']
        tied = {'2020-01': {7: 0.5}, '2020-02': {3: 0.6, 7: 0.6}}
        reigns = build_reigns(months, tied)
        self.assertEqual(len(reigns), 1)
        self.assertEqual((reigns[0]['model_id'], reigns[0]['months']), (7, 2))

    def test_tie_without_previous_holder_goes_to_earlier_submission(self):
        months = ['2020-01', '2020-02']
        tied = {'2020-01': {9: 0.5, 4: 0.5}, '2020-02': {5: 0.7, 6: 0.7}}
        self.assertEqual([r['model_id'] for r in build_reigns(months, tied)], [4, 5])

    def test_gap_month_does_not_end_a_reign(self):
        months = ['2020-01', '2020-02', '2020-03', '2020-04']
        tied = {'2020-01': {1: 0.4}, '2020-03': {1: 0.5}, '2020-04': {2: 0.6}}
        reigns = build_reigns(months, tied)
        self.assertEqual([(r['model_id'], r['months'], r['skipped_months']) for r in reigns],
                         [(1, 2, 1), (2, 1, 0)])
        self.assertEqual(reigns[0]['last_month'], '2020-03')

    def test_gap_before_a_new_leader_is_not_counted_in_either_reign(self):
        months = ['2020-01', '2020-02', '2020-03']
        tied = {'2020-01': {1: 0.4}, '2020-03': {2: 0.5}}
        self.assertEqual([r['skipped_months'] for r in build_reigns(months, tied)], [0, 0])

    def test_no_months_and_no_leaders(self):
        self.assertEqual(build_reigns([], {}), [])
        self.assertEqual(build_reigns(['2020-01'], {}), [])

    def test_month_label(self):
        self.assertEqual(month_label('2026-03'), 'Mar 2026')
        self.assertEqual(month_label('bad'), 'bad')

    def test_display_name_hides_missing_anonymous_and_email(self):
        self.assertIsNone(hall_of_fame._display_name(None))
        self.assertIsNone(hall_of_fame._display_name('  '))
        self.assertIsNone(hall_of_fame._display_name('Anonymous User'))
        self.assertIsNone(hall_of_fame._display_name('someone@example.invalid'))
        self.assertEqual(hall_of_fame._display_name('Ada'), 'Ada')

    def test_no_core_import(self):
        import inspect
        self.assertNotIn('brainscore_core', inspect.getsource(hall_of_fame))


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Run with web.metadata_test_settings on a disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class HallOfFameDatabaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ada = User.objects.create(email='hof-ada@example.invalid', display_name='HofTest Ada')
        cls.anon = User.objects.create(email='hof-anon@example.invalid', display_name='Anonymous User')
        cls.blank = User.objects.create(email='hof-blank@example.invalid', display_name=None)
        cls.alpha = cls.model('HofTestAlpha', cls.ada)
        cls.beta = cls.model('HofTestBeta', cls.anon)
        cls.hidden = cls.model('HofTestHidden', cls.ada, public=False)
        cls.lang = cls.model('HofTestLang', cls.blank, domain='language')
        rows = [
            # 2099-01: the private model is highest, it does not count
            (cls.hidden, '2099-01', 0.999), (cls.alpha, '2099-01', 0.990), (cls.beta, '2099-01', 0.5),
            # 2099-02: no public model above 0 (gap)
            (cls.alpha, '2099-02', 0.0), (cls.hidden, '2099-02', 0.999),
            (cls.alpha, '2099-03', 0.991), (cls.beta, '2099-03', 0.2),
            (cls.beta, '2099-04', 0.995), (cls.alpha, '2099-04', 0.993),
            (cls.lang, '2099-01', 0.9),
        ]
        for model, month, score in rows:
            ModelMonthlyAggregate.objects.create(model=model, domain=model.domain, month=month, score=score)

    @classmethod
    def model(cls, name, owner, public=True, domain='vision'):
        return Model.objects.create(name=name, owner=owner, public=public, domain=domain)

    def setUp(self):
        cache.clear()

    def newest(self, domain, n):
        return champion_history(domain)[:n]

    def test_reigns_newest_first_with_gap_and_private_excluded(self):
        current, past = self.newest('vision', 2)
        self.assertEqual((current['model_id'], current['first_month'], current['is_current']),
                         (self.beta.id, '2099-04', True))
        self.assertEqual((past['model_id'], past['first_month'], past['last_month']),
                         (self.alpha.id, '2099-01', '2099-03'))
        self.assertEqual((past['months'], past['skipped_months'], past['is_current']), (2, 1, False))
        self.assertAlmostEqual(past['start_score'], 0.990)
        self.assertAlmostEqual(past['end_score'], 0.991)
        self.assertNotIn(self.hidden.id, champion_model_ids('vision'))

    def test_submitter_names(self):
        current, past = self.newest('vision', 2)
        self.assertEqual(past['submitter'], 'HofTest Ada')
        self.assertIsNone(current['submitter'])  # "Anonymous User"
        self.assertIsNone(self.newest('language', 1)[0]['submitter'])  # no display name

    def test_both_domains(self):
        self.assertEqual(self.newest('language', 1)[0]['model_id'], self.lang.id)
        self.assertIn(self.lang.id, champion_model_ids('language'))
        self.assertNotIn(self.lang.id, champion_model_ids('vision'))
        for domain in ('vision', 'language'):
            response = self.client.get(f'/{domain}/hall-of-fame/')
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, f'/model/{domain}/')
        self.assertContains(self.client.get('/vision/hall-of-fame/'), 'HofTestBeta')

    def test_page_shows_no_email_and_no_private_model(self):
        body = self.client.get('/vision/hall-of-fame/').content.decode()
        self.assertNotIn('example.invalid', body)
        self.assertNotIn('HofTestHidden', body)
        self.assertIn('present', body)

    def test_empty_table_for_domain(self):
        self.assertEqual(compute_champion_history('hof-none'), {'reigns': [], 'last_month': None})
        request = RequestFactory().get('/hof-none/hall-of-fame/')
        request.user = User()
        response = hall_of_fame.view(request, 'hof-none')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'No leader history is available', response.content)

    def test_cached_for_one_hour_with_versioned_key(self):
        with CaptureQueriesContext(connection) as cold:
            champion_history('vision')
        self.assertEqual(sum(q['sql'].startswith('SELECT') for q in cold.captured_queries), 3)
        with self.assertNumQueries(0):
            champion_history('vision')
        self.assertTrue(hall_of_fame._cache_key('vision').endswith(':v1'))
        self.assertEqual(hall_of_fame.CACHE_TIMEOUT, 3600)

    def test_cache_unavailable_falls_back_to_the_table(self):
        with patch.object(hall_of_fame.cache, 'get', side_effect=ConnectionError), \
                patch.object(hall_of_fame.cache, 'set', side_effect=ConnectionError):
            self.assertEqual(self.newest('vision', 1)[0]['model_id'], self.beta.id)

    def test_table_unavailable_gives_empty_page_and_is_not_cached(self):
        with patch.object(hall_of_fame, 'compute_champion_history', side_effect=DatabaseError):
            self.assertEqual(champion_history('vision'), [])
            response = self.client.get('/vision/hall-of-fame/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No leader history is available')
        self.assertEqual(self.newest('vision', 1)[0]['model_id'], self.beta.id)

    def test_missing_table_error_keeps_the_transaction_usable(self):
        def missing_table(_domain):
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 FROM hof_test_missing_table')
        with patch.object(hall_of_fame, '_all_months', side_effect=missing_table):
            self.assertEqual(champion_history('vision'), [])
        self.assertTrue(Model.objects.filter(id=self.alpha.id).exists())

    def test_leaderboard_links_to_the_page(self):
        response = self.client.get('/vision/leaderboard/')
        self.assertContains(response, 'href="/vision/hall-of-fame/"')
