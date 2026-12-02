from dataclasses import dataclass
from urllib.parse import urlencode

import requests
from django.conf import settings


class GitHubAPIError(Exception):
    pass


@dataclass(frozen=True)
class GitHubUser:
    user_id: int
    login: str
    avatar_url: str


def build_authorization_url(callback_url, state, code_challenge):
    query = urlencode({
        'client_id': settings.GITHUB_APP_CLIENT_ID,
        'redirect_uri': callback_url,
        'state': state,
        'code_challenge': code_challenge,
        'code_challenge_method': 'S256',
    })
    return f'{settings.GITHUB_OAUTH_AUTHORIZE_URL}?{query}'


def exchange_code(code, callback_url, code_verifier):
    try:
        response = requests.post(
            settings.GITHUB_OAUTH_TOKEN_URL,
            headers={'Accept': 'application/json'},
            data={
                'client_id': settings.GITHUB_APP_CLIENT_ID,
                'client_secret': settings.GITHUB_APP_CLIENT_SECRET,
                'code': code,
                'redirect_uri': callback_url,
                'code_verifier': code_verifier,
            },
            timeout=settings.GITHUB_HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise GitHubAPIError('GitHub authorization failed') from error

    access_token = payload.get('access_token')
    if not access_token:
        raise GitHubAPIError(payload.get('error_description', 'GitHub did not return an access token'))
    return access_token


def fetch_user(access_token):
    try:
        response = requests.get(
            f'{settings.GITHUB_API_URL}/user',
            headers={
                'Accept': 'application/vnd.github+json',
                'Authorization': f'Bearer {access_token}',
                'X-GitHub-Api-Version': settings.GITHUB_API_VERSION,
            },
            timeout=settings.GITHUB_HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        payload = response.json()
        return GitHubUser(
            user_id=int(payload['id']),
            login=payload['login'],
            avatar_url=payload.get('avatar_url', ''),
        )
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        raise GitHubAPIError('GitHub user lookup failed') from error
