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
