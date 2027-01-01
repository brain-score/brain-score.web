"""Hall of Fame: reign rules (no database) and the page and helpers on a disposable PostgreSQL.

The database tests run with ``web.metadata_test_settings`` only. They write users, models and
monthly aggregates inside the test transaction. Their months are in 2099, later than any real
month, and their model names start with ``HofTest``, so the newest reigns are the test rows also
on a database that holds real rows.
"""
from datetime import datetime, timezone
from unittest import skipIf
from unittest.mock import patch

from django.conf import settings
from django.db import DatabaseError, connection
from django.test.utils import CaptureQueriesContext
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from benchmarks.models import Model, ModelMonthlyAggregate, Submission, User
from benchmarks.views import hall_of_fame
from benchmarks.views.hall_of_fame import (build_reigns, champion_history, champion_model_ids,
                                           compute_champion_history, earliest_submission, month_label)


def T(year, month):
    return datetime(year, month, 1, tzinfo=timezone.utc)


class ReignRuleTests(SimpleTestCase):
    def test_consecutive_months_merge_into_one_reign(self):
        tied = {'2020-01': {1: 0.4}, '2020-02': {1: 0.5}, '2020-03': {2: 0.6}, '2020-04': {2: 0.55}}
        reigns = build_reigns(tied)
        self.assertEqual([(r['model_id'], r['first_month'], r['last_month'], r['months']) for r in reigns],
                         [(1, '2020-01', '2020-02', 2), (2, '2020-03', '2020-04', 2)])
        self.assertEqual((reigns[0]['start_score'], reigns[0]['end_score']), (0.4, 0.5))
        self.assertEqual((reigns[1]['start_score'], reigns[1]['end_score']), (0.6, 0.55))

    def test_model_can_reign_more_than_once(self):
        tied = {'2020-01': {1: 0.4}, '2020-02': {2: 0.5}, '2020-03': {1: 0.6}}
        self.assertEqual([r['model_id'] for r in build_reigns(tied)], [1, 2, 1])

    def test_tie_previous_holder_keeps_the_spot(self):
        tied = {'2020-01': {7: 0.5}, '2020-02': {3: 0.6, 7: 0.6}}
        reigns = build_reigns(tied, {3: T(2019, 1), 7: T(2019, 6)})
        self.assertEqual([(r['model_id'], r['months']) for r in reigns], [(7, 2)])

    def test_tie_after_a_gap_the_last_month_with_a_champion_controls(self):
        tied = {'2020-01': {7: 0.5}, '2020-03': {4: 0.6, 7: 0.6}}
        reigns = build_reigns(tied, {4: T(2019, 1), 7: T(2019, 6)})
        self.assertEqual([(r['model_id'], r['months'], r['skipped_months']) for r in reigns], [(7, 2, 1)])

    def test_tie_goes_to_earliest_submission_not_lowest_id(self):
        tied = {'2020-01': {4: 0.5, 9: 0.5}}
        self.assertEqual(build_reigns(tied, {4: T(2019, 6), 9: T(2019, 1)})[0]['model_id'], 9)

    def test_tie_falls_back_to_model_id_for_missing_or_equal_time(self):
        self.assertEqual(earliest_submission({9: T(2019, 1), 4: None}), 4)
        self.assertEqual(earliest_submission({9: T(2019, 1), 4: T(2019, 1)}), 4)
        self.assertEqual(earliest_submission({9: T(2019, 1), 4: T(2019, 1), 2: T(2019, 2)}), 4)

    def test_gap_is_counted_on_the_calendar(self):
        tied = {'2020-11': {1: 0.4}, '2021-02': {1: 0.5}, '2021-03': {2: 0.6}}
        reigns = build_reigns(tied)
        self.assertEqual([(r['model_id'], r['months'], r['skipped_months']) for r in reigns],
                         [(1, 2, 2), (2, 1, 0)])
        self.assertEqual(reigns[0]['last_month'], '2021-02')

    def test_gap_before_a_new_leader_is_not_counted_in_either_reign(self):
        tied = {'2020-01': {1: 0.4}, '2020-03': {2: 0.5}}
        self.assertEqual([r['skipped_months'] for r in build_reigns(tied)], [0, 0])

    def test_no_leaders(self):
        self.assertEqual(build_reigns({}), [])
        self.assertEqual(build_reigns({'2020-01': {}}), [])

    def test_month_label(self):
        self.assertEqual(month_label('2026-03'), 'Mar 2026')
        self.assertEqual(month_label('bad'), 'bad')

    def test_display_name_hides_missing_anonymous_and_address_like(self):
        name = hall_of_fame._display_name
        self.assertIsNone(name(None))
        self.assertIsNone(name('  '))
        self.assertIsNone(name('Anonymous User'))
        self.assertIsNone(name('someone@example.invalid'))
        email = 'Hof.Person@Mail.Example.invalid'
        self.assertIsNone(name('hof.person@mail.example.invalid', email))
        self.assertIsNone(name('HOF.PERSON@', email))
        self.assertEqual(name('hof.person', email), 'hof.person')  # local part alone is shown
        self.assertIsNone(name('mail.example.invalid', email))
        self.assertEqual(name('Hof Person', email), 'Hof Person')
        self.assertEqual(name('Ada'), 'Ada')

    def test_method_text_makes_no_historical_visibility_claim(self):
        import inspect
        from django.template.loader import get_template
        page = get_template('benchmarks/hall_of_fame.html').template.source
        for text in (page, inspect.getsource(hall_of_fame)):
            self.assertNotIn('public at that time', text)
            self.assertNotIn('existed at the month end', text)
            self.assertNotIn('benchmarks that are public today', text)
        for phrase in ('stored monthly snapshots', 'up to the last day of its month',
                       'visible when the snapshot was made', 'public today are listed', 'score above 0 to lead',
                       'earliest submission (then the lower model id)', 'partial', 'reconstruction'):
            self.assertIn(phrase, ' '.join(page.split()))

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

    def test_no_cache_one_statement_on_each_call(self):
        self.assertFalse(hasattr(hall_of_fame, 'cache'))
        for _ in range(2):
            with CaptureQueriesContext(connection) as queries:
                champion_history('vision')
            self.assertEqual(sum(q['sql'].startswith('SELECT') for q in queries.captured_queries), 1)

    def test_page_view_runs_one_statement(self):
        request = RequestFactory().get('/vision/hall-of-fame/')
        request.user = User()
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(hall_of_fame.view(request, 'vision').status_code, 200)
        statements = [q['sql'] for q in queries.captured_queries if not q['sql'].startswith(('SAVEPOINT', 'RELEASE'))]
        self.assertEqual(len(statements), 1, statements)

    def test_page_view_computes_once(self):
        with patch.object(hall_of_fame, 'compute_champion_history',
                          wraps=hall_of_fame.compute_champion_history) as compute:
            self.assertEqual(self.client.get('/vision/hall-of-fame/').status_code, 200)
        self.assertEqual(compute.call_count, 1)

    def test_table_unavailable_gives_empty_page(self):
        with patch.object(hall_of_fame, 'compute_champion_history', side_effect=DatabaseError), \
                self.assertLogs('benchmarks.views.hall_of_fame', level='WARNING') as logs:
            self.assertEqual(champion_history('vision'), [])
            self.assertEqual(champion_model_ids('vision'), set())
            response = self.client.get('/vision/hall-of-fame/')
        self.assertTrue(all('aggregate table unavailable for vision' in line for line in logs.output))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No leader history is available')
        self.assertEqual(self.newest('vision', 1)[0]['model_id'], self.beta.id)

    def test_missing_table_error_keeps_the_transaction_usable(self):
        def missing_table(_domain):
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1 FROM hof_test_missing_table')
        with patch.object(hall_of_fame, '_top_rows', side_effect=missing_table), \
                self.assertLogs('benchmarks.views.hall_of_fame', level='WARNING') as logs:
            self.assertEqual(champion_history('vision'), [])
        self.assertIn('aggregate table unavailable for vision', logs.output[0])
        self.assertTrue(Model.objects.filter(id=self.alpha.id).exists())

    def test_model_made_private_after_a_read_leaves_at_once(self):
        self.assertEqual(self.newest('vision', 1)[0]['model_id'], self.beta.id)
        self.assertIn(self.beta.id, champion_model_ids('vision'))
        self.assertContains(self.client.get('/vision/hall-of-fame/'), 'HofTestBeta')
        Model.objects.filter(id=self.beta.id).update(public=False)
        self.assertNotContains(self.client.get('/vision/hall-of-fame/'), 'HofTestBeta')
        self.assertNotIn(self.beta.id, champion_model_ids('vision'))
        current = self.newest('vision', 1)[0]  # the public runner-up of 2099-04 wins
        self.assertEqual((current['model_id'], current['first_month'], current['last_month'], current['months']),
                         (self.alpha.id, '2099-01', '2099-04', 3))
        self.assertAlmostEqual(current['end_score'], 0.993)

    def test_private_only_domain_shows_plain_empty_state(self):
        model = self.model('HofTestPrivateOnly', self.ada, public=False, domain='hof-private')
        ModelMonthlyAggregate.objects.create(model=model, domain='hof-private', month='2099-05', score=0.9)
        self.assertEqual(compute_champion_history('hof-private'), {'reigns': [], 'last_month': None})
        request = RequestFactory().get('/hof-private/hall-of-fame/')
        request.user = User()
        body = hall_of_fame.view(request, 'hof-private').content.decode()
        self.assertIn('No leader history is available', body)
        self.assertNotIn('Leaders through', body)
        self.assertNotIn('HofTestPrivateOnly', body)

    def page(self, domain):
        request = RequestFactory().get(f'/{domain}/hall-of-fame/')
        request.user = User()
        return ' '.join(hall_of_fame.view(request, domain).content.decode().split())

    def test_visibility_change_between_requests_keeps_label_and_leaders_consistent(self):
        june = self.model('HofTestJune', self.ada, domain='hof-date')
        september = self.model('HofTestSeptember', self.ada, domain='hof-date')
        ModelMonthlyAggregate.objects.create(model=june, domain='hof-date', month='2099-06', score=0.5)
        ModelMonthlyAggregate.objects.create(model=september, domain='hof-date', month='2099-09', score=0.6)
        both = self.page('hof-date')
        self.assertIn('HofTestSeptember', both)
        self.assertIn('Leaders through Sep 2099', both)
        Model.objects.filter(id=september.id).update(public=False)  # public to private
        june_only = self.page('hof-date')
        self.assertNotIn('HofTestSeptember', june_only)
        self.assertIn('Leaders through Jun 2099', june_only)
        Model.objects.filter(id=september.id).update(public=True)  # private to public
        self.assertEqual(self.page('hof-date'), both)
        Model.objects.filter(id__in=[june.id, september.id]).update(public=False)
        self.assertEqual(hall_of_fame.history('hof-date'), {'reigns': [], 'last_month': None})
        self.assertNotIn('Leaders through', self.page('hof-date'))

    def test_public_rows_with_only_zero_or_null_scores_show_no_date(self):
        model = self.model('HofTestOnlyZero', self.ada, domain='hof-zero-only')
        ModelMonthlyAggregate.objects.create(model=model, domain='hof-zero-only', month='2099-09', score=0.0)
        ModelMonthlyAggregate.objects.create(model=model, domain='hof-zero-only', month='2099-10', score=None)
        self.assertEqual(hall_of_fame.history('hof-zero-only'), {'reigns': [], 'last_month': None})
        body = self.page('hof-zero-only')
        self.assertIn('No leader history is available', body)
        self.assertNotIn('Leaders through', body)

    def test_deleted_champion_leaves_both_helpers(self):
        self.assertIn(self.beta.id, champion_model_ids('vision'))
        beta_id = self.beta.id
        ModelMonthlyAggregate.objects.filter(model_id=beta_id).delete()
        Model.objects.filter(id=beta_id).delete()
        self.assertNotIn(beta_id, champion_model_ids('vision'))
        self.assertNotIn(beta_id, [r['model_id'] for r in champion_history('vision')])
        self.assertNotContains(self.client.get('/vision/hall-of-fame/'), 'HofTestBeta')

    def test_private_only_months_do_not_change_extent_or_gaps(self):
        public = self.model('HofTestGapPublic', self.ada, domain='hof-gap')
        private = self.model('HofTestGapPrivate', self.ada, public=False, domain='hof-gap')
        for model, month, score in [(public, '2099-01', 0.5), (private, '2099-02', 0.9), (public, '2099-03', 0.6),
                                    (private, '2099-05', 0.9)]:
            ModelMonthlyAggregate.objects.create(model=model, domain='hof-gap', month=month, score=score)
        data = compute_champion_history('hof-gap')
        self.assertEqual(data['last_month'], '2099-03')
        self.assertEqual([(r['model_id'], r['months'], r['skipped_months']) for r in data['reigns']],
                         [(public.id, 2, 1)])

    def test_tie_goes_to_earliest_submission_time(self):
        early = Submission.objects.create(submitter=self.ada, jenkins_id=990001)
        late = Submission.objects.create(submitter=self.ada, jenkins_id=990002)
        Submission.objects.filter(id=early.id).update(timestamp=T(2019, 1))
        Submission.objects.filter(id=late.id).update(timestamp=T(2019, 6))
        first = Model.objects.create(name='HofTestTieLate', owner=self.ada, public=True, domain='hof-tie',
                                     submission=late)
        second = Model.objects.create(name='HofTestTieEarly', owner=self.ada, public=True, domain='hof-tie',
                                      submission=early)
        self.assertLess(first.id, second.id)
        for model in (first, second):
            ModelMonthlyAggregate.objects.create(model=model, domain='hof-tie', month='2099-01', score=0.7)
        self.assertEqual(compute_champion_history('hof-tie')['reigns'][0]['model_id'], second.id)

    def test_address_like_display_names_are_hidden_and_email_never_returned(self):
        cases = ['hof-mail0@mail.example.invalid', 'HOF-MAIL1@', 'Mail.Example.Invalid']
        for number, shown in enumerate(cases):
            domain = f'hof-name{number}'
            owner = User.objects.create(email=f'hof-mail{number}@mail.example.invalid', display_name=shown)
            model = self.model(f'HofTestName{number}', owner, domain=domain)
            ModelMonthlyAggregate.objects.create(model=model, domain=domain, month='2099-01', score=0.5)
            self.assertIsNone(champion_history(domain)[0]['submitter'], shown)
            self.assertNotIn('example.invalid', repr(hall_of_fame.history(domain)).lower())

    def test_display_name_equal_to_the_email_local_part_is_shown(self):
        owner = User.objects.create(email='hof-local@mail.example.invalid', display_name='hof-local')
        model = self.model('HofTestLocal', owner, domain='hof-local')
        ModelMonthlyAggregate.objects.create(model=model, domain='hof-local', month='2099-01', score=0.5)
        self.assertEqual(champion_history('hof-local')[0]['submitter'], 'hof-local')
        self.assertNotIn('example.invalid', repr(hall_of_fame.history('hof-local')).lower())

    def test_a_model_needs_a_score_above_zero_to_lead(self):
        model = self.model('HofTestZero', self.ada, domain='hof-zero')
        for month, score in [('2099-01', 0.0), ('2099-02', -0.1)]:
            ModelMonthlyAggregate.objects.create(model=model, domain='hof-zero', month=month, score=score)
        self.assertEqual(compute_champion_history('hof-zero'), {'reigns': [], 'last_month': None})

    def test_leaderboard_links_to_the_page(self):
        response = self.client.get('/vision/leaderboard/')
        self.assertContains(response, 'href="/vision/hall-of-fame/"')
