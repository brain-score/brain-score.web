"""Hall of Fame: every public model that held the #1 spot, month by month.

Source: ``ModelMonthlyAggregate`` (written by ``recompute_score_trends``). Each
row is a model's aggregate score from the scores that existed at a month end,
on the benchmarks that are public at the time of the recompute (today). The
recompute does not rebuild which benchmarks were public at each month end, so
this list is a reconstruction, not a record of what the leaderboard showed on
those dates. The current month is partial. Nothing is stored: the history is
computed at read time and kept in the Django cache.

Rules (also stated on the page):

* Pool: models that are public now (``Model.public``). A model that was
  private while it led is listed; visibility history is not stored. A model
  that becomes private leaves the page at the next read: each cached read
  checks that every listed model is still public, and recomputes if not, so
  the public runner-up takes the affected months.
* Champion of a month: the public model with the highest score in that month.
  A model needs a score above 0 to lead: the recompute stores 0 for "no scored
  benchmark yet", and a lead with an aggregate of 0 or less has no meaning.
  Null scores do not count.
* Ties: the last champion keeps the spot if it is among the tied models. This
  also holds across a gap: the last month that had a champion controls.
  Otherwise the earliest submission wins, by ``Submission.timestamp`` of the
  model's submission. If a tied model has no submission time, or two times are
  equal, the lowest model id decides (ids follow creation order).
* Gaps: a calendar month between two months with a public champion is a gap.
  It does not end a reign: if the same model leads on both sides, its reign
  continues. ``months`` counts only the months it led; ``skipped_months``
  counts the calendar months without a champion inside the reign. Private
  rows play no part in the months, the gaps or the "data through" month.
* Current: the newest reign is the current one (``is_current``).
"""
import logging
from contextlib import nullcontext
from datetime import datetime

from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.db.models import F, Max, Window
from django.shortcuts import render

from ..models import Model, ModelMonthlyAggregate

_logger = logging.getLogger(__name__)

CACHE_VERSION = 'v2'
DOMAINS = ('vision', 'language')  # as supported_domains in urls.py
CACHE_TIMEOUT = 60 * 60  # 1 hour
_ANONYMOUS_NAMES = {'anonymous user'}


def _cache_key(domain):
    return f'hall_of_fame:{domain}:{CACHE_VERSION}'


def clear_cache(domain=None):
    """Drop the cached history of one domain, or of every domain."""
    for name in ([domain] if domain else DOMAINS):
        try:
            cache.delete(_cache_key(name))
        except Exception:
            _logger.warning('hall of fame: cache delete failed for %s', name, exc_info=True)


def _display_name(name, email=None):
    """The submitter's display name, or ``None`` when it is missing, the
    anonymous placeholder, or address-like: it contains ``@``, or it equals
    (case-insensitive) the owner's full email or exactly its domain. A name
    equal to the local part alone is shown: the user chose it and the
    leaderboard shows it. The email is only compared, never returned."""
    name = (name or '').strip()
    if not name or name.lower() in _ANONYMOUS_NAMES or '@' in name:
        return None
    email = (email or '').strip().lower()
    if email:
        host = email.partition('@')[2]
        if name.lower() in {email, host}:
            return None
    return name


def month_label(month):
    """'2026-03' -> 'Mar 2026'."""
    try:
        return datetime.strptime(month, '%Y-%m').strftime('%b %Y')
    except (TypeError, ValueError):
        return month


def _month_index(month):
    year, mon = month.split('-')
    return int(year) * 12 + int(mon) - 1


def _public_rows(domain):
    return ModelMonthlyAggregate.objects.filter(domain=domain, model__public=True, model__domain=domain)


def _top_rows(domain):
    """``(month, model_id, score, submission_time)`` rows that hold the top
    public score above 0 of their month (more than one row when tied). One
    query: a window maximum per month, filtered to the rows that equal it."""
    qs = (_public_rows(domain)
          .filter(score__isnull=False, score__gt=0)
          .annotate(month_max=Window(Max('score'), partition_by=[F('month')]))
          .filter(score=F('month_max'))
          .order_by('month', 'model_id')
          .values_list('month', 'model_id', 'score', 'model__submission__timestamp'))
    return list(qs)


def earliest_submission(candidates):
    """The earliest submitted model id of ``{model_id: submission_time}``. If
    any time is missing, or the earliest time is shared, the lowest model id
    decides among the models concerned."""
    if any(time is None for time in candidates.values()):
        return min(candidates)
    return min(candidates, key=lambda model_id: (candidates[model_id], model_id))


def build_reigns(tied, times=None):
    """Pure rule, oldest reign first. ``tied``: ``{month: {model_id: score}}``
    with the models that share the top score of that month (only months that
    have a champion). ``times``: ``{model_id: submission_time or None}``. See
    the module docstring for the rules."""
    times = times or {}
    reigns = []
    holder = None
    previous = None
    for month in sorted(tied):
        candidates = tied[month]
        if not candidates:
            continue
        if holder in candidates:
            champion = holder
        else:
            champion = earliest_submission({m: times.get(m) for m in candidates})
        score = candidates[champion]
        gap = _month_index(month) - _month_index(previous) - 1 if previous else 0
        if reigns and reigns[-1]['model_id'] == champion:
            reign = reigns[-1]
            reign['last_month'] = month
            reign['months'] += 1
            reign['skipped_months'] += gap
            reign['end_score'] = score
        else:
            reigns.append({
                'model_id': champion,
                'first_month': month,
                'last_month': month,
                'months': 1,
                'skipped_months': 0,
                'start_score': score,
                'end_score': score,
            })
        holder = champion
        previous = month
    return reigns


def compute_champion_history(domain):
    """Uncached computation (three queries). Returns ``{'reigns': [...],
    'last_month': str|None}`` with reigns newest first; ``last_month`` is the
    newest month with a public row. Raises ``DatabaseError`` if the table is
    absent. Never returns or stores an email address."""
    last_month = _public_rows(domain).aggregate(last=Max('month'))['last']
    if not last_month:
        return {'reigns': [], 'last_month': None}

    tied = {}  # month -> {model_id: score}
    times = {}  # model_id -> submission time or None
    for month, model_id, score, submitted in _top_rows(domain):
        tied.setdefault(month, {})[model_id] = score
        times[model_id] = submitted
    reigns = build_reigns(tied, times)
    if not reigns:
        return {'reigns': [], 'last_month': last_month}

    info = {m['id']: m for m in Model.objects
            .filter(id__in={r['model_id'] for r in reigns}, public=True)
            .values('id', 'name', 'owner__display_name', 'owner__email')}
    if len(info) < len({r['model_id'] for r in reigns}):
        # a champion became private between the two queries: compute again
        raise _VisibilityChanged()
    for reign in reigns:
        model = info[reign['model_id']]
        reign['model_name'] = model['name']
        reign['submitter'] = _display_name(model['owner__display_name'], model['owner__email'])
        reign['first_label'] = month_label(reign['first_month'])
        reign['last_label'] = month_label(reign['last_month'])
        reign['is_current'] = False
    reigns[-1]['is_current'] = True
    reigns.reverse()
    return {'reigns': reigns, 'last_month': last_month}


class _VisibilityChanged(Exception):
    pass


def _savepoint():
    """A savepoint inside a surrounding transaction, so a failed read does not
    break it; nothing in autocommit, where it would cost two round trips."""
    return transaction.atomic() if connection.in_atomic_block else nullcontext()


def _still_public(value):
    """One query: every model of the cached reigns is still public."""
    ids = {reign['model_id'] for reign in value['reigns']}
    if not ids:
        return True
    return not Model.objects.filter(id__in=ids, public=False).exists()


def _compute(domain):
    for _attempt in range(3):
        try:
            with _savepoint():
                return compute_champion_history(domain)
        except _VisibilityChanged:
            continue
    return None


def _cached_history(domain):
    key = _cache_key(domain)
    try:
        hit = cache.get(key)
    except Exception:  # cache backend unavailable: compute without it
        _logger.warning('hall of fame: cache read failed for %s', domain, exc_info=True)
        hit = None
    try:
        if hit is not None and not hit['reigns']:
            return hit
        if hit is not None:
            with _savepoint():
                if _still_public(hit):
                    return hit
            clear_cache(domain)
        value = _compute(domain)
    except DatabaseError:
        _logger.warning('hall of fame: aggregate table unavailable for %s', domain, exc_info=True)
        return {'reigns': [], 'last_month': None, 'unavailable': True}
    if value is None:  # visibility kept changing: show nothing rather than a private model
        return {'reigns': [], 'last_month': None, 'unavailable': True}
    try:
        cache.set(key, value, CACHE_TIMEOUT)
    except Exception:
        _logger.warning('hall of fame: cache write failed for %s', domain, exc_info=True)
    return value


def champion_history(domain):
    """Reigns of the #1 public model, newest first. Each reign is a dict:
    ``model_id``, ``model_name``, ``submitter`` (display name or ``None``),
    ``first_month``, ``last_month`` ('YYYY-MM'), ``is_current`` (show "present"),
    ``months``, ``skipped_months``, ``start_score``, ``end_score``. Cached for
    one hour, with a visibility check on each read; an empty list when the
    table is empty or unavailable."""
    return _cached_history(domain)['reigns']


def champion_model_ids(domain):
    """The set of model ids that held the #1 spot at least one month (same
    cache and visibility check as ``champion_history``)."""
    return {reign['model_id'] for reign in champion_history(domain)}


def view(request, domain):
    data = _cached_history(domain)
    reigns = data['reigns']
    context = {
        'domain': domain,
        'domain_display': domain.capitalize(),
        'current': reigns[0] if reigns else None,
        'past': reigns[1:],
        'last_month': month_label(data['last_month']) if data.get('last_month') else None,
        'unavailable': data.get('unavailable', False),
    }
    return render(request, 'benchmarks/hall_of_fame.html', context)
