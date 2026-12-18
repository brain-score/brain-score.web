// Cell renderers owned by the modular tree.
// The model/score/group-status renderers live in ag-grid-leaderboard.js
// (the file that wins by load order); only the profile-page public toggle
// is owned here and pulled in via window.LeaderboardRenderers.

// PublicToggleCellRenderer - displays toggle switch for public/private
function PublicToggleCellRenderer() {}
PublicToggleCellRenderer.prototype.init = function(params) {
  this.params = params;
  this.eGui = document.createElement('div');
  this.eGui.className = 'public-toggle-cell';
  this.eGui.style.display = 'flex';
  this.eGui.style.justifyContent = 'center';
  this.eGui.style.alignItems = 'center';
  this.eGui.style.height = '100%';

  // Only show toggle if user owns the model
  if (params.data && params.data.is_owner) {
    const toggleWrapper = document.createElement('div');
    toggleWrapper.className = 'toggle-wrapper';
    toggleWrapper.style.cursor = 'pointer';

    const toggleButton = document.createElement('button');
    toggleButton.className = 'toggle-switch';

    const isPublic = params.data.public === true || params.data.public === 'true' || params.data.public === 1 || params.data.public === '1';
    toggleButton.setAttribute('aria-pressed', isPublic ? 'true' : 'false');
    toggleButton.title = isPublic ? 'Make private' : 'Make public';

    const knob = document.createElement('span');
    knob.className = 'knob';

    toggleButton.appendChild(knob);
    toggleWrapper.appendChild(toggleButton);
    this.eGui.appendChild(toggleWrapper);

    // Add click handler
    toggleButton.addEventListener('click', (e) => {
      e.stopPropagation();
      this.handleToggle(params);
    });
  }
};
PublicToggleCellRenderer.prototype.getGui = function() {
  return this.eGui;
};
PublicToggleCellRenderer.prototype.handleToggle = function(params) {
  const modelId = params.data.id;
  const currentPublicStatus = !!params.data.public;
  const newPublicStatus = !currentPublicStatus;

  // Send AJAX request to backend
  fetch('/profile/public-ajax/', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRFToken': this.getCookie('csrftoken')
    },
    body: JSON.stringify({
      id: modelId,
      public: newPublicStatus
    })
  })
  .then(response => {
    if (!response.ok) {
      throw new Error('Failed to update model visibility');
    }
    return response.json();
  })
  .then(data => {
    // Update the row data
    params.data.public = newPublicStatus;

    // Update the UI
    const toggleButton = this.eGui.querySelector('.toggle-switch');
    if (toggleButton) {
      toggleButton.setAttribute('aria-pressed', newPublicStatus ? 'true' : 'false');
      toggleButton.title = newPublicStatus ? 'Make private' : 'Make public';

      // Trigger AG-Grid refresh
      if (window.globalGridApi) {
        window.globalGridApi.refreshCells({ rowNodes: [params.node] });
      }
    }

    // Inform user to apply changes (with bold model name)
    const modelName = params.data?.model?.name || 'your model';
    const note = document.createElement('div');
    note.className = 'notification is-info is-light';
    note.style.cssText = `
      position: fixed;
      top: 20px;
      right: 20px;
      z-index: 9999;
      max-width: 420px;
      box-shadow: 0 4px 6px rgba(0,0,0,0.1);
      padding: 12px 14px;
      border-radius: 6px;
      background: #eef6ff;
      color: #114a7a;
      font-size: 14px;
    `;
    note.innerHTML = `Changes saved for <strong>${modelName}</strong>.<br/>Please hit <strong>Apply</strong> below to apply your changes.`;
    document.body.appendChild(note);
    setTimeout(() => { if (note.parentNode) note.parentNode.removeChild(note); }, 5000);
  })
  .catch(error => {
    console.error('Error updating model visibility:', error);
    alert('Failed to update model visibility. Please try again.');
  });
};
PublicToggleCellRenderer.prototype.getCookie = function(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    const cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === (name + '=')) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
};

// Export for use by other modules (the grid pulls publicToggleCellRenderer from here)
window.LeaderboardRenderers = {
  PublicToggleCellRenderer
};

// =====================================
// CHAMPION (#1) MARK
// =====================================
// The mark means "#1 on the public leaderboard": the one public row whose server-side rank
// is 1. The profile view, where owners change visibility, never shows it.
// It shows only while nothing narrows or re-dates the ranking (model filters, search,
// benchmark selection, wayback date). Rank is never recomputed on the client, so with
// such a filter active the mark is absent rather than moved to another row.

function isLeaderboardRowPublic(row) {
  const value = row && row.public;
  return value === true || value === 'true' || value === 1 || value === '1';
}

// Id of the unique public rank-1 row in the unfiltered data, or null (absent or tied).
// Only the rank-1 lookup is cached; visibility is read on every call.
function findChampionId() {
  const data = window.DJANGO_DATA || {};
  const rows = window.originalRowData || data.row_data || [];
  if (findChampionId.rows !== rows) {
    findChampionId.rows = rows;
    findChampionId.topRows = rows.filter(row => row && row.rank === 1);
  }
  const topRows = findChampionId.topRows;
  return (topRows.length === 1 && isLeaderboardRowPublic(topRows[0])) ? topRows[0].id : null;
}

// The wayback values the page starts with, exactly as the filter code sets them.
// Vision (URL state loaded) uses the full datetime range; the slider alone (language)
// starts at the range start and the UTC midnight of the last day, read from its date input.
function waybackDefaults(ranges) {
  if (window.LeaderboardURLState) return { min: ranges.min_unix, max: ranges.max_unix };
  const lastDay = new Date(ranges.max_unix * 1000).toISOString().split('T')[0];
  return { min: ranges.min_unix, max: Math.floor(new Date(lastDay).getTime() / 1000) };
}

// Inactive only at the default values (or after reset, which clears them); any other
// cutoff hides the mark, also when no row disappears.
function isWaybackFilterActive() {
  const filters = window.activeFilters || {};
  const minTimestamp = filters.min_wayback_timestamp;
  const maxTimestamp = filters.max_wayback_timestamp;
  if (minTimestamp == null && maxTimestamp == null) return false;
  const ranges = (window.filterOptions && window.filterOptions.datetime_range) || {};
  if (ranges.min_unix == null || ranges.max_unix == null) return true;
  const defaults = waybackDefaults(ranges);
  return !(minTimestamp === defaults.min && maxTimestamp === defaults.max);
}

function isRankingFiltered() {
  const filters = window.activeFilters || {};
  const listKeys = ['architecture', 'model_family', 'training_dataset', 'task_specialization',
                    'benchmark_regions', 'benchmark_species', 'benchmark_tasks'];
  if (listKeys.some(key => Array.isArray(filters[key]) && filters[key].length > 0)) return true;
  if (filters.runnable_only || filters.public_data_only) return true;
  if (window.currentSearchQuery) return true;
  if (window.filteredOutBenchmarks && window.filteredOutBenchmarks.size > 0) return true;
  if (isWaybackFilterActive()) return true;
  // Range sliders store their current bounds even at full range; a row count below the
  // unfiltered count shows that one of them (or any other model filter) removed rows.
  const api = window.globalGridApi;
  const original = window.originalRowData;
  if (api && typeof api.getDisplayedRowCount === 'function' && Array.isArray(original) &&
      api.getDisplayedRowCount() < original.length) return true;
  return false;
}

function isChampionRow(row) {
  // The profile view never shows the mark, in any state.
  if ((window.DJANGO_DATA || {}).is_profile_view) return false;
  // The rendered row can be a filtered copy: check its own visibility too.
  if (!row || row.rank !== 1 || !isLeaderboardRowPublic(row)) return false;
  const championId = findChampionId();
  return championId !== null && row.id === championId && !isRankingFiltered();
}

// RankCellRenderer - plain rank, or the gold "#1" mark on the champion row
function RankCellRenderer() {}
RankCellRenderer.prototype.init = function(params) {
  this.eGui = document.createElement('div');
  this.eGui.className = 'rank-cell';
  if (isChampionRow(params.data)) {
    const mark = document.createElement('span');
    mark.className = 'champion-mark';
    mark.setAttribute('data-champion', 'true');
    mark.setAttribute('role', 'img');
    mark.setAttribute('aria-label', 'Rank 1: current #1 model overall');
    mark.title = 'Current #1 model overall';
    // Text stays the plain rank so copy, CSV and rank parsing see "1"; CSS adds the "#".
    mark.textContent = '1';
    this.eGui.appendChild(mark);
  } else {
    this.eGui.textContent = params.value == null ? '' : String(params.value);
  }
};
RankCellRenderer.prototype.getGui = function() {
  return this.eGui;
};

// Client mirror of benchmarks/public_names.py, a second guard after the server rule.
// No name (null) when it is missing, has no letter or digit, is "Anonymous User", or holds
// an at sign in any form (ASCII, full-width, small form, the invisible tag at sign).
// The shown text has no control, format or private-use character.
function publicSubmitterName(name) {
  if (typeof name !== 'string') return null;
  const mapped = name
    .replace(/[\u{E0020}-\u{E007E}]/gu, ch => String.fromCodePoint(ch.codePointAt(0) - 0xE0000))
    .normalize('NFKC');
  if (mapped.includes('@')) return null;
  const clean = mapped.replace(/\p{C}/gu, '').split(/\s+/).filter(Boolean).join(' ');
  if (!/[\p{L}\p{N}]/u.test(clean)) return null;
  const folded = clean.replace(/_/g, ' ').split(/\s+/).filter(Boolean).join(' ').toLowerCase();
  if (folded === 'anonymous user') return null;
  return clean;
}

// Submitter name of a leaderboard row (champion or not), or null.
function championSubmitterName(row) {
  return publicSubmitterName(row && row.model && row.model.submitter);
}

// Submitter text of an ordinary row: as sent ("Anonymous User" included), unless it holds
// an at sign in any form. A second guard: the server already sends null for those.
function ordinarySubmitterName(row) {
  const name = row && row.model && row.model.submitter;
  if (!name || typeof name !== 'string') return null;
  const mapped = name
    .replace(/[\u{E0020}-\u{E007E}]/gu, ch => String.fromCodePoint(ch.codePointAt(0) - 0xE0000))
    .normalize('NFKC');
  return mapped.includes('@') ? null : name;
}

window.LeaderboardChampion = {
  findChampionId,
  isRankingFiltered,
  isChampionRow,
  championSubmitterName,
  publicSubmitterName,
  ordinarySubmitterName,
  RankCellRenderer
};
