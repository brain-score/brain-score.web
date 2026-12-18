"""Contributor badges (benchmarks/badges.py): rules, levels, privacy, freshness and query counts.

The database tests write users, models and monthly aggregates inside the test transaction. Their
months are in 2099, later than any real month, their model names start with ``BadgeTest`` or
``zzbadge`` and their emails end in ``.invalid``, so they also pass on a database that holds real
rows and do not collide with them. Only ``BadgeModelPageTests`` refreshes the materialized views;
it is skipped on the shared Jenkins database.
"""
import inspect
import json
from types import SimpleNamespace
from unittest import skipIf

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import connection
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from benchmarks import badges
from benchmarks.badges import (badges_for_model_page, badges_for_user, badges_from_facts, facts_for_user,
                               model_level, model_progress, next_model_level)
from benchmarks.models import Model, ModelMonthlyAggregate, User
from benchmarks.views import hall_of_fame
from benchmarks.views.model import submitter_badges, submitter_label
from benchmarks.views.user import PublicAjax, profile_badge_context


def _facts(public_models=0, champion_domains=()):
    return {'public_models': public_models, 'champion_domains': list(champion_domains)}


def _queries(captured):
    """Statements without the savepoint bookkeeping of a surrounding transaction."""
    return [q for q in captured.captured_queries if 'SAVEPOINT' not in q['sql'].upper()]


class BadgeRuleTests(SimpleTestCase):
    def test_model_levels(self):
        self.assertEqual([model_level(n) for n in (0, 4, 5, 9, 10, 24, 25, 300)],
                         [None, None, 5, 5, 10, 10, 25, 25])
        self.assertEqual([next_model_level(n) for n in (0, 4, 5, 10, 24, 25)], [5, 5, 10, 25, 25, None])

    def test_no_badge_below_five_models(self):
        self.assertEqual(badges_from_facts(_facts(4)), [])

    def test_models_badge_is_one_badge_with_a_level(self):
        for count, level in ((5, 5), (12, 10), (40, 25)):
            found = badges_from_facts(_facts(count))
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]['key'], 'models')
            self.assertEqual(found[0]['level'], level)
            self.assertEqual(found[0]['label'], f'{level}+ models')
            self.assertEqual(found[0]['tone'], 'model')
            self.assertIn(f'{count} public models', found[0]['description'])

    def test_reached_1_is_gold_and_names_the_domains(self):
        found = badges_from_facts(_facts(1, ['vision', 'language']))
        self.assertEqual([(b['key'], b['label'], b['tone'], b['level']) for b in found],
                         [('reached_1', 'Reached #1', 'gold', None)])
        self.assertIn('Vision and Language', found[0]['description'])

    def test_only_the_two_badges_of_this_job_exist(self):
        self.assertEqual(set(badges.BADGES), {'reached_1', 'models'})

    def test_progress_to_the_next_level(self):
        self.assertEqual(model_progress(_facts(3)), {'count': 3, 'next': 5, 'remaining': 2})
        self.assertEqual(model_progress(_facts(12)), {'count': 12, 'next': 25, 'remaining': 13})
        self.assertIsNone(model_progress(_facts(25)))

    def test_no_user_no_badge_and_no_query(self):
        self.assertEqual(badges_for_user(None), [])

    def test_component_marks_have_text_title_and_no_outside_image(self):
        html = render_to_string('benchmarks/components/contributor-badges.html',
                                {'badges': badges_from_facts(_facts(10, ['vision']))})
        self.assertIn('Reached #1', html)
        self.assertIn('10+ models', html)
        self.assertIn('is-gold', html)
        self.assertIn('is-model', html)
        self.assertIn('title="Submitted 10 public models"', html)
        self.assertIn('contributor-badge-sr', html)  # description for screen readers
        self.assertIn('<svg', html)
        self.assertNotIn('<img', html)
        self.assertNotIn('http', html.replace('http://www.w3.org', ''))
        self.assertEqual(render_to_string('benchmarks/components/contributor-badges.html',
                                          {'badges': []}).strip(), '')

    def test_no_core_import(self):
        self.assertNotIn('brainscore_core', inspect.getsource(badges))


class SubmitterNameAndBadgeTests(SimpleTestCase):
    """The model page uses one name under the name rule, with the account email, for the
    "Contributed by" label and for the badge decision."""
    EMAIL = 'Ada.Person@Mail.Example.invalid'

    def setUp(self):
        self.calls = []

    def _model(self, name, public=True, competition=None, email=EMAIL):
        return SimpleNamespace(model_id=11, public=public, competition=competition,
                               user={'id': 7, 'display_name': name, 'email': email})

    def _shown(self, model, user=None):
        """``(label, badges)`` as the view computes them."""
        from benchmarks.views import model as model_view
        original = model_view.badges_for_model_page
        model_view.badges_for_model_page = (
            lambda user_id, model_id: self.calls.append((user_id, model_id)) or [{'key': 'models'}])
        try:
            label = submitter_label(model, user)
            return label, submitter_badges(model, user, label)
        finally:
            model_view.badges_for_model_page = original

    def test_normal_name_is_shown_with_badges(self):
        self.assertEqual(self._shown(self._model('Ada Lovelace')), ('Ada Lovelace', [{'key': 'models'}]))
        self.assertEqual(self.calls, [(7, 11)])

    def test_email_local_part_is_shown(self):  # as on the Hall of Fame
        self.assertEqual(self._shown(self._model('ada.person')), ('ada.person', [{'key': 'models'}]))

    def test_hidden_names_show_no_label_and_no_badge(self):
        for name in ('mail.example.invalid', 'MAIL.EXAMPLE.INVALID', 'ada.person@mail.example.invalid',
                     'Ada.Person@Mail.Example.invalid', 'someone@else.invalid', 'ada\uff20example.invalid',
                     'Anonymous User', 'anonymous_user', None, '', '  ', '\u200b'):
            with self.subTest(name=name):
                self.assertEqual(self._shown(self._model(name)), (None, []))
        self.assertEqual(self.calls, [])

    def test_domain_name_is_shown_without_an_account_email(self):
        self.assertEqual(self._shown(self._model('mail.example.invalid', email=None))[0], 'mail.example.invalid')

    def test_stale_view_flag_does_not_decide(self):
        # the public flag of the materialized view can be old: the live lookup decides
        self.assertEqual(self._shown(self._model('Ada', public=False))[1], [{'key': 'models'}])
        self.assertEqual(self.calls, [(7, 11)])

    def test_template_prints_only_the_checked_name(self):
        from pathlib import Path
        source = (Path(settings.BASE_DIR) / 'benchmarks/templates/benchmarks/model.html').read_text()
        self.assertNotIn('display_submitter', source)
        self.assertIn('Contributed by <strong>{{ submitter_name }}</strong>', source)


@override_settings(ROOT_URLCONF='benchmarks.urls')
class BadgeDatabaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ada = cls.user('ada', 'BadgeTest Ada')
        cls.bob = cls.user('bob', 'BadgeTest Bob')
        cls.cy = cls.user('cy', 'BadgeTest Cy')
        cls.dee = cls.user('dee', 'BadgeTest Dee')
        cls.ada_models = [cls.model(f'BadgeTestAda{i}', cls.ada) for i in range(5)]
        for i in range(3):
            cls.model(f'BadgeTestAdaPrivate{i}', cls.ada, public=False)
        cls.bob_models = [cls.model(f'BadgeTestBob{i}', cls.bob) for i in range(4)]
        for i in range(3):
            cls.model(f'BadgeTestBobPrivate{i}', cls.bob, public=False)
        cls.cy_hidden = cls.model('BadgeTestCyHidden', cls.cy, public=False)
        cls.dee_lang = cls.model('BadgeTestDeeLang', cls.dee, domain='language')
        rows = [
            # 2099-01: Cy's private model is highest; Ada's public model leads
            (cls.cy_hidden, '2099-01', 0.999), (cls.ada_models[0], '2099-01', 0.99),
            (cls.bob_models[0], '2099-01', 0.5),
            (cls.dee_lang, '2099-01', 0.9),
        ]
        for model, month, score in rows:
            ModelMonthlyAggregate.objects.create(model=model, domain=model.domain, month=month, score=score)

    @classmethod
    def user(cls, key, name):
        return User.objects.create(email=f'badge-test-{key}@example.invalid', display_name=name)

    @staticmethod
    def model(name, owner, public=True, domain='vision'):
        return Model.objects.create(name=name, owner=owner, public=public, domain=domain)

    def setUp(self):
        cache.clear()

    def keys(self, user):
        return {(b['key'], b['level']) for b in badges_for_user(user.id)}

    def test_reached_1_and_five_models(self):
        self.assertEqual(self.keys(self.ada), {('reached_1', None), ('models', 5)})

    def test_private_models_do_not_count(self):
        # Bob has 4 public and 3 private models: no models badge, progress 4 of 5
        self.assertEqual(self.keys(self.bob), set())
        facts = facts_for_user(self.bob.id)
        self.assertEqual((facts['public_models'], facts['champion_domains']), (4, []))
        self.assertEqual(sorted(facts['public_model_ids']), sorted(m.id for m in self.bob_models))
        self.assertEqual(profile_badge_context(self.bob.id)['badge_progress'],
                         {'count': 4, 'next': 5, 'remaining': 1})

    def test_private_champion_gives_no_badge(self):
        self.assertEqual(self.keys(self.cy), set())
        self.assertEqual(facts_for_user(self.cy.id),
                         {'public_models': 0, 'champion_domains': [], 'public_model_ids': []})

    def test_model_page_badges_only_for_a_model_that_is_public_now(self):
        private = Model.objects.get(name='BadgeTestAdaPrivate0')
        self.assertEqual(badges_for_model_page(self.ada.id, private.id), [])
        self.assertEqual({b['key'] for b in badges_for_model_page(self.ada.id, self.ada_models[2].id)},
                         {'reached_1', 'models'})
        self.assertEqual(badges_for_model_page(self.ada.id, self.bob_models[0].id), [])  # not this owner's
        with CaptureQueriesContext(connection) as captured:
            badges_for_model_page(self.ada.id, self.ada_models[2].id)
        self.assertEqual(len(_queries(captured)), 2)

    def test_language_champion(self):
        found = badges_for_user(self.dee.id)
        self.assertEqual([b['key'] for b in found], ['reached_1'])
        self.assertIn('Language', found[0]['description'])
        self.assertNotIn('Vision', found[0]['description'])

    def test_champion_that_becomes_private_loses_the_badge(self):
        self.assertIn(('reached_1', None), self.keys(self.ada))
        Model.objects.filter(id=self.ada_models[0].id).update(public=False)
        self.assertEqual(self.keys(self.ada), set())  # 4 public models and no public champion

    def test_levels_ten_and_twenty_five(self):
        for i in range(5, 10):
            self.model(f'BadgeTestAda{i}', self.ada)
        self.assertIn(('models', 10), self.keys(self.ada))
        for i in range(10, 25):
            self.model(f'BadgeTestAda{i}', self.ada)
        self.assertIn(('models', 25), self.keys(self.ada))
        self.assertIsNone(profile_badge_context(self.ada.id)['badge_progress'])

    def test_one_query_for_both_domains_matches_each_domain(self):
        both = hall_of_fame.champion_model_ids_by_domain(('vision', 'language'))
        self.assertEqual(both['vision'], hall_of_fame.champion_model_ids('vision'))
        self.assertEqual(both['language'], hall_of_fame.champion_model_ids('language'))
        self.assertIn(self.ada_models[0].id, both['vision'])
        self.assertNotIn(self.cy_hidden.id, both['vision'])
        self.assertIn(self.dee_lang.id, both['language'])
        self.assertNotIn(self.dee_lang.id, both['vision'])

    def test_query_counts_and_no_cache(self):
        for _ in range(2):  # no cache: each lookup reads the current state
            with CaptureQueriesContext(connection) as captured:
                badges_for_user(self.ada.id)
            self.assertEqual(len(_queries(captured)), 2)
        with CaptureQueriesContext(connection) as none_public:
            badges_for_user(self.cy.id)
        self.assertEqual(len(_queries(none_public)), 1)  # no champion query without a public model
        self.assertNotIn('django.core.cache', inspect.getsource(badges))

    def test_profile_reads_the_facts_once(self):
        with CaptureQueriesContext(connection) as captured:
            context = profile_badge_context(self.ada.id)
        self.assertEqual(len(_queries(captured)), 2)
        self.assertEqual([b['key'] for b in context['badges']], ['reached_1', 'models'])

    def test_visibility_change_shows_at_once(self):
        self.assertEqual(self.keys(self.ada), {('reached_1', None), ('models', 5)})
        request = RequestFactory().post('/profile/public-ajax/', data=json.dumps(
            {'id': self.ada_models[0].id, 'public': False}), content_type='application/json')
        request.user = self.ada
        PublicAjax.as_view()(request)
        self.assertEqual(self.keys(self.ada), set())  # the #1 model is private; 4 public models
        request = RequestFactory().post('/profile/public-ajax/', data=json.dumps(
            {'id': self.ada_models[0].id, 'public': True}), content_type='application/json')
        request.user = self.ada
        PublicAjax.as_view()(request)
        self.assertEqual(self.keys(self.ada), {('reached_1', None), ('models', 5)})

    def test_profile_page_shows_badges_and_progress(self):
        from benchmarks.views.user import ProfileAccount
        request = RequestFactory().get('/profile/')
        request.user = self.bob
        html = ProfileAccount.as_view()(request).content.decode()
        self.assertIn('Your badges', html)
        self.assertIn('No badges yet', html)
        self.assertIn('4 of 5 public models', html)
        request.user = self.ada
        html = ProfileAccount.as_view()(request).content.decode()
        self.assertIn('Reached #1', html)
        self.assertIn('5+ models', html)
        self.assertIn('5 of 10 public models', html)

    def test_anonymous_profile_has_no_badges(self):
        from benchmarks.views.user import ProfileAccount
        request = RequestFactory().get('/profile/')
        request.user = AnonymousUser()
        self.assertNotIn('Your badges', ProfileAccount.as_view()(request).content.decode())


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Refreshes the materialized views: run with web.metadata_test_settings on a disposable PostgreSQL')
@override_settings(ROOT_URLCONF='benchmarks.urls')
class BadgeModelPageTests(TestCase):
    """The rendered model page. Names start with ``zzbadge`` so that real rows do not collide."""

    @classmethod
    def setUpTestData(cls):
        from django.utils import timezone
        from benchmarks.models import BenchmarkInstance, BenchmarkType, Score
        cls.owner = User.objects.create(email='badge-page-owner@example.invalid', display_name='BadgePage Owner',
                                        is_active=True)
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier='average_vision', defaults=dict(owner=cls.owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier='zzbadge-leaf', owner=cls.owner, visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        cls.models = []
        for i in range(5):
            model = Model.objects.create(name=f'zzbadge_model_{i}', owner=cls.owner, public=True)
            Score.objects.create(model=model, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
            cls.models.append(model)
        ModelMonthlyAggregate.objects.create(model=cls.models[0], domain='vision', month='2099-01', score=0.99)
        # display name equal to the domain of the account email: the name rule hides it
        cls.domain_owner = User.objects.create(email='badge-page-domain@hidden-domain.invalid',
                                               display_name='hidden-domain.invalid', is_active=True)
        cls.domain_models = []
        for i in range(5):
            model = Model.objects.create(name=f'zzbadge_domain_{i}', owner=cls.domain_owner, public=True)
            Score.objects.create(model=model, benchmark=benchmark, score_ceiled=0.5,
                                 start_timestamp=timezone.now())
            cls.domain_models.append(model)
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')

    def setUp(self):
        cache.clear()

    def page(self, model):
        response = self.client.get(f'/model/vision/{model.pk}')
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def toggle(self, model, public):
        response = self.client.post('/profile/public-ajax/', data=json.dumps({'id': model.pk, 'public': public}),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200)

    def test_signed_in_page_shows_a_visibility_change_at_once(self):
        self.client.force_login(self.owner)
        html = self.page(self.models[1])
        self.assertIn('data-badge="reached_1"', html)
        self.assertIn('data-badge="models"', html)
        self.toggle(self.models[0], False)  # the #1 model; 4 public models are left
        html = self.page(self.models[1])  # no cache clear
        self.assertNotIn('data-badge="reached_1"', html)
        self.assertNotIn('data-badge="models"', html)
        self.toggle(self.models[0], True)
        html = self.page(self.models[1])
        self.assertIn('data-badge="reached_1"', html)
        self.assertIn('data-badge="models"', html)

    def test_anonymous_page_shows_badges(self):
        html = self.page(self.models[2])
        self.assertIn('data-badge="reached_1"', html)
        self.assertIn('5+ models', html)

    def test_name_equal_to_the_email_domain_shows_no_label_and_no_badge(self):
        html = self.page(self.domain_models[0])  # 5 public models, so the name alone hides the badge
        self.assertNotIn('Contributed by', html)
        self.assertNotIn('data-badge=', html)
        self.assertNotIn('hidden-domain', html)
        self.assertIn('Contributed by <strong>BadgePage Owner</strong>', ' '.join(self.page(self.models[3]).split()))

    def test_same_page_public_to_private_shows_no_badge(self):
        self.client.force_login(self.owner)
        self.assertIn('data-badge="reached_1"', self.page(self.models[1]))
        self.toggle(self.models[1], False)  # the view still says public; no cache clear
        html = self.page(self.models[1])
        self.assertNotIn('data-badge=', html)

    def test_same_page_private_to_public_gives_the_badges(self):
        self.client.force_login(self.owner)
        self.toggle(self.models[1], False)
        with connection.cursor() as cursor:  # the view now says private
            cursor.execute('SELECT refresh_all_materialized_views()')
        self.toggle(self.models[1], True)  # the view still says private; no cache clear
        response = self.client.get(f'/model/vision/{self.models[1].pk}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual({b['key'] for b in response.context['submitter_badges']}, {'reached_1', 'models'})
