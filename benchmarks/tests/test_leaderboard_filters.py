import json
import re
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache, caches
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from benchmarks.models import Model, User


class TestSpeciesFilterFlag(SimpleTestCase):
    def render(self, show):
        return render_to_string('benchmarks/leaderboard/ag-grid-leaderboard-content.html',
                                {'domain': 'vision', 'show_species_filter': show})

    def test_species_filter_hidden_by_default(self):
        self.assertNotIn('id="speciesFilter"', self.render(False))

    def test_species_filter_shown_when_enabled(self):
        self.assertIn('id="speciesFilter"', self.render(True))


class TestChampionViewFlags(SimpleTestCase):
    """The champion mark is hidden in the profile view; the page tells the grid which view it is."""

    def render(self, context):
        return render_to_string('benchmarks/leaderboard/ag-grid-leaderboard-content.html',
                                {'domain': 'vision', **context})

    def test_public_leaderboard_flag(self):
        self.assertIn('is_profile_view: false\n', self.render({'is_profile_view': False}))

    def test_profile_view_flag(self):
        self.assertIn('is_profile_view: true\n', self.render({'is_profile_view': True}))

    def test_missing_flag_renders_as_false(self):
        self.assertIn('is_profile_view: false\n', self.render({}))


@override_settings(ROOT_URLCONF='benchmarks.urls')
class TestLeaderboardSubmitterNames(TestCase):
    """No leaderboard row carries a submitter name in the form of an email address, and the
    account email never reaches the response. The view's context source is replaced by fake
    materialized-view rows; the group lookup still reads the private test database."""

    EMAIL = 'ada.lab@mail.example.invalid'
    CASES = {
        'address': 'someone@other.example.invalid',
        'fullwidth': 'someone\uFF20other.example.invalid',
        'invisible_tag': 'someone\U000E0040other.example.invalid',
        'zero_width': 'someone \u200b@\u200b other.example.invalid',
        'account_email': 'ADA.LAB@MAIL.EXAMPLE.INVALID',
        'account_domain': 'mail.example.invalid',
        'ordinary': 'Ada Lab',
        'anonymous': 'Anonymous User',
    }
    # Values as the feature branch sends them (the stored display_name); the rest give None.
    KEPT = {'model-ordinary': 'Ada Lab', 'model-anonymous': 'Anonymous User'}

    def setUp(self):
        cache.clear()
        try:
            caches['redis'].clear()
        except Exception:
            pass

    def fake_rows(self, ids):
        return [SimpleNamespace(
            model_id=model_id, rank=rank, name=f'model-{case}', public=True, scores=[],
            timestamp=None, model_meta=None, user={'id': 1},
            submitter={'id': 1, 'email': self.EMAIL, 'display_name': shown})
            for rank, (model_id, (case, shown)) in enumerate(zip(ids, self.CASES.items()), 1)]

    def fetch(self, ids):
        context = {'models': self.fake_rows(ids), 'benchmarks': [], 'domain': 'vision'}
        with patch('benchmarks.views.leaderboard.get_context', return_value=context):
            response = self.client.get(reverse('vision-leaderboard-content'))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def row_data(self, html):
        blob = re.search(r'<script type="application/json" id="ld-row-data">(.*?)</script>', html, re.S)
        self.assertIsNotNone(blob, 'row_data not found in the page')
        return {row['model']['name']: row['model']['submitter'] for row in json.loads(blob.group(1))}

    def check(self, ids):
        html = self.fetch(ids)
        names = self.row_data(html)
        expected = {f'model-{case}': None for case in self.CASES}
        expected.update(self.KEPT)
        self.assertEqual(names, expected)
        lowered = html.lower()
        self.assertNotIn(self.EMAIL, lowered)
        self.assertNotIn('other.example.invalid', lowered)

    def test_empty_database(self):
        self.check(range(990101, 990101 + len(self.CASES)))

    def test_populated_database(self):
        owner = User.objects.create(email=self.EMAIL, display_name='Ada Lab')
        ids = [Model.objects.create(name=f'LbName{n}', owner=owner, public=True, domain='vision').id
               for n in range(len(self.CASES))]
        self.check(ids)
