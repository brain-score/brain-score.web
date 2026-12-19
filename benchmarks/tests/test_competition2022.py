"""The 2022 competition page and its data file (benchmarks/data/competition2022.json).

The page reads only the repository file, so these tests use no database rows.
"""
import json
import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve
from django.utils.html import escape

from benchmarks.models import User
from benchmarks.public_names import has_at_sign, public_display_name
from benchmarks.views import competition2022

TRACKS = competition2022.TRACKS
HASH_PATTERNS = re.compile(rb'pbkdf2[_]|argon[2]|bcryp[t]|sha1[$]|md5[$]|[$]2[abxy][$]', re.IGNORECASE)
ACCOUNT_KEYS = {'email', 'password', 'last_login', 'is_superuser', 'is_staff', 'is_active', 'username',
                'first_name', 'last_name', 'date_joined'}
USER_KEYS = {'display_name', 'id'}
ROW_KEYS = {'id', 'name', 'reference_identifier', 'public', 'competition', 'rank', 'user', 'scores',
            'num_secondary_models', 'primary_model_id'}


def load_raw():
    return competition2022.DATA_FILE.read_bytes()


def load_data():
    return json.loads(load_raw())


def all_rows(data):
    return [row for track in TRACKS for row in data[f'models_{track}']]


def walk_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_keys(item)


class CompetitionDataFileTests(SimpleTestCase):
    def test_the_file_is_outside_the_static_root(self):
        static_root = (Path(settings.BASE_DIR) / 'static').resolve()
        self.assertNotIn(static_root, competition2022.DATA_FILE.resolve().parents)
        self.assertFalse((static_root / 'benchmarks' / 'competition2022_data.pkl').exists())

    def test_no_password_hash_pattern(self):
        self.assertEqual(len(HASH_PATTERNS.findall(load_raw())), 0)

    def test_no_account_field(self):
        self.assertEqual(ACCOUNT_KEYS & set(walk_keys(load_data())), set())

    def test_rows_and_submitters_hold_only_shown_fields(self):
        rows = all_rows(load_data())
        self.assertEqual(len(rows), 562)
        for row in rows:
            self.assertLessEqual(set(row), ROW_KEYS)
            self.assertLessEqual(set(row['user']), USER_KEYS)

    def test_no_at_sign_in_a_user_field(self):
        for row in all_rows(load_data()):
            for value in row['user'].values():
                if isinstance(value, str):
                    self.assertNotIn('@', value)
                    self.assertFalse(has_at_sign(value))

    def test_display_names_follow_the_public_name_rule(self):
        for row in all_rows(load_data()):
            name = row['user']['display_name']
            self.assertEqual(name, public_display_name(name))

    def test_a_private_row_keeps_the_submitter_id_and_a_public_row_does_not(self):
        # get_visibility compares this id with the visitor's id: without it, a visitor with no
        # id would count as the owner of a private row.
        for row in all_rows(load_data()):
            if row['public']:
                self.assertNotIn('id', row['user'])
            else:
                self.assertIsInstance(row['user']['id'], int)
                self.assertEqual(row['competition'], 'cosyne2022')

    def test_each_row_has_one_score_for_each_benchmark(self):
        data = load_data()
        for track in TRACKS:
            count = len(data[f'benchmarks_{track}'])
            for row in data[f'models_{track}']:
                self.assertEqual(len(row['scores']), count)
                for score in row['scores']:
                    self.assertEqual(len(score), len(data['score_fields']))

    def test_stimulus_samples_exist(self):
        samples = Path(settings.BASE_DIR) / 'static' / 'benchmarks' / 'img' / 'benchmark_samples'
        for sample in load_data()['stimuli_samples']:
            self.assertTrue((samples / sample['path']).is_file(), sample['path'])


class CompetitionPageTests(SimpleTestCase):
    """GET /competition2022/ renders from the file; SimpleTestCase fails on any database query."""

    def setUp(self):
        competition2022.load_context.cache_clear()
        self.addCleanup(competition2022.load_context.cache_clear)
        self.data = load_data()

    def render(self, user):
        request = RequestFactory().get('/competition2022/')
        request.user = user
        request.session = SessionStore()
        request._messages = FallbackStorage(request)
        resolve('/competition2022/')  # loads the URLconf and with it every template filter
        return competition2022.view(request).content.decode()

    def test_the_page_renders_the_three_tracks(self):
        response = self.client.get('/competition2022/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for key in competition2022.LEADERBOARD_KEYS:
            self.assertIn(f'data-target="tab-{key}"', html)
        private = sum(1 for row in all_rows(self.data) if not row['public'])
        self.assertEqual(html.count('Anonymous Submitter #'), private)
        secondary = sum(1 for row in all_rows(self.data) if 'primary_model_id' in row)
        self.assertEqual(html.count('class="is-secondary-model"'), secondary)
        self.assertNotIn('<p>No data.</p>', html)

    def test_a_private_row_shows_its_name_only_to_its_owner(self):
        row = next(row for row in self.data['models_average_vision'] if not row['public'])
        anonymous = self.render(AnonymousUser())
        owner = self.render(User(id=row['user']['id'], is_superuser=False))
        label = f'Model #{row["id"]}'
        self.assertIn(label, anonymous)
        self.assertNotIn(label, owner)
        self.assertIn(escape(row['name']), owner)

    def test_an_unreadable_file_gives_empty_tables(self):
        with patch.object(competition2022, 'DATA_FILE', Path(settings.BASE_DIR) / 'no-such-file.json'), \
                self.assertLogs('benchmarks.views.competition2022', level='ERROR'):
            response = self.client.get('/competition2022/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode().count('<p>No data.</p>'), 3)
