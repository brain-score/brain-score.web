// Drawer for narrow screens (the site menu on app pages, the leaderboard filters).
// One button opens a panel. Escape, the backdrop, a close button or a link in the panel
// closes it. Focus moves into the panel when it opens and back to the button when it
// closes; Tab and Shift+Tab stay inside the open panel. Nothing here runs on a wide
// screen: the button that opens the drawer is only shown on a narrow one.
(function (root) {
    var FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
        'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

    // Elements in the panel that can take focus and are shown.
    function focusableIn(panel) {
        return Array.prototype.filter.call(panel.querySelectorAll(FOCUSABLE), function (el) {
            return !el.getClientRects || el.getClientRects().length > 0;
        });
    }

    // Keeps Tab inside the panel: from the last element to the first and back.
    function trapTab(event, panel, doc) {
        if (event.key !== 'Tab') return false;
        var items = focusableIn(panel);
        if (!items.length) return false;
        var first = items[0];
        var last = items[items.length - 1];
        var active = doc.activeElement;
        var inside = panel.contains(active);
        if (event.shiftKey && (active === first || !inside)) {
            event.preventDefault();
            last.focus();
            return true;
        }
        if (!event.shiftKey && (active === last || !inside)) {
            event.preventDefault();
            first.focus();
            return true;
        }
        return false;
    }

    // opts: button, panel, doc (document), backdrop, closeButtons, openClass, rootClass,
    // media (a MediaQueryList of the narrow layout; the drawer closes when it stops matching).
    function createDrawer(opts) {
        var button = opts.button;
        var panel = opts.panel;
        var doc = opts.doc;
        var backdrop = opts.backdrop || null;
        var openClass = opts.openClass || 'is-open';
        var isOpen = false;

        function setOpen(next, moveFocus) {
            if (next === isOpen) return;
            isOpen = next;
            panel.classList.toggle(openClass, isOpen);
            button.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
            if (backdrop) backdrop.hidden = !isOpen;
            if (opts.rootClass) doc.documentElement.classList.toggle(opts.rootClass, isOpen);
            if (moveFocus === false) return;
            if (isOpen) {
                var first = focusableIn(panel)[0];
                (first || panel).focus();
            } else {
                button.focus();
            }
        }

        button.addEventListener('click', function () { setOpen(!isOpen); });
        if (backdrop) backdrop.addEventListener('click', function () { setOpen(false); });
        (opts.closeButtons || []).forEach(function (el) {
            el.addEventListener('click', function () { setOpen(false); });
        });
        doc.addEventListener('keydown', function (event) {
            if (!isOpen) return;
            if (event.key === 'Escape') {
                event.preventDefault();
                setOpen(false);
                return;
            }
            trapTab(event, panel, doc);
        });
        // A link in the panel opens a new page: close without moving focus.
        panel.addEventListener('click', function (event) {
            var link = event.target && event.target.closest ? event.target.closest('a[href]') : null;
            if (link && isOpen) setOpen(false, false);
        });
        if (opts.media && opts.media.addEventListener) {
            opts.media.addEventListener('change', function (event) {
                if (!event.matches) setOpen(false, false);
            });
        }
        return {
            open: function () { setOpen(true); },
            close: function () { setOpen(false); },
            isOpen: function () { return isOpen; }
        };
    }

    // The script handles the menu: mark <html> so that the CSS shows the buttons instead of
    // the checkbox fallback that works without script (components/app-view.html). A
    // checkbox that was ticked before the script ran is cleared, so it cannot reopen the
    // drawer later.
    function markReady(doc, className, toggle) {
        if (toggle) toggle.checked = false;
        doc.documentElement.classList.add(className);
    }

    var api = {createDrawer: createDrawer, trapTab: trapTab, focusableIn: focusableIn, markReady: markReady};
    if (typeof module === 'object' && module.exports) module.exports = api;
    root.MobileNav = api;

    // The site menu of the app pages (components/app-view.html).
    if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', function () {
        var button = document.getElementById('siteMenuButton');
        var panel = document.getElementById('siteDrawer');
        if (!button || !panel) return;
        var drawer = createDrawer({
            button: button,
            panel: panel,
            doc: document,
            backdrop: document.getElementById('siteDrawerBackdrop'),
            closeButtons: Array.prototype.slice.call(panel.querySelectorAll('[data-drawer-close]')),
            rootClass: 'site-drawer-open',
            media: window.matchMedia ? window.matchMedia('(max-width: 768px)') : null
        });
        markReady(document, 'site-nav-ready', document.getElementById('siteMenuToggle'));
        return drawer;
    });
})(typeof window !== 'undefined' ? window : this);
