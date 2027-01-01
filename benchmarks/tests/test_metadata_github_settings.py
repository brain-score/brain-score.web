import importlib.util
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, override_settings
from web.metadata_github_settings import load_metadata_github_settings
from benchmarks.model_metadata.github import GitHub, ProposalError, metadata_available
from benchmarks.views.report_issue import report_issue_view


class MetadataGitHubSettingsTests(SimpleTestCase):
    def test_metadata_probe_handles_core_not_installed(self):
        with patch(
            "importlib.util.find_spec",
            side_effect=ModuleNotFoundError(name="brainscore_core"),
        ):
            self.assertFalse(metadata_available())

    def test_metadata_probe_handles_core_before_metadata_was_added(self):
        with patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(metadata_available())

    def test_metadata_probe_does_not_hide_broken_installations(self):
        with patch(
            "importlib.util.find_spec", side_effect=ModuleNotFoundError(name="yaml")
        ):
            with self.assertRaises(ModuleNotFoundError):
                metadata_available()

    def fixture(self):
        return {
            "GITHUB_CLIENT_ID": "client",
            "GITHUB_CLIENT_SECRET": "credential",
            "GITHUB_APP_SLUG": "Brain-Score Contributions",
            "GITHUB_PUBLIC_LINK": "https://github.com/apps/brain-score-contributions",
            "GITHUB_CALLBACK_URL": "http://127.0.0.1:8767/metadata/github/callback/",
        }

    def test_disabled_unconfigured_site_does_not_read_aws(self):
        reader = Mock()
        config = load_metadata_github_settings({}, reader)
        reader.assert_not_called()
        self.assertEqual(config["METADATA_GITHUB_CLIENT_SECRET"], "")

    def test_secret_mapping_derives_slug_without_enabling_submission(self):
        reader = Mock(return_value=self.fixture())
        config = load_metadata_github_settings(
            {"METADATA_GITHUB_SECRET_NAME": "app-secret"}, reader
        )
        reader.assert_called_once_with("app-secret", "us-east-2")
        self.assertEqual(
            config["METADATA_GITHUB_APP_SLUG"], "brain-score-contributions"
        )
        self.assertEqual(config["METADATA_GITHUB_CLIENT_SECRET"], "credential")
        self.assertFalse(config["MODEL_METADATA_EDIT_ENABLED"])

    def test_canonical_production_enables_existing_app_and_https_callback(self):
        values = dict(self.fixture(), GITHUB_APP_ID="123", GITHUB_APP_PRIVATE_KEY="private-key")
        for domain in ["brain-score.org", "localhost:www.brain-score.org", "WWW.BRAIN-SCORE.ORG"]:
            reader = Mock(return_value=values)
            config = load_metadata_github_settings({"DOMAIN": domain}, reader)
            reader.assert_called_once_with("Brain-Score_Contributions_GitHub_App", "us-east-2")
            self.assertTrue(config["MODEL_METADATA_EDIT_ENABLED"])
            self.assertEqual(config["METADATA_GITHUB_CALLBACK_URL"], "https://www.brain-score.org/metadata/github/callback/")

    def test_production_can_be_disabled_without_loading_credentials(self):
        reader = Mock()
        config = load_metadata_github_settings({"DOMAIN": "brain-score.org", "MODEL_METADATA_EDIT_ENABLED": "0"}, reader)
        reader.assert_not_called()
        self.assertFalse(config["MODEL_METADATA_EDIT_ENABLED"])

    def test_dev_staging_and_local_tests_never_inherit_production_enablement(self):
        for environ in [
            {"DOMAIN": "localhost:Brain-score-web-development.eba-e8pevjnc.us-east-2.elasticbeanstalk.com"},
            {"DOMAIN": "localhost:Brain-score-web-staging.eba-e8pevjnc.us-east-2.elasticbeanstalk.com"},
            {"DOMAIN": "brain-score.org", "DJANGO_ENV": "development"},
            {"DOMAIN": "brain-score.org", "DJANGO_ENV": "staging"},
            {"DOMAIN": "www.brain-score.org", "DJANGO_ENV": "test"},
        ]:
            reader = Mock()
            config = load_metadata_github_settings(environ, reader)
            reader.assert_not_called()
            self.assertFalse(config["MODEL_METADATA_EDIT_ENABLED"])

    def test_benchmark_editor_is_off_by_default_in_every_environment(self):
        values = dict(self.fixture(), GITHUB_APP_ID="123", GITHUB_APP_PRIVATE_KEY="private-key")
        for environ in [
            {},
            {"DOMAIN": "brain-score.org"},
            {"DOMAIN": "www.brain-score.org", "MODEL_METADATA_EDIT_ENABLED": "1"},
            {"DOMAIN": "brain-score.org", "DJANGO_ENV": "development"},
            {"DOMAIN": "brain-score.org", "DJANGO_ENV": "staging"},
        ]:
            config = load_metadata_github_settings(environ, Mock(return_value=values))
            self.assertFalse(config["BENCHMARK_METADATA_EDIT_ENABLED"], environ)

    def test_benchmark_editor_switch_adds_no_secret_and_needs_no_other_value(self):
        reader = Mock()
        config = load_metadata_github_settings({"BENCHMARK_METADATA_EDIT_ENABLED": "1"}, reader)
        reader.assert_not_called()
        self.assertTrue(config["BENCHMARK_METADATA_EDIT_ENABLED"])
        self.assertFalse(config["MODEL_METADATA_EDIT_ENABLED"])
        values = dict(self.fixture(), GITHUB_APP_ID="123", GITHUB_APP_PRIVATE_KEY="private-key")
        reader = Mock(return_value=values)
        config = load_metadata_github_settings(
            {"DOMAIN": "brain-score.org", "BENCHMARK_METADATA_EDIT_ENABLED": "1"}, reader)
        reader.assert_called_once_with("Brain-Score_Contributions_GitHub_App", "us-east-2")
        self.assertTrue(config["BENCHMARK_METADATA_EDIT_ENABLED"])
        self.assertTrue(config["MODEL_METADATA_EDIT_ENABLED"])

    def test_production_enablement_rejects_incomplete_app_configuration(self):
        with self.assertRaises(ImproperlyConfigured):
            load_metadata_github_settings({"DOMAIN": "brain-score.org"}, lambda *args: self.fixture())

    def test_explicit_production_callback_overrides_default(self):
        values = dict(self.fixture(), GITHUB_APP_ID="123", GITHUB_APP_PRIVATE_KEY="private-key")
        callback = "https://brain-score.org/metadata/github/callback/"
        config = load_metadata_github_settings({"DOMAIN": "brain-score.org", "METADATA_GITHUB_CALLBACK_URL": callback}, lambda *args: values)
        self.assertEqual(config["METADATA_GITHUB_CALLBACK_URL"], callback)

    def test_environment_can_override_callback_for_deployment(self):
        callback = "https://dev.example.org/metadata/github/callback/"
        config = load_metadata_github_settings(
            {
                "METADATA_GITHUB_SECRET_NAME": "app-secret",
                "METADATA_GITHUB_CALLBACK_URL": callback,
            },
            lambda *args: self.fixture(),
        )
        self.assertEqual(config["METADATA_GITHUB_CALLBACK_URL"], callback)

    def test_installation_credentials_required_when_enabling_editing(self):
        values = dict(
            self.fixture(), GITHUB_APP_ID="123", GITHUB_APP_PRIVATE_KEY="private-key"
        )
        environ = {
            "METADATA_GITHUB_SECRET_NAME": "app-secret",
            "MODEL_METADATA_EDIT_ENABLED": "1",
        }
        config = load_metadata_github_settings(environ, lambda *args: values)
        self.assertEqual(config["METADATA_GITHUB_APP_ID"], "123")
        self.assertEqual(config["METADATA_GITHUB_APP_PRIVATE_KEY"], "private-key")
        with self.assertRaises(ImproperlyConfigured):
            load_metadata_github_settings(environ, lambda *args: self.fixture())

    def test_invalid_or_missing_configuration_fails_without_disclosing_values(self):
        for callback in [
            "http://example.org/metadata/github/callback/",
            "https://example.org/wrong/",
            "https://user:credential@example.org/metadata/github/callback/",
            "https://[",
        ]:
            with (
                self.subTest(callback=callback),
                self.assertRaises(ImproperlyConfigured) as error,
            ):
                load_metadata_github_settings(
                    {"METADATA_GITHUB_SECRET_NAME": "app-secret"},
                    lambda *args: dict(self.fixture(), GITHUB_CALLBACK_URL=callback),
                )
            self.assertNotIn("credential", str(error.exception))
        with self.assertRaises(ImproperlyConfigured):
            load_metadata_github_settings(
                {"METADATA_GITHUB_SECRET_NAME": "app-secret"},
                lambda *args: dict(self.fixture(), GITHUB_CLIENT_SECRET=""),
            )

    def test_secret_reader_error_is_sanitized(self):
        with self.assertRaises(ImproperlyConfigured) as error:
            load_metadata_github_settings(
                {"METADATA_GITHUB_SECRET_NAME": "app-secret"},
                Mock(side_effect=RuntimeError("credential")),
            )
        self.assertNotIn("credential", str(error.exception))


class InstallationTokenTests(SimpleTestCase):
    def test_signed_jwt_and_repository_scoped_installation_token(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            PrivateFormat,
            NoEncryption,
        )

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ).decode()
        calls = []

        def request(client, method, path, **kwargs):
            claims = jwt.decode(
                client.session.headers["Authorization"].split(" ", 1)[1],
                key.public_key(),
                algorithms=["RS256"],
            )
            self.assertEqual(claims["iss"], "123")
            self.assertLessEqual(claims["exp"] - claims["iat"], 600)
            calls.append((method, path, kwargs))
            return {"id": 456} if method == "GET" else {"token": "installation-token"}

        with (
            override_settings(
                METADATA_GITHUB_APP_ID="123", METADATA_GITHUB_APP_PRIVATE_KEY=pem
            ),
            patch.object(GitHub, "request", request),
        ):
            api = GitHub.installation({"repository": "brain-score/vision"})
            reader = GitHub.installation(
                {"repository": "brain-score/vision"}, read_only=True
            )
        self.assertTrue(reader.read_only)
        self.assertEqual(
            calls[3],
            (
                "POST",
                "/app/installations/456/access_tokens",
                {
                    "json": {
                        "repositories": ["vision"],
                        "permissions": {"contents": "read", "pull_requests": "read"},
                    }
                },
            ),
        )
        self.assertEqual(
            api.session.headers["Authorization"], "Bearer installation-token"
        )
        self.assertEqual(
            calls[0][:2], ("GET", "/repos/brain-score/vision/installation")
        )
        self.assertEqual(
            calls[1],
            (
                "POST",
                "/app/installations/456/access_tokens",
                {
                    "json": {
                        "repositories": ["vision"],
                        "permissions": {"contents": "write", "pull_requests": "write"},
                    }
                },
            ),
        )

    @override_settings(METADATA_GITHUB_APP_ID="123", METADATA_GITHUB_APP_PRIVATE_KEY="")
    def test_missing_key_never_calls_github(self):
        with (
            patch.object(GitHub, "request") as request,
            self.assertRaises(ProposalError),
        ):
            GitHub.installation({"repository": "brain-score/vision"})
        request.assert_not_called()

    def test_branch_only_uses_master_and_reuses_exact_ref(self):
        api = GitHub("installation-token")
        config = {"repository": "brain-score/vision", "branch": "master"}
        branch = api.proposal_branch("nonce", 12, "contributor")
        with patch.object(
            api,
            "request",
            side_effect=[
                [{"ref": "refs/heads/" + branch + "-other"}],
                {"object": {"sha": "master-head"}},
                {},
                [{"ref": "refs/heads/" + branch}],
            ],
        ) as request:
            self.assertEqual(
                api.create_branch(config, "nonce", 12, "contributor"), branch
            )
            self.assertEqual(
                api.create_branch(config, "nonce", 12, "contributor"), branch
            )
        writes = [call for call in request.call_args_list if call.args[0] != "GET"]
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].args, ("POST", "/repos/brain-score/vision/git/refs"))
        self.assertEqual(
            writes[0].kwargs["json"],
            {"ref": "refs/heads/" + branch, "sha": "master-head"},
        )


class FakeGitHub:
    """Answers at the HTTP boundary and records each request, so no test uses a network."""

    def __init__(self, token_status=201, issue_status=201, issue_error=None, message="text of GitHub"):
        self.token_status, self.issue_status = token_status, issue_status
        self.issue_error, self.message = issue_error, message
        self.calls = []

    def __call__(self, session, method, url, **kwargs):
        path = url.removeprefix("https://api.github.com")
        self.calls.append(
            (method, path, kwargs.get("json"), session.headers["Authorization"])
        )
        if path.endswith("/installation"):
            return self.response(200, {"id": 456})
        if path.endswith("/access_tokens"):
            return self.response(
                self.token_status,
                {"token": "installation-token"}
                if self.token_status == 201
                else {"message": "text of GitHub"},
            )
        if self.issue_error:
            raise self.issue_error
        return self.response(
            self.issue_status,
            {"html_url": "https://github.com/issue/7", "number": 7}
            if self.issue_status == 201
            else {"message": self.message},
        )

    @staticmethod
    def response(status, body):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response


@override_settings(METADATA_GITHUB_APP_ID="123", METADATA_GITHUB_APP_PRIVATE_KEY="test-key")
@patch("jwt.encode", Mock(return_value="signed-app-jwt"))
class ReportIssueTests(SimpleTestCase):
    FORM = {
        "issue_type": "bug",
        "title": "The table does not load",
        "description": "The leaderboard table stays empty after a reload.",
    }

    def submit(self, github):
        request = RequestFactory().post(
            "/report-issue/", json.dumps(self.FORM), content_type="application/json"
        )
        with patch.object(
            requests.Session, "request", lambda session, *args, **kwargs: github(session, *args, **kwargs)
        ):
            response = report_issue_view(request)
        return response.status_code, json.loads(response.content)

    def assert_refused(self, github, logged):
        with self.assertLogs("benchmarks.views.report_issue", "ERROR") as logs:
            status, body = self.submit(github)
        self.assertEqual(status, 500)
        self.assertEqual(
            body,
            {
                "success": False,
                "error": "Your issue could not be submitted, please try again later.",
            },
        )
        output = "\n".join(logs.output)
        self.assertIn(logged, output)
        for credential in ("installation-token", "signed-app-jwt", "test-key"):
            self.assertNotIn(credential, output)
        return output

    def test_issue_uses_a_token_for_issues_of_the_website_repository_only(self):
        github = FakeGitHub()
        status, body = self.submit(github)
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "success": True,
                "message": "Issue submitted successfully",
                "issue_url": "https://github.com/issue/7",
                "issue_number": 7,
            },
        )
        lookup, token, issue = github.calls
        self.assertEqual(lookup[:2], ("GET", "/repos/brain-score/brain-score.web/installation"))
        self.assertEqual(
            token[:3],
            (
                "POST",
                "/app/installations/456/access_tokens",
                {"repositories": ["brain-score.web"], "permissions": {"issues": "write"}},
            ),
        )
        self.assertEqual(issue[:2], ("POST", "/repos/brain-score/brain-score.web/issues"))
        self.assertEqual(issue[2]["title"], "[BUG] The table does not load")
        self.assertEqual(issue[2]["labels"], ["bug", "auto-generated"])
        self.assertEqual(issue[3], "Bearer installation-token")

    def test_refused_token_creates_no_issue(self):
        github = FakeGitHub(token_status=422)
        self.assert_refused(github, "HTTP 422")
        self.assertEqual(len(github.calls), 2)

    def test_refused_issue_logs_the_text_of_github(self):
        self.assert_refused(FakeGitHub(issue_status=403), "text of GitHub")
        echo = "text of GitHub: Bearer installation-token"
        self.assert_refused(FakeGitHub(issue_status=403, message=echo), "Bearer [token]")
        # The cut at 500 characters falls inside this token; no part of it may stay.
        split = "x" * (490 - len('{"message": "')) + "installation-token"
        output = self.assert_refused(FakeGitHub(issue_status=403, message=split), "x[token]")
        self.assertNotIn("install", output)

    def test_request_error_does_not_log_a_header(self):
        error = requests.exceptions.InvalidHeader("Bearer installation-token")
        self.assert_refused(FakeGitHub(issue_error=error), "InvalidHeader")

    @patch.dict("os.environ", {"GITHUB_TOKEN": "other-token"})
    def test_missing_app_key_never_calls_github(self):
        github = FakeGitHub()
        with override_settings(METADATA_GITHUB_APP_PRIVATE_KEY="", GITHUB_TOKEN="other-token"):
            self.assert_refused(github, "private key is not configured")
        self.assertEqual(github.calls, [])


class SettingsSecretsTests(SimpleTestCase):
    """Loads a private copy of web/settings.py with a fake secret store."""

    COMMON = ["brainscore-django-secret-key", "brainscore-email", "brainscore-1-ohio-cred-migrated"]

    def load(self, **environ):
        names = []
        store = {
            "brainscore-django-secret-key": {"SECRET_KEY": "stored-key"},
            "brainscore-email": {"host": "smtp", "address": "a", "password": "p", "django_gmail_password": "g"},
            "brainscore-cache-refresh": {"token": "stored-token"},
            "brainscore-valkey-production": {"host": "valkey"},
            "Brain-Score_Contributions_GitHub_App": {
                "GITHUB_APP_ID": "1", "GITHUB_APP_PRIVATE_KEY": "k", "GITHUB_CLIENT_ID": "c",
                "GITHUB_CLIENT_SECRET": "s", "GITHUB_APP_SLUG": "app",
            },
        }

        def get_secret_value(SecretId):
            names.append(SecretId)
            database = {"username": "user of " + SecretId, "password": "p", "host": "h", "port": 1,
                        "engine": "postgres", "dbInstanceIdentifier": "instance"}
            return {"SecretString": json.dumps(store.get(SecretId, database))}

        client = SimpleNamespace(get_secret_value=get_secret_value)
        spec = importlib.util.find_spec("web.settings")
        module = importlib.util.module_from_spec(spec)
        with (
            patch.dict("os.environ", environ, clear=True),
            patch("boto3.client", return_value=client),
            patch("boto3.session.Session", return_value=SimpleNamespace(client=lambda **kwargs: client)),
            patch("builtins.print"),
        ):
            spec.loader.exec_module(module)
        return names, module

    def test_tests_read_only_the_secret_of_the_test_database(self):
        names, config = self.load(DJANGO_ENV="test")
        self.assertEqual(names, ["brainscore-web-tests"])
        database = config.DATABASES["default"]
        self.assertEqual(database["NAME"], "web_tests")
        self.assertEqual(database["TEST"]["NAME"], "web_tests")
        self.assertEqual(database["USER"], "user of brainscore-web-tests")
        self.assertEqual(config.EMAIL_BACKEND, "django.core.mail.backends.locmem.EmailBackend")
        self.assertTrue(config.SECRET_KEY)
        # The refresh tests need a token; the Jenkins run sets neither DEBUG nor a token.
        self.assertTrue(config.CACHE_REFRESH_TOKEN)

    def test_tests_keep_the_overrides(self):
        names, config = self.load(DJANGO_ENV="test", DB_CRED="other-database", CACHE_REFRESH_TOKEN="given")
        self.assertEqual(names, ["other-database"])
        self.assertEqual(config.DATABASES["default"]["USER"], "user of other-database")
        self.assertEqual(config.CACHE_REFRESH_TOKEN, "given")

    def test_production_reads_its_secrets(self):
        names, config = self.load(DJANGO_ENV="production", DOMAIN="www.brain-score.org")
        self.assertEqual(names, self.COMMON + [
            "brainscore-valkey-production", "brainscore-cache-refresh", "Brain-Score_Contributions_GitHub_App"])
        self.assertEqual(config.SECRET_KEY, "stored-key")
        self.assertEqual(config.CACHE_REFRESH_TOKEN, "stored-token")
        self.assertEqual(config.EMAIL_HOST, "smtp")
        self.assertFalse(hasattr(config, "EMAIL_BACKEND"))
        self.assertEqual(config.DATABASES["default"]["NAME"], "instance")

    def test_no_environment_reads_the_same_secrets_as_before(self):
        names, _ = self.load()
        self.assertEqual(names, self.COMMON + ["brainscore-cache-refresh"])
