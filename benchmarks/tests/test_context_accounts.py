"""A cached context holds only the allowed account keys, with the view of 0036 and of 0037."""
import hashlib

from django.core.cache import caches
from django.test import SimpleTestCase, override_settings

from benchmarks.context_accounts import ACCOUNT_KEYS, reduce_account, reduce_context_accounts
from benchmarks.models import FinalModelContext
from benchmarks.utils import CONTEXT_KEY_VERSION, cache_get_context, compress_data, decompress_data

HASH = 'pbkdf2_sha256$600000$zzcontextsalt$zzcontexthash='
# The account JSON of the view before 0037: every column of brainscore_user.
OLD_ACCOUNT = {'id': 7, 'email': 'zzcontext@example.invalid', 'password': HASH,
               'last_login': '2026-12-19T00:00:00+00:00', 'is_superuser': False,
               'is_staff': False, 'is_active': True, 'display_name': 'ZZ Context',
               'is_quota_exempt': False}
NEW_ACCOUNT = {'id': 7, 'display_name': 'ZZ Context', 'email': 'zzcontext@example.invalid'}
CACHES_SETTING = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                'LOCATION': 'zz-context-accounts-default'},
    'redis': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
              'LOCATION': 'zz-context-accounts-redis'},
}


def row(account, model_id=1):
    return FinalModelContext(model_id=model_id, name=f'zzcontext_{model_id}', public=True,
                             domain='vision', rank=1, build_status='successful',
                             user=dict(account) if account else account,
                             owner=dict(account) if account else account,
                             submitter=dict(account) if account else account)


def accounts(model):
    return [model.user, model.owner, model.submitter]


class ReduceAccountTests(SimpleTestCase):
    def test_old_view_shape_is_reduced_to_the_allowed_keys(self):
        self.assertEqual(reduce_account(OLD_ACCOUNT), NEW_ACCOUNT)

    def test_new_view_shape_is_unchanged(self):
        self.assertEqual(reduce_account(NEW_ACCOUNT), NEW_ACCOUNT)

    def test_no_account_and_non_objects_give_none(self):
        self.assertIsNone(reduce_account(None))
        self.assertIsNone(reduce_account(HASH))
        self.assertIsNone(reduce_account([OLD_ACCOUNT]))

    def test_rows_at_any_depth_of_a_context_are_reduced(self):
        rows = [row(OLD_ACCOUNT, i) for i in range(4)]
        context = {'models': [rows[0]], 'public_models': (rows[1],),
                   'nested': {'deeper': [{rows[2]}]}, 'same': [rows[0], rows[0]],
                   'other': 'text', 'number': 3}
        context['self'] = context
        self.assertIs(reduce_context_accounts(context), context)
        for model in rows[:3]:
            self.assertEqual(accounts(model), [NEW_ACCOUNT] * 3)
        self.assertEqual(accounts(rows[3]), [OLD_ACCOUNT] * 3)  # not in the context

    def test_new_view_rows_and_rows_without_account_are_unchanged(self):
        new, empty = row(NEW_ACCOUNT, 1), row(None, 2)
        reduce_context_accounts({'models': [new, empty]})
        self.assertEqual(accounts(new), [NEW_ACCOUNT] * 3)
        self.assertEqual(accounts(empty), [None] * 3)


@override_settings(CACHES=CACHES_SETTING)
class CachedContextTests(SimpleTestCase):
    def setUp(self):
        caches['redis'].clear()
        self.calls = 0

        @cache_get_context(timeout=60, key_prefix='zzcontext', use_compression=True)
        def context(user=None, domain='vision', benchmark_filter=None, model_filter=None,
                    show_public=False, force_user_cache=False):
            self.calls += 1
            return {'models': [row(OLD_ACCOUNT)]}

        self.context = context

    def stored_values(self):
        store = caches['redis']._cache
        return {key: decompress_data(caches['redis'].get(key.split(':', 2)[2])) for key in store}

    def test_old_view_rows_are_reduced_before_the_write(self):
        first = self.context(show_public=True)
        self.assertEqual(accounts(first['models'][0]), [NEW_ACCOUNT] * 3)
        stored = self.stored_values()
        self.assertEqual(len(stored), 1)
        (key, value), = stored.items()
        self.assertIn(f':zzcontext:{CONTEXT_KEY_VERSION}:v1:', key)
        self.assertEqual(accounts(value['models'][0]), [NEW_ACCOUNT] * 3)
        self.assertNotIn(HASH.encode(), compress_data(value))
        second = self.context(show_public=True)
        self.assertEqual(self.calls, 1)
        self.assertEqual(accounts(second['models'][0]), [NEW_ACCOUNT] * 3)

    def test_an_entry_under_the_former_key_name_is_not_read(self):
        fingerprint = hashlib.sha256('zzcontext_global_vision_public_v1'.encode()).hexdigest()
        former = {'models': [row(OLD_ACCOUNT)]}
        caches['redis'].set(f'vision:zzcontext:v1:{fingerprint}:gzip', compress_data(former), 60)
        result = self.context(show_public=True)
        self.assertEqual(self.calls, 1)
        self.assertEqual(accounts(result['models'][0]), [NEW_ACCOUNT] * 3)

    def test_allowed_keys_are_those_of_migration_0037(self):
        self.assertEqual(ACCOUNT_KEYS, ('id', 'display_name', 'email'))
