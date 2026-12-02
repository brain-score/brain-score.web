from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.http import HttpResponse
from django.test import RequestFactory
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from benchmarks.github import GitHubAPIError, GitHubUser, exchange_code, fetch_user
from benchmarks.models import GitHubIdentity, User
from benchmarks.views.user import ProfileAccount, get_github_submission_attribution


@override_settings(
    GITHUB_APP_CLIENT_ID='github-client-id',
    GITHUB_APP_CLIENT_SECRET='github-client-secret',
    GITHUB_APP_CALLBACK_URL='',
    COMPRESS_ENABLED=False,
    COMPRESS_OFFLINE=False,
)
class GitHubAccountLinkingTest(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            email='user@example.com',
            is_active=True,
        )
        self.user.set_password('password')
        self.user.save()
        self.client.force_login(self.user)

    def _start_connection(self):
        response = self.client.get(reverse('github-connect'))
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlparse(response.url).query)
        return response.url, query['state'][0], query

    def test_connect_redirects_to_github_with_state_and_pkce(self):
        authorization_url, state, query = self._start_connection()

        self.assertTrue(authorization_url.startswith('https://github.com/login/oauth/authorize?'))
        self.assertEqual(query['client_id'], ['github-client-id'])
        self.assertEqual(query['state'], [state])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertTrue(query['code_challenge'][0])
        self.assertEqual(self.client.session['github_oauth_state'], state)
        self.assertTrue(self.client.session['github_oauth_code_verifier'])

    @patch('benchmarks.views.github.fetch_user')
    @patch('benchmarks.views.github.exchange_code', return_value='temporary-token')
    def test_callback_links_github_identity(self, exchange_code_mock, fetch_user_mock):
        fetch_user_mock.return_value = GitHubUser(
            user_id=12345,
            login='octocat',
            avatar_url='https://avatars.githubusercontent.com/u/12345',
        )
        _, state, _ = self._start_connection()

        response = self.client.get(reverse('github-callback'), {
            'code': 'authorization-code',
            'state': state,
        })

        self.assertRedirects(response, reverse('default-profile'), fetch_redirect_response=False)
        identity = GitHubIdentity.objects.get(user=self.user)
        self.assertEqual(identity.github_user_id, 12345)
        self.assertEqual(identity.login, 'octocat')
        exchange_code_mock.assert_called_once()
        fetch_user_mock.assert_called_once_with('temporary-token')

    def test_callback_rejects_invalid_state(self):
        self._start_connection()

        response = self.client.get(reverse('github-callback'), {
            'code': 'authorization-code',
            'state': 'different-state',
        })

        self.assertEqual(response.status_code, 400)
        self.assertFalse(GitHubIdentity.objects.filter(user=self.user).exists())

    @patch('benchmarks.views.github.exchange_code', side_effect=GitHubAPIError())
    def test_callback_handles_github_failure(self, exchange_code_mock):
        _, state, _ = self._start_connection()

        response = self.client.get(reverse('github-callback'), {
            'code': 'authorization-code',
            'state': state,
        })

        self.assertRedirects(response, reverse('default-profile'), fetch_redirect_response=False)
        self.assertFalse(GitHubIdentity.objects.filter(user=self.user).exists())
        exchange_code_mock.assert_called_once()

    @patch('benchmarks.views.github.fetch_user')
    @patch('benchmarks.views.github.exchange_code', return_value='temporary-token')
    def test_github_identity_cannot_be_linked_twice(self, exchange_code_mock, fetch_user_mock):
        other_user = User.objects.create(
            email='other@example.com',
            is_active=True,
        )
        other_user.set_password('password')
        other_user.save()
        GitHubIdentity.objects.create(
            user=other_user,
            github_user_id=12345,
            login='octocat',
        )
        fetch_user_mock.return_value = GitHubUser(12345, 'octocat', '')
        _, state, _ = self._start_connection()

        response = self.client.get(reverse('github-callback'), {
            'code': 'authorization-code',
            'state': state,
        })

        self.assertRedirects(response, reverse('default-profile'), fetch_redirect_response=False)
        self.assertFalse(GitHubIdentity.objects.filter(user=self.user).exists())

    def test_disconnect_requires_post_and_removes_identity(self):
        GitHubIdentity.objects.create(
            user=self.user,
            github_user_id=12345,
            login='octocat',
        )

        get_response = self.client.get(reverse('github-disconnect'))
        post_response = self.client.post(reverse('github-disconnect'))

        self.assertEqual(get_response.status_code, 405)
        self.assertRedirects(post_response, reverse('default-profile'), fetch_redirect_response=False)
        self.assertFalse(GitHubIdentity.objects.filter(user=self.user).exists())

    @patch('benchmarks.views.user.render', return_value=HttpResponse())
    def test_profile_context_includes_connected_github_account(self, render_mock):
        identity = GitHubIdentity.objects.create(
            user=self.user,
            github_user_id=12345,
            login='octocat',
        )
        request = RequestFactory().get(reverse('default-profile'))
        request.user = self.user

        ProfileAccount.as_view()(request)

        context = render_mock.call_args.args[2]
        self.assertEqual(context['github_identity'], identity)

    def test_submission_attribution_uses_verified_identity(self):
        GitHubIdentity.objects.create(
            user=self.user,
            github_user_id=12345,
            login='octocat',
        )

        attribution = get_github_submission_attribution(self.user)

        self.assertEqual(attribution, {
            'github_user_id': 12345,
            'github_login': 'octocat',
        })

    def test_submission_omits_unlinked_github_identity(self):
        self.assertEqual(get_github_submission_attribution(self.user), {})


@override_settings(
    GITHUB_APP_CLIENT_ID='github-client-id',
    GITHUB_APP_CLIENT_SECRET='github-client-secret',
    GITHUB_APP_CALLBACK_URL='https://example.com/account/github/callback/',
    GITHUB_HTTP_TIMEOUT_SECONDS=10,
)
class GitHubServiceTest(SimpleTestCase):
    @patch('benchmarks.github.requests.post')
    def test_exchange_code_uses_pkce_verifier(self, post_mock):
        post_mock.return_value.json.return_value = {'access_token': 'temporary-token'}

        token = exchange_code(
            code='authorization-code',
            callback_url='https://example.com/account/github/callback/',
            code_verifier='pkce-verifier',
        )

        self.assertEqual(token, 'temporary-token')
        request_data = post_mock.call_args.kwargs['data']
        self.assertEqual(request_data['code_verifier'], 'pkce-verifier')
        self.assertEqual(request_data['client_secret'], 'github-client-secret')

    @patch('benchmarks.github.requests.get')
    def test_fetch_user_returns_stable_github_id(self, get_mock):
        get_mock.return_value.json.return_value = {
            'id': 12345,
            'login': 'octocat',
            'avatar_url': 'https://avatars.githubusercontent.com/u/12345',
        }

        github_user = fetch_user('temporary-token')

        self.assertEqual(github_user.user_id, 12345)
        self.assertEqual(github_user.login, 'octocat')
        headers = get_mock.call_args.kwargs['headers']
        self.assertEqual(headers['Authorization'], 'Bearer temporary-token')
