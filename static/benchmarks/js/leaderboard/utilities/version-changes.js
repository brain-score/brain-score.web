// Recorded reasons for benchmark version changes on the leaderboard (benchmark_changes.yaml).
// The server sends window.DJANGO_DATA.benchmark_changes: [{date, version, summary, link, fields}],
// where fields are the versioned leaf column ids that the change names.
// For a past date ("wayback"), a change dated after that date means the cells of its
// fields show an earlier version; this module explains that in a notice and cell tooltips.
(function (root) {
  'use strict';

  function dayOf(ms) {
    return new Date(ms).toISOString().slice(0, 10);
  }

  // Changes dated after the wayback day (ISO strings compare by date).
  function changesAfter(changes, waybackMs) {
    if (!Array.isArray(changes) || waybackMs == null || isNaN(waybackMs)) return [];
    const day = dayOf(waybackMs);
    return changes.filter(c => c && typeof c.date === 'string' && c.date > day);
  }

  // Changes after the wayback day that touch at least one of the shown fields.
  // shownFields: optional Set of column ids; without it every change field counts.
  function summarize(changes, waybackMs, shownFields) {
    const fields = new Set();
    const items = [];
    changesAfter(changes, waybackMs).forEach(c => {
      const hit = (c.fields || []).filter(f => !shownFields || shownFields.has(f));
      if (!hit.length) return;
      hit.forEach(f => fields.add(f));
      items.push({ date: c.date, version: c.version, summary: c.summary, link: c.link, fields: hit });
    });
    items.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
    return { count: fields.size, items: items };
  }

  function noticeText(summary) {
    const n = summary.count;
    return 'Scores at this date use earlier versions of ' + n + ' benchmark' + (n === 1 ? '' : 's') + '.';
  }

  // Tooltip text for one cell that shows a value of an earlier version, or null.
  // shownVersion: the version whose value the cell shows (null if unknown).
  function noteForField(changes, field, waybackMs, shownVersion) {
    const shown = shownVersion == null ? null : Number(shownVersion);
    const lines = changesAfter(changes, waybackMs)
      .filter(c => (c.fields || []).indexOf(field) !== -1)
      .filter(c => shown == null || isNaN(shown) || Number(c.version) > shown)
      .sort((a, b) => (a.date < b.date ? -1 : 1))
      .map(c => 'Version ' + c.version + ' from ' + c.date + ': ' + c.summary);
    if (!lines.length) return null;
    return 'Earlier benchmark version shown. ' + lines.join(' ');
  }

  // Base name of a versioned column id: "MajajHong2015.IT-pls_v4" -> "MajajHong2015.IT-pls".
  function baseName(field) {
    return String(field).replace(/_v\d+$/, '');
  }

  // Fill (or clear) the notice element. Uses <details> so it opens by keyboard and click.
  function renderNotice(el, summary, doc) {
    if (!el) return;
    doc = doc || el.ownerDocument;
    while (el.firstChild) el.removeChild(el.firstChild);
    if (!summary || !summary.count) {
      el.hidden = true;
      return;
    }
    const details = doc.createElement('details');
    details.className = 'wayback-version-notice__details';
    const head = doc.createElement('summary');
    head.textContent = noticeText(summary);
    details.appendChild(head);
    const list = doc.createElement('ul');
    summary.items.forEach(item => {
      const li = doc.createElement('li');
      const names = item.fields.map(baseName).join(', ');
      li.appendChild(doc.createTextNode(item.date + ', version ' + item.version + ': ' + item.summary + ' (' + names + ')'));
      if (item.link) {
        li.appendChild(doc.createTextNode(' '));
        const a = doc.createElement('a');
        a.href = item.link;
        a.textContent = 'Details';
        a.setAttribute('aria-label', 'Details on the version ' + item.version + ' change of ' + item.date);
        li.appendChild(a);
      }
      list.appendChild(li);
    });
    details.appendChild(list);
    el.appendChild(details);
    el.hidden = false;
  }

  // Called by the filter coordinator after each filter pass; waybackMs null = no past date.
  function updateNotice(waybackMs, shownFields) {
    const doc = root.document;
    if (!doc) return;
    const el = doc.getElementById('waybackVersionNotice');
    const changes = (root.DJANGO_DATA && root.DJANGO_DATA.benchmark_changes) || [];
    renderNotice(el, waybackMs == null ? null : summarize(changes, waybackMs, shownFields), doc);
  }

  root.LeaderboardVersionChanges = {
    changesAfter: changesAfter,
    summarize: summarize,
    noticeText: noticeText,
    noteForField: noteForField,
    renderNotice: renderNotice,
    updateNotice: updateNotice,
  };
})(typeof window !== 'undefined' ? window : this);
