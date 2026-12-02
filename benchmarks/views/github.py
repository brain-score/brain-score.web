import base64
import hashlib
import secrets

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from benchmarks.github import (
    GitHubAPIError,
    build_authorization_url,
    exchange_code,
    fetch_user,
)
from benchmarks.models import GitHubIdentity


OAUTH_STATE_SESSION_KEY = 'github_oauth_state'
OAUTH_VERIFIER_SESSION_KEY = 'github_oauth_code_verifier'


def _profile_redirect():
    return redirect('default-profile')


def _callback_url(request):
    if settings.GITHUB_APP_CALLBACK_URL:
        return settings.GITHUB_APP_CALLBACK_URL
    return request.build_absolute_uri(reverse('github-callback'))


def _code_challenge(verifier):
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b'=').decode()


@require_GET
def connect(request):
    if not request.user.is_authenticated:
        return _profile_redirect()
    if not settings.GITHUB_APP_CLIENT_ID or not settings.GITHUB_APP_CLIENT_SECRET:
        messages.error(request, 'GitHub account linking is not configured.')
        return _profile_redirect()

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    request.session[OAUTH_STATE_SESSION_KEY] = state
    request.session[OAUTH_VERIFIER_SESSION_KEY] = verifier
    authorization_url = build_authorization_url(
        callback_url=_callback_url(request),
        state=state,
        code_challenge=_code_challenge(verifier),
    )
    return redirect(authorization_url)


@require_GET
def callback(request):
    expected_state = request.session.pop(OAUTH_STATE_SESSION_KEY, None)
    verifier = request.session.pop(OAUTH_VERIFIER_SESSION_KEY, None)
    received_state = request.GET.get('state', '')

    if not request.user.is_authenticated:
        return _profile_redirect()
    if not expected_state or not verifier or not secrets.compare_digest(expected_state, received_state):
        return HttpResponseBadRequest('Invalid GitHub authorization state.')
    if request.GET.get('error'):
        messages.error(request, 'GitHub account linking was cancelled.')
        return _profile_redirect()

    code = request.GET.get('code')
    if not code:
        return HttpResponseBadRequest('GitHub did not return an authorization code.')

    try:
        access_token = exchange_code(code, _callback_url(request), verifier)
        github_user = fetch_user(access_token)
        existing_identity = GitHubIdentity.objects.filter(
            github_user_id=github_user.user_id,
        ).exclude(user=request.user).first()
        if existing_identity:
            messages.error(request, 'That GitHub account is already connected to another Brain-Score account.')
            return _profile_redirect()

        with transaction.atomic():
            GitHubIdentity.objects.update_or_create(
                user=request.user,
                defaults={
                    'github_user_id': github_user.user_id,
                    'login': github_user.login,
                    'avatar_url': github_user.avatar_url,
                },
            )
    except GitHubAPIError:
        messages.error(request, 'Brain-Score could not connect your GitHub account. Please try again.')
        return _profile_redirect()
    except IntegrityError:
        messages.error(request, 'That GitHub account is already connected to another Brain-Score account.')
        return _profile_redirect()

    messages.success(request, f'Connected GitHub account @{github_user.login}.')
    return _profile_redirect()


@require_POST
def disconnect(request):
    if not request.user.is_authenticated:
        return _profile_redirect()
    GitHubIdentity.objects.filter(user=request.user).delete()
    messages.success(request, 'Disconnected your GitHub account.')
    return _profile_redirect()
