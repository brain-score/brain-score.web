"""Recorded reasons for benchmark version changes, read from ``benchmark_changes.yaml``.

The file explains why a benchmark got a new version (and why scores moved). It never
changes a score. Pages look up a change by ``(benchmark identifier, version)``.
"""
import fnmatch
import logging
import os
import re
import threading
from datetime import date

from urllib.parse import urlsplit

import yaml
from django.conf import settings

logger = logging.getLogger(__name__)

CHANGES_FILE = os.path.join(settings.BASE_DIR, 'benchmark_changes.yaml')
REQUIRED_FIELDS = ('date', 'benchmarks', 'version', 'summary')
ALLOWED_FIELDS = set(REQUIRED_FIELDS) | {'link'}
_VERSION_SUFFIX = re.compile(r'_v(\d+)$')
# A local link: one leading slash, then no slash right away (``//host`` is a network path),
# and no backslash, whitespace or control character anywhere.
_LOCAL_LINK = re.compile(r'^/(?![/\\])[^\\\s\x00-\x1f\x7f]*$')
_UNSAFE_CHARS = re.compile(r'[\\\s\x00-\x1f\x7f]')

_cache = {'key': None, 'changes': []}
_cache_lock = threading.Lock()


class BenchmarkChangesError(ValueError):
    """The changes file does not follow the documented format."""


def is_safe_link(link):
    """A site path with exactly one leading slash, or an ``https://`` URL with a host.
    Network paths (``//host``), backslashes, whitespace and control characters are refused."""
    if not isinstance(link, str) or not link:
        return False
    if link.startswith('/'):
        return bool(_LOCAL_LINK.match(link))
    if _UNSAFE_CHARS.search(link):
        return False
    try:
        parts = urlsplit(link)
        host = parts.hostname
    except ValueError:
        return False
    return parts.scheme == 'https' and link.startswith('https://') and bool(host) and not parts.username \
        and parts.password is None


def split_identifier(identifier):
    """``'MajajHong2015.IT-pls_v4'`` -> ``('MajajHong2015.IT-pls', 4)``; no suffix -> ``(identifier, None)``."""
    if not identifier:
        return identifier, None
    match = _VERSION_SUFFIX.search(identifier)
    if not match:
        return identifier, None
    return identifier[:match.start()], int(match.group(1))


def parse_changes(raw):
    """Validate the parsed yaml list and return change dicts sorted by date, newest first.

    Raises ``BenchmarkChangesError`` with the entry number on the first problem."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BenchmarkChangesError('the file must contain a list of entries')
    changes, seen = [], set()
    for number, item in enumerate(raw, start=1):
        where = f'entry {number}'
        if not isinstance(item, dict):
            raise BenchmarkChangesError(f'{where}: must be a mapping')
        if not all(isinstance(key, str) for key in item):
            raise BenchmarkChangesError(f'{where}: field names must be text')
        missing = [f for f in REQUIRED_FIELDS if item.get(f) in (None, '', [])]
        if missing:
            raise BenchmarkChangesError(f'{where}: missing {", ".join(missing)}')
        unknown = sorted(set(item) - ALLOWED_FIELDS)
        if unknown:
            raise BenchmarkChangesError(f'{where}: unknown field {", ".join(unknown)}')
        change_date = item['date']
        if not isinstance(change_date, date):
            raise BenchmarkChangesError(f'{where}: date must be YYYY-MM-DD')
        version = item['version']
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise BenchmarkChangesError(f'{where}: version must be an integer of at least 1')
        patterns = item['benchmarks']
        if not isinstance(patterns, list) or not all(isinstance(p, str) and p.strip() for p in patterns):
            raise BenchmarkChangesError(f'{where}: benchmarks must be a list of identifiers')
        patterns = [p.strip() for p in patterns]
        for pattern in patterns:
            if split_identifier(pattern)[1] is not None:
                raise BenchmarkChangesError(f'{where}: write {pattern} without the version suffix')
            if (pattern, version) in seen:
                raise BenchmarkChangesError(f'{where}: {pattern} version {version} is recorded twice')
            seen.add((pattern, version))
        summary = item['summary']
        if not isinstance(summary, str) or '\n' in summary.strip():
            raise BenchmarkChangesError(f'{where}: summary must be one line of text')
        link = item.get('link') or ''
        if not isinstance(link, str) or (link and not is_safe_link(link)):
            raise BenchmarkChangesError(f'{where}: link must be a site path or an https URL with a host')
        changes.append({
            'date': change_date, 'benchmarks': patterns, 'version': version,
            'summary': summary.strip(), 'link': link,
        })
    changes.sort(key=lambda c: c['date'], reverse=True)
    return changes


def load_benchmark_changes(path=None):
    """All recorded changes, newest first. Cached until the file changes on disk.

    A missing or invalid file gives an empty list (and a logged error), so a mistake in
    the file never breaks a page."""
    path = path or CHANGES_FILE
    try:
        stat = os.stat(path)
    except (OSError, ValueError):
        return []
    key = (path, stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        if _cache['key'] == key:
            return _cache['changes']
    try:
        with open(path, encoding='utf-8') as f:
            changes = parse_changes(yaml.safe_load(f))
    except Exception as exc:  # any read, decode, YAML or validation error: never break a page
        logger.error(f'Could not load {os.path.basename(path)}: {type(exc).__name__}: {exc}')
        changes = []
    with _cache_lock:
        _cache['key'], _cache['changes'] = key, changes
    return changes


def matches(identifier, change):
    """True if the version-free ``identifier`` is named by the change (exact name or glob)."""
    base, _ = split_identifier(identifier)
    return bool(base) and any(fnmatch.fnmatchcase(base, p) for p in change['benchmarks'])


def find_change(identifier, version=None, changes=None):
    """The change that introduced ``version`` of ``identifier``, or None.

    ``identifier`` may carry its version suffix (``X_v2``); an explicit ``version`` wins."""
    base, suffix_version = split_identifier(identifier)
    version = version if version is not None else suffix_version
    if version is None:
        return None
    try:
        version = int(version)
    except (TypeError, ValueError):
        return None
    for change in (load_benchmark_changes() if changes is None else changes):
        if change['version'] == version and matches(base, change):
            return change
    return None


def changes_for_benchmark(identifier, changes=None):
    """All recorded changes of one benchmark, newest version first."""
    base, _ = split_identifier(identifier)
    found = [c for c in (load_benchmark_changes() if changes is None else changes) if matches(base, c)]
    return sorted(found, key=lambda c: c['version'], reverse=True)


def change_tooltip(change):
    """One-line text for a title attribute: ``'Version 2 (2026-12-19): <summary>'``."""
    return f"Version {change['version']} ({change['date'].isoformat()}): {change['summary']}"


def changes_for_client(identifiers, changes=None):
    """JSON-ready changes for the leaderboard script: each change with the subset of
    ``identifiers`` (versioned column fields) whose base name it names. Changes that name
    no shown benchmark are left out."""
    out = []
    for change in (load_benchmark_changes() if changes is None else changes):
        fields = sorted(i for i in identifiers if matches(i, change))
        if fields:
            out.append({
                'date': change['date'].isoformat(), 'version': change['version'],
                'summary': change['summary'], 'link': change['link'], 'fields': fields,
            })
    return out


def changes_in_range(start, end, changes=None):
    """Changes whose date lies in ``[start, end]`` (``datetime.date``), oldest first."""
    found = [c for c in (load_benchmark_changes() if changes is None else changes) if start <= c['date'] <= end]
    return sorted(found, key=lambda c: c['date'])


# Template filters, registered on the built-in library like the filters of ``views/model.py``.
from django.template.defaulttags import register  # noqa: E402


@register.filter
def benchmark_version_change(identifier, version):
    """``{{ identifier|benchmark_version_change:version }}`` -> the recorded change or None."""
    return find_change(identifier, version)


@register.filter
def benchmark_version_change_title(change):
    """Tooltip text of a recorded change."""
    return change_tooltip(change) if change else ''
