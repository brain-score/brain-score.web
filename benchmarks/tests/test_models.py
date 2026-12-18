from django.test import TestCase

from benchmarks.models import User


class UserTest(TestCase):
    def test_created_inactive(self):
        user = User.objects.create(email='test@test.com')
        self.assertFalse(user.is_active)


class AccountActivationTokenTest(TestCase):
    def test_hash_value_unchanged_and_token_checks(self):
        from benchmarks.tokens import account_activation_token
        user = User.objects.create(email='six-import-token@tokens.invalid', is_active=True)
        # The value that six.text_type(...) gave on Python 3, written by hand.
        expected = f'{user.pk}1234567True'
        self.assertEqual(account_activation_token._make_hash_value(user, 1234567), expected)
        token = account_activation_token.make_token(user)
        self.assertTrue(account_activation_token.check_token(user, token))
