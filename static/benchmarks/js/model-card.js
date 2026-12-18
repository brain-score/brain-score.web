// Model-card behaviors (sections that collapsible.js doesn't cover).
// Currently: the lineage show-more toggles ("Related variants", "Same
// architecture"), which use `hidden` attributes + aria-expanded rather than
// collapsible.js's display-based convention. Each button controls only its own
// list. An open list scrolls inside the card (see .mc-lineage-related); when it
// overflows it takes keyboard focus so that the arrow keys can scroll it.
document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-lineage-toggle]').forEach(function (button) {
        const list = document.getElementById(button.getAttribute('aria-controls'));
        if (!list) return;
        const extras = Array.from(list.querySelectorAll('[data-related-variant][hidden]'));
        const label = button.querySelector('[data-lineage-toggle-label]');
        const chevron = button.querySelector('i');
        const collapsedLabel = label ? label.textContent : '';
        const expandedLabel = button.getAttribute('data-lineage-toggle-less') || 'Show fewer';

        button.addEventListener('click', function () {
            const expand = button.getAttribute('aria-expanded') !== 'true';
            extras.forEach(function (item) { item.hidden = !expand; });
            button.setAttribute('aria-expanded', String(expand));
            if (label) label.textContent = expand ? expandedLabel : collapsedLabel;
            if (chevron) {
                chevron.classList.toggle('fa-chevron-up', expand);
                chevron.classList.toggle('fa-chevron-down', !expand);
            }
            if (expand && list.scrollHeight > list.clientHeight) {
                list.setAttribute('tabindex', '0');
            } else {
                list.removeAttribute('tabindex');
                list.scrollTop = 0;
            }
        });
    });
});

// Empty metadata sections retain their original layout and use keyboard buttons.
document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-metadata-toggle]').forEach(function (button) {
        const target = document.getElementById(button.getAttribute('aria-controls'));
        if (!target) return;
        function setExpanded(expanded) {
            target.hidden = !expanded;
            button.setAttribute('aria-expanded', String(expanded));
            button.classList.toggle('is_collapsible', expanded);
            button.classList.toggle('is_expandable', !expanded);
        }
        setExpanded(false);
        button.addEventListener('click', function () {
            setExpanded(button.getAttribute('aria-expanded') !== 'true');
        });
    });
});

// Native dialogs provide focus containment, Escape, and focus restoration.
document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-schema-open]').forEach(function (button) {
        const dialog = document.getElementById(button.getAttribute('aria-controls'));
        if (!dialog) return;
        button.addEventListener('click', function () { dialog.showModal(); });
    });
});
