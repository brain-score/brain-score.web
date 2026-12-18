// Bulma navbar burger (https://bulma.io/documentation/components/navbar/#navbar-menu): the
// burger shows and hides its menu on narrow screens. It also keeps aria-expanded current,
// and Escape or a link in the open menu closes it (focus returns to the burger on Escape).
// A <button> burger gets Enter and Space from the browser. An <a role="button"> without
// href (components/nav-bar.html) gets neither, so both keys are handled for it here.
function bindNavbarBurger(burger, menu, doc) {
    function setOpen(open, moveFocus) {
        burger.classList.toggle('is-active', open);
        menu.classList.toggle('is-active', open);
        burger.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (!open && moveFocus) burger.focus();
    }
    function isOpen() { return menu.classList.contains('is-active'); }

    burger.addEventListener('click', function () { setOpen(!isOpen(), false); });
    if (burger.tagName !== 'BUTTON') {
        burger.addEventListener('keydown', function (event) {
            if (event.key === ' ' || event.key === 'Enter') {
                event.preventDefault();
                setOpen(!isOpen(), false);
            }
        });
    }
    doc.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && isOpen()) setOpen(false, true);
    });
    menu.addEventListener('click', function (event) {
        var link = event.target && event.target.closest ? event.target.closest('a[href]') : null;
        if (link && isOpen()) setOpen(false, false);
    });
    return {isOpen: isOpen, setOpen: setOpen};
}

// Binds every burger that names its menu (data-target). When one is bound, <html> gets the
// class navbar-ready: the CSS then shows the script burger instead of the checkbox fallback
// that opens the menu without script (landing_page.html), and a ticked fallback checkbox is
// cleared. Returns the number of burgers bound.
function bindNavbarBurgers(doc) {
    var bound = 0;
    Array.prototype.slice.call(doc.querySelectorAll('.navbar-burger[data-target]'), 0).forEach(function (burger) {
        var menu = doc.getElementById(burger.dataset.target);
        if (!menu) return;
        if (burger.tagName !== 'BUTTON' && !burger.hasAttribute('tabindex')) burger.setAttribute('tabindex', '0');
        if (!burger.hasAttribute('aria-controls')) burger.setAttribute('aria-controls', burger.dataset.target);
        bindNavbarBurger(burger, menu, doc);
        bound += 1;
    });
    if (bound) {
        Array.prototype.slice.call(doc.querySelectorAll('.navbar-menu-toggle'), 0).forEach(function (toggle) {
            toggle.checked = false;
        });
        doc.documentElement.classList.add('navbar-ready');
    }
    return bound;
}
if (typeof module === 'object' && module.exports) {
    module.exports = {bindNavbarBurger: bindNavbarBurger, bindNavbarBurgers: bindNavbarBurgers};
}

if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', function () {
    bindNavbarBurgers(document);
});
