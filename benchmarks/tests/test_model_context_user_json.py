"""The account columns of ``mv_final_model_context`` hold only the allowed keys (migration 0037).

Names start with ``zzuserjson`` so that the rows do not collide with real ones.
"""
from unittest import skipIf

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from benchmarks.models import (BenchmarkInstance, BenchmarkType, FinalModelContext, Model, Score,
                               Submission, User)

ALLOWED_KEYS = {'id', 'display_name', 'email'}


@skipIf(settings.TEST_RUNNER.endswith('ExistingDatabaseTestRunner'),
        'Refreshes the materialized views: run with web.metadata_test_settings on a disposable PostgreSQL')
class ModelContextUserJsonTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.owner = account('zzuserjson-owner@example.invalid', 'UserJson Owner')
        cls.owner.last_login = timezone.now()
        cls.owner.save(update_fields=['last_login'])
        cls.submitter = account('zzuserjson-submitter@example.invalid', 'UserJson Submitter')
        cls.hashes = [cls.owner.password, cls.submitter.password]
        kind, _ = BenchmarkType.objects.get_or_create(
            identifier='average_vision', defaults=dict(owner=cls.owner, visible=True))
        leaf = BenchmarkType.objects.create(identifier='zzuserjson-leaf', owner=cls.owner,
                                            visible=True, parent=kind)
        benchmark = BenchmarkInstance.objects.create(benchmark_type=leaf, version=0)
        submission = Submission.objects.create(submitter=cls.submitter, status='successful',
                                               jenkins_id=990001)
        cls.model = Model.objects.create(name='zzuserjson_model', owner=cls.owner, public=True,
                                         submission=submission)
        Score.objects.create(model=cls.model, benchmark=benchmark, score_ceiled=0.5,
                             start_timestamp=timezone.now())
        cls.self_run = Model.objects.create(name='zzuserjson_self_run', owner=cls.owner, public=True)
        Score.objects.create(model=cls.self_run, benchmark=benchmark, score_ceiled=0.4,
                             start_timestamp=timezone.now())
        with connection.cursor() as cursor:
            cursor.execute('SELECT refresh_all_materialized_views()')

    def test_account_columns_have_only_the_allowed_keys(self):
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT DISTINCT k FROM mv_final_model_context,
                     LATERAL (SELECT jsonb_object_keys("user") UNION SELECT jsonb_object_keys(owner)
                              UNION SELECT jsonb_object_keys(submitter)) AS keys(k)
            """)
            keys = {key for (key,) in cursor.fetchall()}
        self.assertTrue(keys)
        self.assertLessEqual(keys, ALLOWED_KEYS)

    def test_no_value_holds_a_password_hash(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM mv_final_model_context v '
                           'WHERE position(%s IN v::text) > 0 OR position(%s IN v::text) > 0',
                           self.hashes)
            self.assertEqual(cursor.fetchone(), (0,))

    def test_values_of_the_test_model(self):
        row = FinalModelContext.objects.get(model_id=self.model.id)
        owner = {'id': self.owner.id, 'display_name': 'UserJson Owner',
                 'email': 'zzuserjson-owner@example.invalid'}
        self.assertEqual(row.user, owner)
        self.assertEqual(row.owner, owner)
        self.assertEqual(row.submitter, {
            'id': self.submitter.id, 'display_name': 'UserJson Submitter',
            'email': 'zzuserjson-submitter@example.invalid'})
        self.assertEqual(row.user_id, self.submitter.id)

    def test_model_without_submission_has_no_submitter_object(self):
        # NULL as with to_jsonb of the unmatched row, not an object of NULL values
        row = FinalModelContext.objects.get(model_id=self.self_run.id)
        self.assertIsNone(row.submitter)
        self.assertEqual(row.owner['id'], self.owner.id)


def account(email, display_name):
    """An active user with a real password hash."""
    user = User(email=email, display_name=display_name, is_active=True)
    user.set_password(email + '-secret')
    user.save()
    return user
