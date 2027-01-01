"""The 2022 competition page and its data file (benchmarks/data/competition2022.json).

The page reads only the repository file, so these tests use no database rows. Assertions
compare booleans and counts, so that a failure never prints a name or the page.
"""
import copy
import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve
from django.utils.html import escape

from benchmarks.models import User
from benchmarks.public_names import has_at_sign, public_display_name
from benchmarks.views import competition2022
from benchmarks.views.competition2022 import Record
from benchmarks.views.index import get_visibility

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

    def test_the_file_passes_validation(self):
        competition2022.validate(load_data())

    def test_no_password_hash_pattern(self):
        self.assertEqual(len(HASH_PATTERNS.findall(load_raw())), 0)

    def test_no_account_field(self):
        self.assertEqual(len(ACCOUNT_KEYS & set(walk_keys(load_data()))), 0)

    def test_rows_and_submitters_hold_only_shown_fields(self):
        rows = all_rows(load_data())
        self.assertEqual(len(rows), 562)
        self.assertEqual(sum(1 for row in rows if not set(row) <= ROW_KEYS), 0)
        self.assertEqual(sum(1 for row in rows if not set(row['user']) <= USER_KEYS), 0)

    def test_no_at_sign_in_a_user_field(self):
        values = [value for row in all_rows(load_data()) for value in row['user'].values()
                  if isinstance(value, str)]
        self.assertEqual(sum(1 for value in values if '@' in value or has_at_sign(value)), 0)

    def test_display_names_follow_the_public_name_rule(self):
        names = [row['user']['display_name'] for row in all_rows(load_data())]
        self.assertEqual(sum(1 for name in names if name != public_display_name(name)), 0)

    def test_a_private_row_keeps_the_submitter_id_and_a_public_row_does_not(self):
        # get_visibility compares this id with the visitor's id.
        rows = all_rows(load_data())
        public = [row for row in rows if row['public']]
        private = [row for row in rows if not row['public']]
        self.assertEqual(sum(1 for row in public if 'id' in row['user']), 0)
        self.assertEqual(sum(1 for row in private if not isinstance(row['user'].get('id'), int)), 0)
        self.assertEqual(sum(1 for row in rows if row['competition'] != 'cosyne2022'), 0)

    def test_each_row_has_one_score_for_each_benchmark(self):
        data = load_data()
        for track in TRACKS:
            count = len(data[f'benchmarks_{track}'])
            rows = data[f'models_{track}']
            self.assertEqual(sum(1 for row in rows if len(row['scores']) != count), 0)
            self.assertEqual(sum(1 for row in rows for score in row['scores']
                                 if len(score) != len(data['score_fields'])), 0)

    def test_stimulus_samples_exist(self):
        samples = Path(settings.BASE_DIR) / 'static' / 'benchmarks' / 'img' / 'benchmark_samples'
        missing = [sample for sample in load_data()['stimuli_samples'] if not (samples / sample['path']).is_file()]
        self.assertEqual(len(missing), 0)


def private_row(data):
    """The private row with the longest model name (unlikely to occur in the page's own text)."""
    return max((row for row in data['models_average_vision'] if not row['public']), key=lambda row: len(row['name']))


def _set(path, value):
    def change(data):
        target = data
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


def _private_user_change(key, value=None, delete=False):
    def change(data):
        user = private_row(data)['user']
        if delete:
            del user[key]
        else:
            user[key] = value
    return change


def _private_row_change(key, value=None, delete=False):
    def change(data):
        row = private_row(data)
        if delete:
            del row[key]
        else:
            row[key] = value
    return change


# Each change makes the file invalid; validation must reject it before the page renders.
INVALID_CHANGES = {
    'private row without owner id': _private_user_change('id', delete=True),
    'private row without competition': _private_row_change('competition', delete=True),
    'private row with another competition': _private_row_change('competition', 'other'),
    'private row with competition null': _private_row_change('competition', None),
    'owner id zero': _private_user_change('id', 0),
    'owner id negative': _private_user_change('id', -3),
    'owner id boolean': _private_user_change('id', True),
    'owner id text': _private_user_change('id', '17'),
    'public flag text': _private_row_change('public', 'no'),
    'public flag missing': _private_row_change('public', delete=True),
    'extra submitter field': _private_user_change('email', 'x'),
    'display name with an at sign': _private_user_change('display_name', 'name\uff20example'),
    'extra row field': _private_row_change('timestamp', '2022-01-01'),
    'scores short': lambda data: private_row(data)['scores'].pop(),
    'score not a list': lambda data: private_row(data)['scores'].__setitem__(0, 0.5),
    'integer stimulus sample': lambda data: data['stimuli_samples'].append(1),
    'integer in leaderboard keys': lambda data: data['leaderboard_keys'].append(1),
    'leaderboard keys integer': _set(['leaderboard_keys'], 1),
    'models list integer': _set(['models_V1'], 5),
    'benchmark without identifier': lambda data: data['benchmarks_V1'][0].pop('identifier'),
    'markup in comparison data': _set(['comparison_data'], '[]</script>'),
    'comparison data not JSON': _set(['comparison_data'], '[1,'),
    'extra top-level key': _set(['notes'], 'x'),
    'not an object': lambda data: data.clear(),
}


class CompetitionDataValidationTests(SimpleTestCase):
    def test_each_invalid_change_is_rejected(self):
        original = load_data()
        for label, change in INVALID_CHANGES.items():
            data = copy.deepcopy(original)
            change(data)
            with self.subTest(label):
                with self.assertRaises(competition2022.InvalidData):
                    competition2022.build_context(data)

    def test_an_absent_owner_id_never_matches_an_absent_visitor_id(self):
        for user in (Record({'display_name': None}), {'display_name': None}, None):
            model = Record({'id': 1, 'public': False, 'competition': 'cosyne2022', 'user': user})
            with self.subTest(type(user).__name__):
                self.assertEqual(get_visibility(model, AnonymousUser()), 'private_not_owner')


@override_settings(ROOT_URLCONF='benchmarks.urls')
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

    def get_with_file(self, data):
        """The anonymous page for a data file with this content; validation must log an error."""
        return self.get_with_text(json.dumps(data))

    def get_with_text(self, text):
        """The anonymous page for a data file with this text; the load must log an error and
        cache nothing."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'competition2022.json'
        path.write_text(text, encoding='utf-8')
        competition2022.load_context.cache_clear()
        with patch.object(competition2022, 'DATA_FILE', path), \
                self.assertLogs('benchmarks.views.competition2022', level='ERROR'):
            response = self.client.get('/competition2022/')
        self.assertEqual(competition2022.load_context.cache_info().currsize, 0)
        competition2022.load_context.cache_clear()
        return response

    def assert_empty_tables(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode().count('<p>No data.</p>'), 3)

    def test_the_page_renders_the_three_tracks(self):
        response = self.client.get('/competition2022/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(sum(1 for key in competition2022.LEADERBOARD_KEYS
                             if f'data-target="tab-{key}"' not in html), 0)
        private = sum(1 for row in all_rows(self.data) if not row['public'])
        self.assertEqual(html.count('Anonymous Submitter #'), private)
        secondary = sum(1 for row in all_rows(self.data) if 'primary_model_id' in row)
        self.assertEqual(html.count('class="is-secondary-model"'), secondary)
        self.assertEqual(html.count('<p>No data.</p>'), 0)

    def test_a_private_row_shows_its_name_only_to_its_owner(self):
        row = private_row(self.data)
        anonymous = self.render(AnonymousUser())
        owner = self.render(User(id=row['user']['id'], is_superuser=False))
        label = re.compile(rf'Model #{row["id"]}\s')
        self.assertTrue(bool(label.search(anonymous)))
        self.assertFalse(bool(label.search(owner)))
        self.assertTrue(escape(row['name']) in owner)

    def test_an_unreadable_file_gives_empty_tables(self):
        with patch.object(competition2022, 'DATA_FILE', Path(settings.BASE_DIR) / 'no-such-file.json'), \
                self.assertLogs('benchmarks.views.competition2022', level='ERROR'):
            response = self.client.get('/competition2022/')
        self.assert_empty_tables(response)

    def test_a_private_row_without_owner_id_or_competition_reveals_no_name(self):
        for label in ('private row without owner id', 'private row without competition'):
            data = copy.deepcopy(self.data)
            name = escape(private_row(data)['name'])
            INVALID_CHANGES[label](data)
            with self.subTest(label):
                response = self.get_with_file(data)
                self.assert_empty_tables(response)
                self.assertFalse(name in response.content.decode())

    def test_malformed_structures_give_empty_tables(self):
        for label in ('integer stimulus sample', 'integer in leaderboard keys', 'leaderboard keys integer',
                      'models list integer', 'markup in comparison data', 'not an object'):
            data = copy.deepcopy(self.data)
            INVALID_CHANGES[label](data)
            with self.subTest(label):
                self.assert_empty_tables(self.get_with_file(data))

    def test_invalid_json_gives_empty_tables(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'competition2022.json'
        path.write_text('{"format": 1,', encoding='utf-8')
        with patch.object(competition2022, 'DATA_FILE', path), \
                self.assertLogs('benchmarks.views.competition2022', level='ERROR'):
            response = self.client.get('/competition2022/')
        self.assert_empty_tables(response)

    def test_deep_nesting_in_the_file_gives_empty_tables(self):
        # json.load of the file itself
        depth = 100000
        self.assert_empty_tables(self.get_with_text('[' * depth + '0' + ']' * depth))

    def test_deep_nesting_in_comparison_data_gives_empty_tables(self):
        # json.loads of the comparison_data text during validation
        depth = 100000
        data = copy.deepcopy(self.data)
        data['comparison_data'] = '[' * depth + ']' * depth
        self.assert_empty_tables(self.get_with_file(data))
