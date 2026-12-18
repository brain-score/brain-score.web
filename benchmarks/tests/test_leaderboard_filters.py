from django.template.loader import render_to_string
from django.test import SimpleTestCase


class TestSpeciesFilterFlag(SimpleTestCase):
    def render(self, show):
        return render_to_string('benchmarks/leaderboard/ag-grid-leaderboard-content.html',
                                {'domain': 'vision', 'show_species_filter': show})

    def test_species_filter_hidden_by_default(self):
        self.assertNotIn('id="speciesFilter"', self.render(False))

    def test_species_filter_shown_when_enabled(self):
        self.assertIn('id="speciesFilter"', self.render(True))


class TestChampionViewFlags(SimpleTestCase):
    """The champion mark needs to know whether the grid ranks the public leaderboard."""

    def render(self, context):
        return render_to_string('benchmarks/leaderboard/ag-grid-leaderboard-content.html',
                                {'domain': 'vision', **context})

    def test_public_leaderboard_flags(self):
        html = self.render({'is_profile_view': False, 'include_public': True})
        self.assertIn('is_profile_view: false,', html)
        self.assertIn('include_public: true', html)

    def test_profile_view_without_public_models_flags(self):
        html = self.render({'is_profile_view': True, 'include_public': False})
        self.assertIn('is_profile_view: true,', html)
        self.assertIn('include_public: false', html)

    def test_missing_flags_render_as_false(self):
        html = self.render({})
        self.assertIn('is_profile_view: false,', html)
        self.assertIn('include_public: false', html)
