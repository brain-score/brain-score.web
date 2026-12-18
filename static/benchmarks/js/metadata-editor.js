// Keep metadata editing and review on the model or benchmark card.
document.addEventListener('DOMContentLoaded', function () {
    const dialog = document.querySelector('[data-metadata-dialog]');
    if (!dialog) return;
    const body = dialog.querySelector('[data-metadata-dialog-body]');
    const title = dialog.querySelector('h2');
    const status = dialog.querySelector('[data-metadata-status]');
    let loaded = false;
    let busy = false;
    let savedEdit = null;
    let opener = null;
    let retryUrl = null;

    function updateHeading() {
        const reviewing = Boolean(body.querySelector('[data-metadata-stage="review"]'));
        const signingIn = Boolean(body.querySelector('[data-metadata-stage="login"]'));
        const choosing = Boolean(body.querySelector('[data-metadata-stage="destination"]'));
        const adding = choosing || Boolean(body.querySelector('[data-metadata-adding="1"]'));
        dialog.classList.toggle('is-signing-in', signingIn);
        const subject = dialog.dataset.subject === 'benchmark' ? 'benchmark' : 'model';
        title.textContent = signingIn ? 'Sign in to contribute metadata' : reviewing ? 'Review metadata changes' : adding ? 'Add ' + subject + ' metadata' : 'Propose metadata changes';
        const back = body.querySelector('[data-metadata-back]');
        if (back) back.hidden = !savedEdit;
        const scroll = body.querySelector('[data-metadata-scroll]');
        if (scroll) scroll.scrollTop = 0;
        title.focus();
    }

    async function load(url, form) {
        if (busy) return;
        busy = true;
        status.textContent = form ? 'Checking your changes…' : 'Loading metadata…';
        body.setAttribute('aria-busy', 'true');
        const submit = form && form.querySelector('[type="submit"]');
        if (submit) submit.disabled = true;
        try {
            const response = await fetch(url, {
                method: form ? 'POST' : 'GET',
                credentials: 'same-origin',
                headers: { 'X-Metadata-Modal': '1' },
                body: form ? new FormData(form) : undefined
            });
            if ((response.headers.get('content-type') || '').includes('application/json')) {
                const result = await response.json();
                const destination = new URL(result.redirect);
                if (destination.origin !== 'https://github.com') throw new Error('Invalid authorization destination.');
                window.location.assign(destination.href);
                return;
            }
            const fragment = document.createElement('template');
            fragment.innerHTML = await response.text();
            const stage = fragment.content.querySelector('[data-metadata-stage]');
            if (!stage) throw new Error('The editor is unavailable or your proposal expired. Close and reopen it to retry.');
            if (stage.dataset.metadataStage === 'login') retryUrl = url;
            if (stage.dataset.metadataStage === 'review' && body.querySelector('[data-metadata-stage="edit"]')) {
                savedEdit = Array.from(body.childNodes);
            }
            // The edit form again after a submit: the same submission with an error.
            const carried = form && form.matches('[data-metadata-form]') && stage.dataset.metadataStage === 'edit'
                ? identifierState(form) : null;
            body.replaceChildren(fragment.content);
            if (carried) restoreIdentifierState(body, carried);
            loaded = stage.dataset.metadataStage !== 'login';
            status.textContent = '';
            updateHeading();
            const error = body.querySelector('.errorlist, [role="alert"]');
            if (error) {
                reveal(error);
                error.setAttribute('tabindex', '-1');
                error.focus();
            }
        } catch (error) {
            status.textContent = 'Could not load the proposal. Your edits are still here. Please retry.';
            if (!loaded) {
                body.replaceChildren(document.createTextNode('Metadata could not be loaded. Close and reopen to retry.'));
            }
        } finally {
            busy = false;
            body.removeAttribute('aria-busy');
            if (submit) submit.disabled = false;
        }
    }

    function open(button, url) {
        opener = button || document.querySelector('[data-metadata-edit-open]');
        if (!dialog.open) dialog.showModal();
        if (!loaded || url) load(url || dialog.dataset.editUrl);
    }

    document.querySelectorAll('[data-metadata-edit-open]').forEach(function (button) {
        button.addEventListener('click', function () { open(button); });
    });
    dialog.addEventListener('click', function (event) {
        if (event.target.closest('[data-metadata-close]')) dialog.close();
    });
    dialog.addEventListener('close', function () { if (opener) opener.focus(); });

    function reveal(element) {
        for (let parent = element.parentElement; parent && parent !== body; parent = parent.parentElement) {
            if (parent.tagName === 'DETAILS') parent.open = true;
        }
    }
    body.addEventListener('invalid', function (event) { reveal(event.target); }, true);

    body.addEventListener('submit', function (event) {
        const form = event.target.closest('[data-metadata-form], [data-metadata-authorize]');
        if (!form) return;
        event.preventDefault();
        load(form.action, form);
    });
    body.addEventListener('click', function (event) {
        if (event.target.closest('[data-metadata-login-retry]')) {
            load(retryUrl || dialog.dataset.editUrl);
            return;
        }
        if (event.target.closest('[data-metadata-back]') && savedEdit) {
            body.replaceChildren(...savedEdit);
            savedEdit = null;
            status.textContent = '';
            updateHeading();
            return;
        }
        const suggest = event.target.closest('[data-lineage-suggest]');
        if (suggest) {
            useParentSuggestion(suggest);
            return;
        }
        const add = event.target.closest('[data-add-row]');
        if (!add) return;
        addRow(add.closest('[data-formset]'));
    });
    body.addEventListener('input', function (event) {
        const target = event.target;
        if (!target.matches) return;
        if (target.matches('[data-lineage-name]')) {
            fillParentIdentifier(target);
        } else if (target.matches('input[name$="-identifier"]')) {
            // Any user input, deletion included: the script never writes this field again.
            const row = target.closest('.metadata-editor-row');
            if (row && row.querySelector('[data-lineage-name]')) target.dataset.lineageUser = '1';
        }
    });

    // A new row from the group's empty-form template, or null at the limit.
    function addRow(group) {
        const total = group.querySelector('input[name$="-TOTAL_FORMS"]');
        const index = Number(total.value);
        if (index >= 500) return null;
        const row = group.querySelector('[data-empty-row]').content.cloneNode(true);
        row.querySelectorAll('[name], [id], [for]').forEach(function (element) {
            ['name', 'id', 'for'].forEach(function (attr) {
                if (element.hasAttribute(attr)) element.setAttribute(attr, element.getAttribute(attr).replace(/__prefix__/g, String(index)));
            });
        });
        const added = row.firstElementChild;
        group.querySelector('[data-rows]').appendChild(row);
        total.value = index + 1;
        return added;
    }

    // Lineage identifier flags by full field name, to carry them to the form
    // that the server returns for the same submission.
    function identifierState(form) {
        const state = new Map();
        form.querySelectorAll('input[name$="-identifier"]').forEach(function (input) {
            if (input.dataset.lineageUser === '1' || input.dataset.lineageFilled !== undefined) {
                state.set(input.getAttribute('name'), { user: input.dataset.lineageUser === '1', filled: input.dataset.lineageFilled });
            }
        });
        return state;
    }

    // Values come from the server. A filled value that the server changed
    // becomes the user's, so the script does not write to it.
    function restoreIdentifierState(root, state) {
        root.querySelectorAll('[data-metadata-form] input[name$="-identifier"]').forEach(function (input) {
            const saved = state.get(input.getAttribute('name'));
            if (!saved) return;
            if (saved.user || input.value !== saved.filled) {
                input.dataset.lineageUser = '1';
            } else {
                input.dataset.lineageFilled = saved.filled;
            }
        });
    }

    // The identifier belongs to the user after any user input on it, or when it
    // held a recorded value before the script first wrote to it.
    function userIdentifier(identifier) {
        return identifier.dataset.lineageUser === '1'
            || (identifier.dataset.lineageFilled === undefined && identifier.value !== '');
    }

    // Lineage rows: a parent name that equals a suggestion fills the identifier
    // of its row; an untouched identifier follows the name, also to empty.
    function fillParentIdentifier(name) {
        const row = name.closest('.metadata-editor-row');
        const identifier = row && row.querySelector('input[name$="-identifier"]');
        if (!identifier || userIdentifier(identifier)) return;
        const value = name.value.trim();
        const option = name.list && Array.from(name.list.options).find(function (item) { return item.value === value; });
        const filled = option ? option.dataset.identifier || '' : '';
        identifier.value = filled;
        identifier.dataset.lineageFilled = filled;
    }

    // "Suggested from the model name": fill the first empty row, or a new one.
    function useParentSuggestion(button) {
        const group = button.closest('[data-formset]');
        const empty = Array.from(group.querySelectorAll('[data-rows] .metadata-editor-row')).find(function (row) {
            const remove = row.querySelector('input[name$="-DELETE"]');
            return !(remove && remove.checked) && Array.from(row.querySelectorAll('input[name$="-name"], input[name$="-identifier"]'))
                .every(function (input) { return input.value.trim() === ''; });
        });
        const row = empty || addRow(group);
        if (!row) return;
        const name = row.querySelector('input[name$="-name"]');
        const relationship = row.querySelector('select[name$="-relationship"]');
        name.value = button.dataset.lineageSuggestName;
        if (relationship) relationship.value = button.dataset.lineageSuggestRelationship;
        fillParentIdentifier(name);
        name.focus();
    }

    const params = new URLSearchParams(window.location.search);
    const proposal = params.get('metadata_proposal');
    if (proposal && /^[A-Za-z0-9_-]{1,100}$/.test(proposal)) {
        open(null, dialog.dataset.reviewUrl.replace('PROPOSAL', encodeURIComponent(proposal)));
    } else if (params.get('metadata_edit') === '1') {
        open();
    }
});
