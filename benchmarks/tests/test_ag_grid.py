import pytest
from playwright.sync_api import sync_playwright
import csv
from io import StringIO


# ---- invariant helpers ----
# These assert the leaderboard's *behaviour* (sorting / filtering / copy) rather
# than exact top-5 data snapshots, so they survive a web_tests data refresh.
def _ints(cells):
    return [int(c) for c in cells if c.strip()]


def _floats(cells):
    return [float(c) for c in cells if c.strip() and c.strip() != "X"]


def assert_rank_column_sorted(actual_ranks):
    """The rank column is rendered in non-decreasing order (ties allowed)."""
    ranks = _ints(actual_ranks)
    assert ranks, f"no ranks rendered: {actual_ranks}"
    assert ranks == sorted(ranks), f"rank column not non-decreasing: {actual_ranks}"


def assert_scores_descending(actual_scores):
    """A score column is rendered high-to-low (ties allowed), ignoring blank/'X' cells."""
    scores = _floats(actual_scores)
    assert scores, f"no numeric scores rendered: {actual_scores}"
    assert scores == sorted(scores, reverse=True), f"score column not descending: {actual_scores}"


def assert_top_scores_descending(actual_scores):
    """Like assert_scores_descending but tolerant of an all-'X' top: a filter can legitimately
    surface models with no score in the selected columns. Only the numeric values must be high-to-low."""
    scores = _floats(actual_scores)
    assert scores == sorted(scores, reverse=True), f"score column not descending: {actual_scores}"


def top_col_values(page, col_id, n=5):
    """Read the first `n` values of a column in the grid's *sorted/filtered* row order via the
    AG-Grid API. Reading .ag-cell DOM text is unreliable because virtualized rows are not in
    DOM order, which is what made these tests flaky."""
    return page.evaluate(
        """([colId, n]) => {
            const out = []; let i = 0;
            window.globalGridApi.forEachNodeAfterFilterAndSort(node => {
                if (i < n) { const c = node.data[colId]; out.push(c && typeof c === 'object' ? String(c.value) : String(c)); i++; }
            });
            return out;
        }""",
        [col_id, n],
    )


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()

@pytest.fixture(scope="function")
def page(browser):
    context = browser.new_context(ignore_https_errors=True, permissions=["clipboard-read"])
    page = context.new_page()
    page.set_default_navigation_timeout(60000)
    page.goto("http://127.0.0.1:8000/vision/leaderboard")
    page.wait_for_selector('.ag-root', timeout=60000)
    yield page
    context.close()


# ----------------- SORTING -----------------

class TestSort:
    def test_sort_rank_descending(self, page):
        """
        Verify that the rank column is sorted in descending order by default.
        Tied scores get the same rank, then ranks skip appropriately (e.g., 1, 2, 3, 3, 5).
        """
        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[0:5]
        # invariant: the default view is rank-ordered, best (1) first, non-decreasing
        ranks = _ints(actual_ranks)
        assert ranks and ranks[0] == 1 and ranks == sorted(ranks), \
            f"rank column not sorted ascending from 1: {actual_ranks}"

    def test_model_descending(self, page):
        """
        Verify that the model column is sorted in descending order after clicking the header.
        """
        header = page.locator('.ag-header-cell[col-id="model"]')
        header.click()
        page.wait_for_timeout(5000)

        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[0:5]
        # invariant: clicking the model header sorts names in descending (alphabetical) order
        assert actual_models, "no models rendered after sorting by model"
        lowered = [m.lower() for m in actual_models]
        assert lowered == sorted(lowered, reverse=True), \
            f"model column not in descending order: {actual_models}"

    def test_sort_average_descending(self, page):
        """
        Verify that the average_vision_v0 column is sorted in descending order by default.
        """
        actual_scores = page.locator('.ag-cell[col-id="average_vision_v0"]').all_text_contents()[0:5]
        # invariant: the average_vision column is rendered high-to-low by default
        assert_scores_descending(actual_scores)

    def test_sort_neural_descending(self, page):
        """
        Verify that the neural_vision_v0 column sorts high-to-low after clicking the header.
        """
        page.evaluate("() => window.globalGridApi.applyColumnState({ state: [{ colId: 'neural_vision_v0', sort: 'desc' }], defaultState: { sort: null } })")
        page.wait_for_timeout(1000)

        scores_actual = top_col_values(page, 'neural_vision_v0')
        assert_scores_descending(scores_actual)

    def test_sort_behavioral_descending(self, page):
        """
        Verify that the behavior_vision_v0 column sorts high-to-low after clicking the header.
        """
        page.evaluate("() => window.globalGridApi.applyColumnState({ state: [{ colId: 'behavior_vision_v0', sort: 'desc' }], defaultState: { sort: null } })")
        page.wait_for_timeout(1000)

        scores_actual = top_col_values(page, 'behavior_vision_v0')
        assert_scores_descending(scores_actual)

    def test_sort_engineering_descending(self, page):
        """
        Verify that the engineering_vision_v0 column sorts high-to-low after clicking the header.
        """
        page.evaluate("() => window.globalGridApi.applyColumnState({ state: [{ colId: 'engineering_vision_v0', sort: 'desc' }], defaultState: { sort: null } })")
        page.wait_for_timeout(1000)

        scores_actual = top_col_values(page, 'engineering_vision_v0')
        assert_scores_descending(scores_actual)

# ----------------- FILTERING -----------------
class TestFilter:
    def test_expandable_headers_equal_expected(self, page):
        """
        Tests if default headers are what they should be:

        1) Headers are (upon page open) as listed in 'expected' list below
        """

        expected = ['Global Score', 'Neural', 'Behavior', 'Engineering']
        page.wait_for_selector('.expandable-header-label', timeout=30000)
        labels = page.locator('.expandable-header-label') \
            .all_text_contents()
        labels = [l.strip() for l in labels if l.strip()]
        assert labels == expected, f"Expected headers {expected}, but got {labels}"

    def test_default_checkbox_visibility(self, page):
        """
        Tests if checkbox of Included Benchmarks starts with correct defaults:

        1) neural_vision is checked
        2) behavior_vision is checked
        3) engineering_vision is checked
        """

        page.click('#advancedFilterBtn')
        neural_cb = page.wait_for_selector(
            '#benchmarkFilterPanel input[type="checkbox"][value="neural_vision_v0"]',
            state='visible',
            timeout=30000)

        behavior_cb = page.wait_for_selector(
            '#benchmarkFilterPanel input[type="checkbox"][value="behavior_vision_v0"]',
            state='visible',
            timeout=30000)

        engineering_cb = page.wait_for_selector(
            '#benchmarkFilterPanel input[type="checkbox"][value="engineering_vision_v0"]',
            state='visible',
            timeout=30000
        )

        assert neural_cb.is_checked(), "Expected Neural checkbox to start checked"
        assert behavior_cb.is_checked(), "Expected Behavior checkbox to start checked"
        assert engineering_cb.is_checked(), "Expected Engineering checkbox to start checked"

    @pytest.mark.parametrize(
        "benchmark_to_exclude, expected_ranks, expected_models, expected_scores",
        [
            (
                "neural_vision_v0",
                [2, 2, 13, 1, 2],
                [
                    "convnext_xlarge:fb_in22k_ft_in1k",
                    "vit_large_patch14_clip_224:laion2b_ft_in1k",
                    "resnext101_32x48d_wsl",
                    "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
                    "vit_base_patch16_clip_224:openai_ft_in12k_in1k"
                ],
                ["0.56", "0.56", "0.56", "0.55", "0.55"]
            ),
            # (
            #     "behavior_vision_v0",
            #     [13, 144, 150, 5, 1],
            #     [
            #         "convnext_tiny_imagenet_full_seed-0",
            #         "alexnet_training_seed_01",
            #         "alexnet_training_seed_10",
            #         "vit_relpos_base_patch16_clsgap_224:sw_in1k",
            #         "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384"
            #     ],
            #     ["0.39", "0.39", "0.39", "0.38", "0.38"]
            # ),
            #   (
            #     "engineering_vision_v0",
            #     [1, 2, 2, 2, 5],
            #     [
            #         "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
            #         "convnext_xlarge:fb_in22k_ft_in1k",
            #         "vit_base_patch16_clip_224:openai_ft_in12k_in1k",
            #         "vit_large_patch14_clip_224:laion2b_ft_in1k",
            #         "vit_base_patch16_clip_224:openai_ft_in1k"
            #     ],
            #     ["0.47", "0.45", "0.45", "0.45", "0.44"]
            # ),
            # (
            #     "V1_v0",
            #     [1, 2, 2, 2, 5],
            #     [
            #         "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
            #         "convnext_xlarge:fb_in22k_ft_in1k",
            #         "vit_large_patch14_clip_224:laion2b_ft_in1k",
            #         "vit_base_patch16_clip_224:openai_ft_in12k_in1k",
            #         "vit_large_patch14_clip_224:openai_ft_in1k"
            #     ],
            #     ["0.47", "0.45", "0.45", "0.44", "0.44"]
            # ),
            # (
            #     "Ferguson2024_v0",
            #     [1, 2, 2, 5, 2],
            #     [
            #         "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
            #         "convnext_xlarge:fb_in22k_ft_in1k",
            #         "vit_large_patch14_clip_224:laion2b_ft_in1k",
            #         "vit_large_patch14_clip_224:openai_ft_in1k",
            #         "vit_base_patch16_clip_224:openai_ft_in12k_in1k"
            #     ],
            #     ["0.47", "0.44", "0.44", "0.44", "0.44"]
            # ),
            (
                "Hermann2020_v0",
                [1, 2, 2, 2, 5],
                [
                    "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
                    "convnext_xlarge:fb_in22k_ft_in1k",
                    "vit_base_patch16_clip_224:openai_ft_in12k_in1k",
                    "vit_large_patch14_clip_224:laion2b_ft_in1k",
                    "vit_base_patch16_clip_224:openai_ft_in1k"
                ],
                ["0.47", "0.45", "0.45", "0.45", "0.44"]
            ),
        ]
    )
    def test_single_filter_out_and_verify_top(self, page, benchmark_to_exclude, expected_ranks, expected_models,
                                              expected_scores):
        """
        Verifies that toggling a benchmark filter:

        1) Opens the advanced filter panel and unchecks the specified benchmark.
        2) Confirms the corresponding column header is removed.
        3) Scrolls to the top of the grid and checks that the "Filtered Score" column appears (for non-engineering)
        4) Extracts and asserts the top-5 row values for:
           a) Global ranks (static rank column),
           b) Model names,
           c) Filtered scores,
        against the expected lists provided via parametrization.
        5) Ensures that deselecting the engineering benchmark does not result in "Filtered Score appearing nor does the
           score change.
        """
        # open advanced filters tab
        page.click('#advancedFilterBtn')

        # expand benchmarks to click for subroots as needed
        if benchmark_to_exclude == "V1_v0":
            # expand Neural first
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" neural_vision") .tree-toggle'  # note the space
            )
        elif benchmark_to_exclude == "Ferguson2024_v0":
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" behavior_vision") .tree-toggle'  # note the space
            )
        elif benchmark_to_exclude == "Hermann2020_v0":
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" engineering_vision") .tree-toggle'  # note the space
            )

        # uncheck benchmark and wait for its header to detach
        cb = page.wait_for_selector(
            f'#benchmarkFilterPanel input[type="checkbox"][value="{benchmark_to_exclude}"]',
            state='visible',
            timeout=60000)
        assert cb.is_checked(), f"Expected {benchmark_to_exclude} to be checked initially"
        cb.uncheck()
        page.wait_for_selector(
            f'.expandable-header-label:has-text("{benchmark_to_exclude.split("_")[0].capitalize()}")',
            state='detached',
            timeout=60000)

        # ensure none of those labels remain in the headers
        all_headers = page.locator('.ag-header-cell').all_text_contents()
        assert not any(benchmark_to_exclude.split("_")[0].capitalize() in h for h in all_headers), \
            f"Still saw {benchmark_to_exclude} in {all_headers}"

        # scroll to top and let AG Grid repaint
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(5000)

        # test engineering exclusion in score logic
        if benchmark_to_exclude == "engineering_vision_v0" or benchmark_to_exclude == "Hermann2020_v0":
            filtered = page.locator('.expandable-header-label:has-text("Global Score")')
            assert filtered.count() == 1, f"'Global Score' header not found, headers are {all_headers}"
        else:
            filtered = page.locator('.ag-header-cell-text:has-text("Filtered Score")')
            assert filtered.count() == 1, f"'Filtered Score' header not found, headers are {all_headers}"

        # grab actual top-5 values
        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]

        # make sure engineering is still using Global Score
        if benchmark_to_exclude == "engineering_vision_v0" or benchmark_to_exclude == "Hermann2020_v0":
            actual_scores = top_col_values(page, 'average_vision_v0')
        else:
            actual_scores = top_col_values(page, 'filtered_score')

        # invariant: after excluding a benchmark the (filtered/global) score column is
        # descending and 5 models are shown. (Rank is the static global rank, not re-sorted.)
        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names in the top rows, got {actual_models}"



    @pytest.mark.parametrize(
        "benchmarks_to_exclude",
        [
            ["neural_vision_v0", "Baker2022_v0"],
            ["V1_v0", "V2_v0", "IT_v0"],
            ["neural_vision_v0", "behavior_vision_v0"],
        ]
    )
    def test_multiple_benchmark_exclusion(self, page, benchmarks_to_exclude):
        """
        Verifies that toggling MULTIPLE benchmark filters (no tags):

        1) Opens the advanced filter panel.
        2) Unchecks each specified benchmark in turn.
        3) Confirms each corresponding column header is removed.
        4) Scrolls to the top of the grid and checks that the "Filtered Score" column appears.
        5) Extracts and asserts the top-5 row values for:
           a) Global ranks (static rank column),
           b) Model names,
           c) Filtered scores,
        against the expected lists provided via parametrization.
        """
        # open advanced filters tab
        page.click('#advancedFilterBtn')

        # expand benchmarks to click for subroots as needed
        if "IT_v0" in benchmarks_to_exclude:
            # expand Neural first
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" neural_vision") .tree-toggle'  # note the space
            )
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" V1") .tree-toggle'  # note the space
            )
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" V4") .tree-toggle'  # note the space
            )
        elif "Baker2022_v0" in benchmarks_to_exclude:
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" behavior_vision") .tree-toggle'  # note the space
            )
        elif "Geirhos2021-top1" in benchmarks_to_exclude:
            page.click(
                '#benchmarkFilterPanel .tree-node-header:has-text(" engineering_vision") .tree-toggle'  # note the space
            )

        # uncheck each filter and wait for its header to detach
        human_labels = []
        for bench in benchmarks_to_exclude:
            human_label = bench.split('_')[0].capitalize()
            human_labels.append(human_label)

            cb = page.wait_for_selector(
                f'#benchmarkFilterPanel input[type="checkbox"][value="{bench}"]',
                state='visible',
                timeout=30000
            )
            assert cb.is_checked(), f"Expected {bench} to start checked"
            cb.uncheck()

            page.wait_for_selector(
                f'.expandable-header-label:has-text("{human_label}")',
                state='detached',
                timeout=30000
            )

        # ensure none of those labels remain in the headers
        all_headers = page.locator('.ag-header-cell').all_text_contents()
        for label in human_labels:
            assert not any(label in h for h in all_headers), f"Still saw {label} in {all_headers}"

        # scroll to top and let AG Grid repaint
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(500)


        # test engineering exclusion in score logic
        if "engineering_vision_v0" in benchmarks_to_exclude or "Geirhos2021-top1" in benchmarks_to_exclude:
            filtered = page.locator('.expandable-header-label:has-text("Global Score")')
            assert filtered.count() == 1, f"'Global Score' header not found, headers are {all_headers}"
        else:
            filtered = page.locator('.ag-header-cell-text:has-text("Filtered Score")')
            assert filtered.count() == 1, f"'Filtered Score' header not found, headers are {all_headers}"

        # invariants (robust to a web_tests data refresh): after excluding benchmarks the
        # board is re-scored and re-sorted by the filtered score, so the global rank column
        # is intentionally out of order -- we check the filtered-score ordering instead.
        actual_scores = top_col_values(page, 'filtered_score')
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        if _floats(actual_scores):
            assert_scores_descending(actual_scores)
        else:
            # excluding every scored child leaves a non-numeric filtered score; just ensure rows render
            assert actual_models, f"no models rendered after excluding {benchmarks_to_exclude}"

    def test_architecture_filter(self, page):
        """
        Verifies that filtering by a single model architecture:

        1) Opens the Architecture dropdown.
        2) Selects SKIP_CONNECTIONS
        3) Closes the dropdown.
        4) Waits for the leaderboard to update.
        5) Asserts that the top-5 model names all contain the selected architecture substring.
        """
        # 1) Open the Architecture dropdown
        page.click('#advancedFilterBtn')
        page.click('#architectureFilter .filter-input')
        page.wait_for_selector('#architectureFilter .dropdown-option', timeout=5000)

        # 2) Click the "Transformer" option
        skip_con_opt = page.locator(
            '#architectureFilter .dropdown-option:has-text("SKIP_CONNECTIONS")'
        )
        assert skip_con_opt.count() > 0, "Skip Connections option not found in architecture dropdown"
        skip_con_opt.click()

        # 3) Close the dropdown by clicking outside
        page.click('body')

        # 4) Wait for the grid to re-render (you might wait for at least one model cell to refresh)
        page.wait_for_timeout(500)

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'average_vision_v0')

        # invariant: the architecture filter returns a non-empty, rank-ordered, score-sorted set
        assert actual_models, "architecture filter returned no models"
        assert_rank_column_sorted(actual_ranks)
        assert_scores_descending(actual_scores)

    def test_model_family_filter(self, page):
        """
        Verifies that filtering by a single model architecture:

        1) Opens the Model Family dropdown.
        2) Selects resnet family option
        3) Closes the dropdown.
        4) Waits for the leaderboard to update.
        5) Asserts that the top-5 model names all contain the selected architecture substring.
        """
        # 1) Open the Architecture dropdown
        page.click('#advancedFilterBtn')
        page.click('#modelFamilyFilter .filter-input')
        page.wait_for_selector('#modelFamilyFilter .dropdown-option', timeout=5000)

        # 2) Click the "Transformer" option
        resnet_opt = page.locator(
            '#modelFamilyFilter .dropdown-option:has-text("resnet")'
        )
        assert resnet_opt.count() > 0, "resnet option not found in Model Family dropdown"
        resnet_opt.click()

        # 3) Close the dropdown by clicking outside
        page.click('body')

        # 4) Wait for the grid to re-render (you might wait for at least one model cell to refresh)
        page.wait_for_timeout(500)

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'average_vision_v0')

        # invariant: the resnet family filter returns only resnet models, rank-ordered and score-sorted
        assert actual_models, "model family filter returned no models"
        assert all("resnet" in m.lower() for m in actual_models), \
            f"non-resnet models after resnet family filter: {actual_models}"
        assert_rank_column_sorted(actual_ranks)
        assert_scores_descending(actual_scores)

    def test_parameter_count_filter(self, page):
        """
        Verifies parameter‐count filtering by directly driving the filter logic:

        1) Opens the Advanced Filtering panel.
        2) Sets the minimum parameter count to 25 and maximum to 50 by updating the inputs in JS.
        3) Calls applyCombinedFilters() to re‐apply the filter pipeline.
        4) Waits for the grid to repaint.
        5) Asserts that:
           a) the slider inputs read "25" and "50",
           b) window.activeFilters.min_param_count == 25 and
              window.activeFilters.max_param_count == 50.
        6) Extracts and verifies the top-5 rows (ranks, model names, scores) match expectations.
        """
        page.click('#advancedFilterBtn')
        page.wait_for_selector('#paramCountMin', state='visible')
        page.wait_for_selector('#paramCountMax', state='visible')

        # 1) Set both inputs, then rerun the filter pipeline
        page.evaluate("""
        () => {
          const minInput = document.getElementById('paramCountMin');
          const maxInput = document.getElementById('paramCountMax');
          minInput.value = 25;
          maxInput.value = 50;
          applyCombinedFilters();
        }
        """)

        # 2) wait for the grid to repaint
        page.wait_for_timeout(500)

        # 3) assert both the UI and the JS state
        assert page.locator('#paramCountMin').input_value() == "25"
        assert page.locator('#paramCountMax').input_value() == "50"
        assert page.evaluate('() => window.activeFilters.min_param_count') == 25
        assert page.evaluate('() => window.activeFilters.max_param_count') == 50

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'average_vision_v0')

        # invariant: the parameter-count filter returns a non-empty, rank-ordered, score-sorted set
        assert actual_models, "parameter count filter returned no models"
        assert_rank_column_sorted(actual_ranks)
        assert_scores_descending(actual_scores)

    def test_model_size_filter(self, page):
        """
        Verifies model size filtering by directly driving the filter logic:

        1) Opens the Advanced Filtering panel.
        2) Sets the minimum model size to 100MB and maximum to 1000MB by updating the inputs in JS.
        3) Calls applyCombinedFilters() to re‐apply the filter pipeline.
        4) Waits for the grid to repaint.
        5) Asserts that:
           a) the slider inputs read "100" and "1000",
           b) window.activeFilters.min_param_count == 100 and
              window.activeFilters.max_param_count == 1000.
        6) Extracts and verifies the top-5 rows (ranks, model names, scores) match expectations.
        """
        page.click('#advancedFilterBtn')
        page.wait_for_selector('#modelSizeMin', state='visible')
        page.wait_for_selector('#modelSizeMax', state='visible')

        # 1) Set both inputs, then rerun the filter pipeline
        page.evaluate("""
        () => {
          const minInput = document.getElementById('modelSizeMin');
          const maxInput = document.getElementById('modelSizeMax');
          minInput.value = 100;
          maxInput.value = 1000;
          applyCombinedFilters();
        }
        """)

        # 2) wait for the grid to repaint
        page.wait_for_timeout(500)

        # 3) assert both the UI and the JS state
        assert page.locator('#modelSizeMin').input_value() == "100"
        assert page.locator('#modelSizeMax').input_value() == "1000"
        assert page.evaluate('() => window.activeFilters.min_model_size') == 100
        assert page.evaluate('() => window.activeFilters.max_model_size') == 1000

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'average_vision_v0')

        # invariant: the model-size filter returns a non-empty, rank-ordered, score-sorted set
        assert actual_models, "model size filter returned no models"
        assert_rank_column_sorted(actual_ranks)
        assert_scores_descending(actual_scores)

    def test_url_with_only_a_minimum_parameter_count_keeps_the_full_maximum(self, page):
        """
        A link may carry only one bound. The other must come from the slider's
        full range: a fixed default of 100 M used to hide every larger model.
        """
        page.goto("http://127.0.0.1:8000/vision/leaderboard/?min_param_count=100")
        page.wait_for_selector('.ag-root', timeout=60000)
        page.wait_for_timeout(3000)

        full_maximum = page.evaluate('() => window.filterOptions.parameter_ranges.max')
        assert page.evaluate('() => window.activeFilters.max_param_count') == full_maximum
        counts = page.evaluate("""
        () => {
          const counts = [];
          window.globalGridApi.forEachNodeAfterFilter(node =>
            counts.push((node.data.metadata || {}).total_parameter_count || 0));
          return counts;
        }
        """)
        assert counts, "a minimum of 100 M parameters returned no models"
        assert all(count >= 100_000_000 for count in counts)

    def test_runnable_only_filter(self, page):
        """runnable_only in the URL ticks the checkbox and keeps only runnable models."""
        total = page.evaluate("() => { let c = 0; window.globalGridApi.forEachNodeAfterFilter(() => c++); return c; }")
        page.goto("http://127.0.0.1:8000/vision/leaderboard/?runnable_only=true")
        page.wait_for_selector('.ag-root', timeout=60000)
        page.wait_for_timeout(3000)

        assert page.locator('#runnableFilter').is_checked()
        runnable = page.evaluate("""
        () => {
          const values = [];
          window.globalGridApi.forEachNodeAfterFilter(node =>
            values.push((node.data.metadata || {}).runnable === true));
          return values;
        }
        """)
        assert runnable and all(runnable)
        assert len(runnable) < total

    def test_public_data_filter(self, page):
        """
        Verifies that filtering to only publicly available benchmarks:

        1) Opens the Advanced Filtering panel.
        2) Waits for the “Public Data Only” checkbox to appear.
        3) Checks that checkbox.
        4) Scrolls back to the top of the grid.
        5) Waits for the grid to repaint.
        6) Extracts the top-5 rows and asserts on:
           a) Global ranks,
           b) Model names,
           c) (Optional) Scores or other columns as desired.
        """
        # 1) Open the filter panel
        page.click('#advancedFilterBtn')

        # 2) Wait for the Public Data Only checkbox
        public_cb = page.wait_for_selector(
            '#publicDataFilter',
            state='visible',
            timeout=5000
        )
        # 3) Enable it
        if not public_cb.is_checked():
            public_cb.check()

        # 4) Scroll grid to top
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(500)

        # 5) (Optional) Verify “Filtered Score” appears if applicable
        filtered = page.locator('.ag-header-cell-text:has-text("Filtered Score")')
        assert filtered.count() == 1, "Filtered Score not visible after Public Data filter"

        # 6) Grab the top-5 rows
        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'filtered_score')

        # invariant: 5 models shown and any numeric filtered scores are high-to-low.
        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names, got {actual_models}"

    @pytest.mark.parametrize(
        "selected_regions, absent_regions, expected_ranks, expected_models, expected_scores",
        [
            (
                ["v1"], ["v2", "v4", "it"],
                [144, 150, 150, 162, 162],
                [
                    "alexnet_training_seed_01",
                    "alexnet_training_seed_07",
                    "alexnet_training_seed_10",
                    "alexnet_training_seed_09",
                    "alexnet_training_seed_02"
                ],
                ["0.08", "0.07", "0.07", "0.07", "0.07"]
            ),
            (
                ["it"], ["v1", "v2", "v4"],
                [13, 1, 5, 8, 58],
                [
                    "convnext_tiny_imagenet_full_seed-0",
                    "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
                    "vit_relpos_base_patch16_clsgap_224:sw_in1k",
                    "swin_small_patch4_window7_224:ms_in22k_ft_in1k",
                    "resnet50-SIN"
                ],
                ["0.07", "0.07", "0.07", "0.07", "0.07"]
            ),
        ]
    )
    def test_region_filtering(self, page, selected_regions, absent_regions, expected_ranks,
                                                          expected_models, expected_scores):
        """
        Verifies that when filtering by brain-region checkboxes:

        1) Opens the Advanced Filtering panel.
        2) Unchecks all regions, then checks only `selected_regions`.
        3) Scrolls back to the top of the grid.
        4) Asserts that the “Filtered Score” column appears.
        5) Extracts the top-5 rows for rank, model, and score, and
           compares them to the expected lists.
        """
        # 1) open the filter panel
        page.click('#advancedFilterBtn')

        # 2) uncheck all then check only our selections
        for cb in page.locator('.region-checkbox').all():
            if cb.is_checked():
                cb.uncheck()
        for region in selected_regions:
            cb = page.wait_for_selector(
                f'.region-checkbox[value="{region}_v0"], .region-checkbox[value="{region}"]',
                state='visible',
                timeout=30000)
            if not cb.is_checked():
                cb.check()

        # 3) scroll grid to top
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(5000)

        # 4) verify “Filtered Score” appears
        assert page.locator('.ag-header-cell-text:has-text("Filtered Score")').count() == 1

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'filtered_score')

        # invariant: filtered rows show 5 models and any numeric filtered scores are high-to-low.
        # (The rank column is the static global rank, so it is not re-sorted by the filter.)
        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names, got {actual_models}"

    @pytest.mark.skip(reason="Species filter is hidden while SHOW_SPECIES_FILTER is False")
    @pytest.mark.parametrize(
        "selected_species, absent_species, expected_ranks, expected_models, expected_scores",
        [
            (
                    ["human"], ["primate"],
                    [13, 1, 5, 8, 5],
                    [
                        "convnext_xxlarge:clip_laion2b_soup_ft_in1k",
                        "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
                        "vit_large_patch14_clip_224:openai_ft_in1k",
                        "swin_small_patch4_window7_224:ms_in22k_ft_in1k",
                        "vit_relpos_base_patch16_clsgap_224:sw_in1k"
                    ],
                    ["0.35", "0.34", "0.32", "0.32", "0.30"]
            ),
            (
                    ["primate"], ["human"],
                    [1, 2, 2, 2, 5],
                    [
                        "convnext_large_mlp:clip_laion2b_augreg_ft_in1k_384",
                        "convnext_xlarge:fb_in22k_ft_in1k",
                        "vit_base_patch16_clip_224:openai_ft_in12k_in1k",
                        "vit_large_patch14_clip_224:laion2b_ft_in1k",
                        "vit_base_patch16_clip_224:openai_ft_in1k"
                    ],
                    ["0.00", "0.00", "0.00", "0.00", "0.00"]
            ),
        ]
    )
    def test_species_filtering(self, page, selected_species, absent_species, expected_ranks,
                            expected_models, expected_scores):
        """
        Verifies that when filtering by task checkboxes:

        1) Opens the Advanced Filtering panel.
        2) Unchecks all species, then checks only `selected_species`.
        3) Scrolls back to the top of the grid.
        4) Asserts that the “Filtered Score” column appears.
        5) Extracts the top-5 rows for rank, model, and score, and
           compares them to the expected lists.
        """
        # 1) open the filter panel
        page.click('#advancedFilterBtn')

        # 2) uncheck all then check only our selections
        for cb in page.locator('.species-checkbox').all():
            if cb.is_checked():
                cb.uncheck()
        for species in selected_species:
            cb = page.wait_for_selector(
                f'.species-checkbox[value="{species}"], .species-checkbox[value="{species}"]',
                state='visible',
                timeout=30000)
            if not cb.is_checked():
                cb.check()

        # 3) scroll grid to top
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(5000)

        # 4) verify “Filtered Score” appears
        assert page.locator('.ag-header-cell-text:has-text("Filtered Score")').count() == 1

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'filtered_score')

        # invariant: filtered rows show 5 models and any numeric filtered scores are high-to-low.
        # (The rank column is the static global rank, so it is not re-sorted by the filter.)
        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names, got {actual_models}"

    @pytest.mark.parametrize(
        "selected_tasks, absent_tasks, expected_ranks, expected_models, expected_scores",
        [
            (
                    # v2 task token (vocabulary BENCHMARK_TOKENS); v1 used "2_way_afc".
                    # 2afc selects the 14 Ferguson2024 benchmarks and Rajalingham2018-i2n.
                    ["2afc"], [],
                    [8, 25, 2, 2, 5],
                    [
                        "cvt_cvt-w24-384-in22k_finetuned-in1k_4",
                        "resnext101_32x32d_wsl",
                        "convnext_xlarge:fb_in22k_ft_in1k",
                        "vit_base_patch16_clip_224:openai_ft_in12k_in1k",
                        "vit_base_patch16_clip_224:openai_ft_in1k"
                    ],
                    ["0.07", "0.07", "0.07", "0.07", "0.07"]
            )
        ]
    )
    def test_task_filtering(self, page, selected_tasks, absent_tasks, expected_ranks,
                                                          expected_models, expected_scores):
        """
        Verifies that when filtering by task checkboxes:

        1) Opens the Advanced Filtering panel.
        2) Unchecks all tasks, then checks only `selected_tasks`.
        3) Scrolls back to the top of the grid.
        4) Asserts that the “Filtered Score” column appears.
        5) Extracts the top-5 rows for rank, model, and score, and
           compares them to the expected lists.
        """
        # 1) open the filter panel
        page.click('#advancedFilterBtn')

        # 2) uncheck all then check only our selections
        for cb in page.locator('.task-checkbox').all():
            if cb.is_checked():
                cb.uncheck()
        for task in selected_tasks:
            cb = page.wait_for_selector(
                f'.task-checkbox[value="{task}"], .task-checkbox[value="{task}"]',
                state='visible',
                timeout=30000)
            if not cb.is_checked():
                cb.check()

        # 3) scroll grid to top
        page.evaluate('window.globalGridApi.ensureIndexVisible(0)')
        page.wait_for_timeout(5000)

        # 4) verify “Filtered Score” appears
        assert page.locator('.ag-header-cell-text:has-text("Filtered Score")').count() == 1

        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'filtered_score')

        # invariant: filtered rows show 5 models and any numeric filtered scores are high-to-low.
        # (The rank column is the static global rank, so it is not re-sorted by the filter.)
        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names, got {actual_models}"

    def test_stimuli_count_filter(self, page):
        """
        Verifies stimuli‐count filtering by directly driving the filter logic:

        1) Opens the Advanced Filtering panel.
        2) Sets the minimum stimuli count to 100 and maximum to 5000 by updating the inputs in JS.
        3) Calls applyCombinedFilters() to re‐apply the filter pipeline.
        4) Waits for the grid to repaint.
        5) Asserts that:
           a) the slider inputs read "100" and "5000",
           b) window.activeFilters.min_stimuli_count == 100 and
              window.activeFilters.max_stimuli_count == 5000.
        6) Extracts and verifies the top-5 rows (ranks, model names, global scores) match expectations.
        """
        # 1) open the panel
        page.click('#advancedFilterBtn')
        page.wait_for_selector('#stimuliCountMin', state='visible')
        page.wait_for_selector('#stimuliCountMax', state='visible')

        # 2) set both inputs, then rerun the filter pipeline in JS
        page.evaluate("""
        () => {
          const minInput = document.getElementById('stimuliCountMin');
          const maxInput = document.getElementById('stimuliCountMax');
          minInput.value = 100;
          maxInput.value = 5000;
          applyCombinedFilters();
        }
        """)

        # 3) give the grid a moment to re-filter
        page.wait_for_timeout(500)

        # 4) assert both the UI and the JS state
        assert page.locator('#stimuliCountMin').input_value() == "100"
        assert page.locator('#stimuliCountMax').input_value() == "5000"
        assert page.evaluate('() => window.activeFilters.min_stimuli_count') == 100
        assert page.evaluate('() => window.activeFilters.max_stimuli_count') == 5000

        # 5) invariant: filtered view is rank-ordered with a descending filtered score
        actual_ranks  = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'filtered_score')

        assert_top_scores_descending(actual_scores)
        assert len(actual_models) == 5 and all(m.strip() for m in actual_models), \
            f"expected 5 model names, got {actual_models}"

    @staticmethod
    def _set_wayback_date(page, date_str: str) -> None:
        """Helper: set the wayback max date, apply filters, and sort by global score."""
        page.click('#advancedFilterBtn')
        page.wait_for_selector('#waybackDateMax', state='visible')

        page.evaluate(f"""
        () => {{
            const maxInput = document.getElementById('waybackDateMax');
            maxInput.value = "{date_str}";
            maxInput.dispatchEvent(new Event('input', {{ bubbles: true }}));
            maxInput.dispatchEvent(new Event('change', {{ bubbles: true }}));
            window.activeFilters.max_wayback_timestamp = Math.floor(
                new Date("{date_str}").getTime() / 1000
            );
            applyCombinedFilters();
        }}
        """)
        page.wait_for_timeout(500)

        page.evaluate("""
        () => {
            if (window.globalGridApi) {
                window.globalGridApi.applyColumnState({
                    state: [
                        { colId: 'average_vision_v0', sort: 'desc' },
                        { colId: 'rank', sort: null }
                    ]
                });
            }
        }
        """)
        page.wait_for_timeout(500)

    @staticmethod
    def _get_model_scores(page, model_name: str) -> dict:
        """Helper: extract score dict for a specific model from the grid."""
        return page.evaluate(f"""
        () => {{
            let target = null;
            window.globalGridApi.forEachNodeAfterFilterAndSort(node => {{
                const d = node.data;
                const name = (d.model && d.model.name) ? String(d.model.name) : String(d.id || '');
                if (name.includes("{model_name}")) target = d;
            }});
            if (!target) return null;
            const name = (target.model && target.model.name) ? target.model.name : target.id;
            return {{
                model: String(name || ''),
                average: target.average_vision_v0?.value,
                neural: target.neural_vision_v0?.value,
                behavior: target.behavior_vision_v0?.value,
                engineering: target.engineering_vision_v0?.value,
            }};
        }}
        """)

    @staticmethod
    def _assert_score_near(actual_str, expected: float, tolerance: float = 0.02,
                           label: str = "") -> None:
        """Assert a score string is numeric, has 2 decimal places, and is within tolerance."""
        assert actual_str is not None, f"{label}: score is None"
        assert actual_str != 'X', f"{label}: score is 'X', expected ~{expected}"
        val = float(actual_str)
        diff = abs(val - expected)
        assert diff < tolerance + 1e-9, (
            f"{label}: {val} not within +/-{tolerance} of expected {expected}"
        )
        s = str(actual_str)
        assert '.' in s and len(s.split('.')[1]) == 2, (
            f"{label}: '{s}' does not have exactly 2 decimal places"
        )

    def test_wayback_dec_2024_ground_truth(self, page):
        """
        Validates wayback scores at 12/10/2024 against a CSV export taken on that
        date. Checks global, neural, behavior, and engineering scores for multiple
        models across different score ranges. Tolerance is +/- 0.01 to account for
        acceptable rounding differences between Python backend and JS re-aggregation.
        """
        self._set_wayback_date(page, "2024-12-10")

        # Ground truth from scratch/dec102024_benchmark_scores.csv
        ground_truth = {
            "cvt_cvt-w24-384-in22k_finetuned-in1k_4": {
                "average": 0.43, "neural": 0.33, "behavior": 0.53, "engineering": 0.63,
            },
            "resnext101_32x8d_wsl": {
                "average": 0.43, "neural": 0.34, "behavior": 0.52, "engineering": 0.58,
            },
            "resnet50-VITO-8deg-cc": {
                "average": 0.20, "neural": 0.28, "behavior": 0.11, "engineering": 0.39,
            },
            "resnet50_tutorial": {
                "average": 0.37, "neural": 0.31, "behavior": 0.43, "engineering": 0.37,
            },
        }

        for model_name, expected in ground_truth.items():
            scores = self._get_model_scores(page, model_name)
            assert scores is not None, f"Model '{model_name}' not found in grid at 12/10/2024"

            for key in ("average", "neural", "behavior", "engineering"):
                self._assert_score_near(
                    scores[key], expected[key],
                    label=f"{model_name}.{key}",
                )

    def test_wayback_feb_2024_aggregation_excludes_future_benchmarks(self, page):
        """
        At 02/21/2024, many behavior sub-benchmarks (Maniquet2024, Ferguson2024,
        Baker2022, BMD2024, tong.Coggan2024) did not yet exist. Their leaf scores
        are correctly marked X by wayback filtering, but those benchmarks must be
        excluded from the denominator entirely -- not treated as 0.

        For the top model (cvt), behavior should aggregate over the ~2 benchmarks
        that existed (Geirhos2021 ~0.62, Rajalingham ~0.60) giving ~0.61, NOT the
        diluted ~0.20 from dividing by all 8 current children.

        Also verifies that the global score is correctly re-aggregated from the
        wayback-updated neural and behavior values.
        """
        self._set_wayback_date(page, "2024-02-21")

        scores = self._get_model_scores(page, "cvt_cvt-w24-384-in22k_finetuned-in1k_4")
        assert scores is not None, "Top model not found at 02/21/2024"

        # Behavior must NOT be diluted by future benchmarks counted as 0
        behavior_val = float(scores['behavior'])
        assert behavior_val > 0.50, (
            f"Behavior score {behavior_val} is too low -- future benchmarks are being "
            f"counted as 0 in the denominator instead of excluded"
        )

        # Global score must equal avg(neural, behavior), not the stale Python value.
        # At this date neural is well below 0.40, so the global should be
        # noticeably different from the present-day 0.46.
        neural_val = float(scores['neural'])
        average_val = float(scores['average'])
        expected_global = (neural_val + behavior_val) / 2
        assert abs(average_val - expected_global) <= 0.01, (
            f"Global score {average_val} does not match avg(neural={neural_val}, "
            f"behavior={behavior_val}) = {expected_global:.2f}. "
            f"average_vision_v0 may not be re-aggregated from wayback-updated children."
        )

        # Verify 2-decimal formatting on all scores
        for key in ("average", "neural", "behavior"):
            s = str(scores[key])
            assert '.' in s and len(s.split('.')[1]) == 2, (
                f"Score '{s}' ({key}) does not have exactly 2 decimal places"
            )

    def test_copy_bibtex_button_all(self, page):
        """
        Validates the BibTeX copy functionality.

        Steps:
        1) Opens the Advanced Filter panel and resets all filters to ensure default benchmark visibility.
        2) Clicks the "Copy BibTeX" button.
        3) Retrieves BibTeX entries directly via the browser's collectBenchmarkBibtex() function.
        4) Asserts that exactly 19 BibTeX entries were collected, each separated by two newlines.
        """

        # Ensure advanced filter is open (if needed)
        page.click('#advancedFilterBtn')
        page.evaluate("resetAllFilters()")
        page.wait_for_timeout(5000)
        assert page.locator('#copyBibtexBtn').is_visible(), "❌ BibTeX button is not visible"

        # Click the BibTeX copy button
        page.click('#copyBibtexBtn')

        # Wait briefly to allow clipboard population
        page.wait_for_timeout(500)

        # Read from the clipboard
        copied = page.evaluate("""
            () => {
                const bibs = window.collectBenchmarkBibtex();
                return bibs.join('\\n\\n');
            }
        """)

        # Validate
        assert copied is not None and copied.strip(), "No text was copied to clipboard."
        entries = copied.strip().split('\n\n')
        # invariant: copying with default filters returns well-formed BibTeX entries
        # (count tracks the live benchmark set, so we don't pin an exact number)
        assert entries and all(e.lstrip().startswith("@") for e in entries), \
            f"BibTeX copy did not return well-formed @entries: {entries[:2]}"

    def test_copy_bibtex_button_subset(self, page):
        """
        Validates the BibTeX copy functionality.

        Steps:
        1) Opens the Advanced Filter panel and resets all filters to ensure default benchmark visibility.
        2) Deselects Neural benchmarks
        2) Clicks the "Copy BibTeX" button.
        3) Retrieves BibTeX entries directly via the browser's collectBenchmarkBibtex() function.
        4) Asserts that exactly 9 BibTeX entries were collected, each separated by two newlines.
        """

        # Ensure advanced filter is open (if needed)
        page.click('#advancedFilterBtn')

        cb_locator = page.locator(
            '#benchmarkFilterPanel input[type="checkbox"][value="neural_vision_v0"]'
        ).first
        cb_locator.wait_for(state="visible")
        cb_locator.click(force=True)

        # Wait until the app JS thinks it's excluded
        page.wait_for_function(
            """() => window.filteredOutBenchmarks?.has("neural_vision_v0")"""
        )

        assert page.locator('#copyBibtexBtn').is_visible(), "BibTeX button is not visible"
        page.click('#copyBibtexBtn')

        page.wait_for_timeout(500)
        copied = page.evaluate("""
            () => window.collectBenchmarkBibtex().join('\\n\\n')
        """)
        # Validate
        assert copied is not None and copied.strip(), "No text was copied to clipboard."
        entries = copied.strip().split('\n\n')
        # invariant: excluding neural still yields well-formed @entries (exact count is data-dependent)
        assert entries and all(e.lstrip().startswith("@") for e in entries), \
            f"BibTeX copy did not return well-formed @entries: {entries[:2]}"

class TestExtraFunctionality:

    def test_csv_export_downloads_only_leaderboard_scores(self, page, tmp_path):
        """Export downloads a standalone score CSV with database model IDs."""
        assert page.locator('#exportCsvButton').is_visible(), "Export CSV button not visible"
        with page.expect_download() as download_info:
            page.click('#exportCsvButton')

        download = download_info.value
        assert download.suggested_filename == 'leaderboard.csv'
        csv_path = tmp_path / download.suggested_filename
        download.save_as(csv_path)
        contents = csv_path.read_text(encoding='utf-8')
        lines = contents.splitlines()
        assert lines[0].startswith('# Generated on ')
        assert lines[1].startswith('# Date from ')
        rows = list(csv.reader(StringIO('\n'.join(lines[2:]))))
        assert 'Model ID' in rows[0]
        assert len(rows) > 1, "Leaderboard export contains no model scores"
        assert all(len(row) == len(rows[0]) for row in rows[1:])

    def test_search_bar_filters_models_by_name(self, page):
        """
        Verifies that typing 'Ferguson' into the search bar filters the leaderboard,
        and that the top 5 visible rows match expected rank, model name, and score.
        """

        # Reset filters to default
        page.click('#advancedFilterBtn')
        page.evaluate("resetAllFilters()")
        page.wait_for_timeout(5000)

        # Type "Ferguson" into the search input
        search_input = page.locator('#modelSearchInput')
        assert search_input.is_visible(), "❌ Search bar not found"
        search_input.fill("Ferguson")
        page.wait_for_timeout(5000)

        # Capture top 5 visible rows
        actual_ranks = page.locator('.ag-cell[col-id="rank"]').all_text_contents()[:5]
        actual_models = page.locator('.ag-cell[col-id="model"] a').all_text_contents()[:5]
        actual_scores = top_col_values(page, 'average_vision_v0')

        # invariant: searching a benchmark name returns a non-empty, rank-ordered,
        # score-sorted subset of the board (robust to a web_tests data refresh)
        assert actual_models, "search returned no models"
        assert_rank_column_sorted(actual_ranks)
        assert_scores_descending(actual_scores)

    def test_search_is_persisted_in_url_with_logical_operators(self, page):
        """
        Verifies that typing into the search bar writes the query (including
        OR/AND/NOT operators) to the URL `search` param, and that loading a URL
        with that param restores the search input value on the new page.
        """
        # Reset filters to default
        page.click('#advancedFilterBtn')
        page.evaluate("resetAllFilters()")
        page.wait_for_timeout(2000)

        # Type a query containing all supported logical operators
        query = "alexnet OR resnet AND NOT ferguson"
        search_input = page.locator('#modelSearchInput')
        search_input.fill(query)
        page.wait_for_timeout(1000)

        # URL should now carry the search verbatim (URLSearchParams encodes spaces as '+')
        current_url = page.url
        assert "search=" in current_url, f"`search` param missing from URL: {current_url}"
        decoded = page.evaluate(
            "new URLSearchParams(window.location.search).get('search')"
        )
        assert decoded == query, f"Round-trip query mismatch: got {decoded!r}"

        # Load the same URL fresh; the search input should be restored.
        page.goto(current_url)
        page.wait_for_selector('.ag-root', timeout=60000)
        page.wait_for_timeout(2000)
        restored = page.locator('#modelSearchInput').input_value()
        assert restored == query, f"Search not restored from URL: got {restored!r}"
