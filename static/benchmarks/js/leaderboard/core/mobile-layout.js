// The leaderboard on a phone (768 px and less, the narrow layout of the site): rank and
// model stay pinned at a narrow width, the average score is the next column, and the other
// columns follow by horizontal scroll. The filter panel opens as a full-screen drawer (CSS
// in layouts/_responsive.sass); this file moves focus into it and back, and closes it with
// Escape or its close button. It changes no score, no rank and no displayed name.
(function (root) {
    var PHONE_QUERY = '(max-width: 768px)';
    var RANK_WIDTH = 56;
    // the model column has minWidth 180 on the server (views/leaderboard.py); a smaller
    // width in applyColumnState is ignored
    var MODEL_MIN = 180;
    var MODEL_MAX = 220;
    var AVERAGE_WIDTH = 110;
    // horizontal padding around the grid on a phone (the content area)
    var PAGE_PADDING = 24;

    function isPhone(win) {
        return !!(win && win.matchMedia && win.matchMedia(PHONE_QUERY).matches);
    }

    // Column state for a phone: rank, model and the average score fill the first screen.
    // The curation icon column is hidden: its explanation is a hover tooltip, which a touch
    // screen does not show. No sort and no column order changes.
    function phoneColumnState(viewportWidth, domain) {
        var room = viewportWidth - PAGE_PADDING - RANK_WIDTH - AVERAGE_WIDTH;
        var model = Math.round(Math.max(MODEL_MIN, Math.min(MODEL_MAX, room)));
        return [
            {colId: 'rank', width: RANK_WIDTH},
            {colId: 'model', width: model},
            {colId: 'group_status', hide: true},
            {colId: 'average_' + (domain || 'vision') + '_v0', width: AVERAGE_WIDTH}
        ];
    }

    function applyPhoneColumns(api, win) {
        if (!api || !isPhone(win)) return false;
        var domain = win.DJANGO_DATA && win.DJANGO_DATA.domain;
        api.applyColumnState({state: phoneColumnState(win.innerWidth, domain)});
        return true;
    }

    // The filter drawer. The layout code (template-initialization.js) shows and hides the
    // panel with the class "hidden" and replaces the filter button with a copy, so the
    // button is looked up each time and the panel class is observed.
    function setupFilterDrawer(doc, win) {
        var panel = doc.getElementById('advancedFiltersPanel');
        if (!panel) return null;
        var closeButton = panel.querySelector('.filters-drawer-close');
        var wasOpen = false;

        function button() { return doc.getElementById('advancedFilterBtn'); }
        function isOpen() { return isPhone(win) && !panel.classList.contains('hidden'); }
        function toggle() { var b = button(); if (b) b.click(); }

        function sync() {
            var open = isOpen();
            if (open === wasOpen) return;
            wasOpen = open;
            doc.documentElement.classList.toggle('filters-drawer-open', open);
            var b = button();
            if (b) b.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (open) (closeButton || panel).focus();
            else if (b) b.focus();
        }

        if (isPhone(win) && button()) button().setAttribute('aria-expanded', 'false');
        if (win.MutationObserver) {
            new win.MutationObserver(sync).observe(panel, {attributes: true, attributeFilter: ['class']});
        }
        if (closeButton) closeButton.addEventListener('click', toggle);
        doc.addEventListener('keydown', function (event) {
            if (!isOpen()) return;
            if (event.key === 'Escape') {
                event.preventDefault();
                toggle();
                return;
            }
            if (win.MobileNav) win.MobileNav.trapTab(event, panel, doc);
        });
        return {sync: sync, isOpen: isOpen};
    }

    var api = {
        isPhone: isPhone,
        phoneColumnState: phoneColumnState,
        applyPhoneColumns: applyPhoneColumns,
        setupFilterDrawer: setupFilterDrawer
    };
    if (typeof module === 'object' && module.exports) module.exports = api;
    root.LeaderboardMobile = api;
})(typeof window !== 'undefined' ? window : this);
