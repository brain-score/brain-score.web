// Bulma navbar burger (https://bulma.io/documentation/components/navbar/#navbar-menu): the
// burger shows and hides its menu on narrow screens. It also keeps aria-expanded current,
// and Escape or a link in the open menu closes it (focus returns to the burger on Escape).
function bindNavbarBurger(burger, menu, doc) {
    function setOpen(open, moveFocus) {
        burger.classList.toggle('is-active', open);
        menu.classList.toggle('is-active', open);
        burger.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (!open && moveFocus) burger.focus();
    }
    function isOpen() { return menu.classList.contains('is-active'); }

    burger.addEventListener('click', function () { setOpen(!isOpen(), false); });
    burger.addEventListener('keydown', function (event) {
        // the burger is an <a role="button">: Enter works by default, Space does not
        if (event.key === ' ') {
            event.preventDefault();
            setOpen(!isOpen(), false);
        }
    });
    doc.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && isOpen()) setOpen(false, true);
    });
    menu.addEventListener('click', function (event) {
        var link = event.target && event.target.closest ? event.target.closest('a[href]') : null;
        if (link && isOpen()) setOpen(false, false);
    });
    return {isOpen: isOpen, setOpen: setOpen};
}
if (typeof module === 'object' && module.exports) module.exports = {bindNavbarBurger: bindNavbarBurger};

if (typeof document !== 'undefined') document.addEventListener('DOMContentLoaded', function () {
    Array.prototype.slice.call(document.querySelectorAll('.navbar-burger'), 0).forEach(function (burger) {
        var menu = document.getElementById(burger.dataset.target);
        if (!menu) return;
        if (!burger.hasAttribute('tabindex')) burger.setAttribute('tabindex', '0');
        if (!burger.hasAttribute('aria-controls')) burger.setAttribute('aria-controls', burger.dataset.target);
        bindNavbarBurger(burger, menu, document);
    });
});
