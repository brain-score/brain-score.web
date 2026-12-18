"""Hall of Fame: every public model that held the #1 spot, month by month.

Source: ``ModelMonthlyAggregate`` (written by ``recompute_score_trends``). Each
row is a model's aggregate score at a month end, computed against the
benchmarks that were public at that time. Nothing is stored: the history is
computed at read time and kept in the Django cache.

Rules (also stated on the page):

* Pool: models that are public today (``Model.public``). A model that was
  private while it led is still listed; visibility history is not stored.
* Champion of a month: the public model with the highest score in that month.
  A score of 0 is the recompute's value for "no scored benchmark yet" and does
  not count, nor does a null score.
* Ties: if the champion of the month before is among the tied models, it keeps
  the spot. Otherwise the earliest submitted model (lowest model id) takes it.
* Gaps: a month in which no public model has a score above 0 has no champion.
  It is skipped: it does not end a reign. If the same model leads on both sides
  of the gap, its reign continues. ``months`` counts only the months it led;
  ``skipped_months`` counts the months without a champion inside the reign.
* Current: the newest reign is the current one (``is_current``).
"""
import logging
from datetime import datetime

from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import F, Max, Window
from django.shortcuts import render

from ..models import Model, ModelMonthlyAggregate

_logger = logging.getLogger(__name__)

CACHE_VERSION = 'v1'
CACHE_TIMEOUT = 60 * 60  # 1 hour
_ANONYMOUS_NAMES = {'anonymous user'}


def _cache_key(domain):
    return f'hall_of_fame:{domain}:{CACHE_VERSION}'


def _display_name(name):
    """The submitter's display name, or ``None`` when it is missing or the
    anonymous placeholder. Never an email address."""
    name = (name or '').strip()
    if not name or name.lower() in _ANONYMOUS_NAMES or '@' in name:
        return None
    return name


def month_label(month):
    """'2026-03' -> 'Mar 2026'."""
    try:
        return datetime.strptime(month, '%Y-%m').strftime('%b %Y')
    except (TypeError, ValueError):
        return month


def _top_rows(domain):
    """``(month, model_id, score)`` rows that hold the top public score of their
    month (more than one row when tied), ordered by month then model id. One
    query: a window maximum per month, filtered to the rows that equal it."""
    qs = (ModelMonthlyAggregate.objects
          .filter(domain=domain, model__public=True, model__domain=domain,
                  score__isnull=False, score__gt=0)
          .annotate(month_max=Window(Max('score'), partition_by=[F('month')]))
          .filter(score=F('month_max'))
          .order_by('month', 'model_id')
          .values_list('month', 'model_id', 'score'))
    return list(qs)


def _all_months(domain):
    return list(ModelMonthlyAggregate.objects
                .filter(domain=domain)
                .order_by('month')
                .values_list('month', flat=True)
                .distinct())


def build_reigns(months, tied):
    """Pure rule, oldest reign first. ``months``: every month of the domain in
    order; ``tied``: ``{month: {model_id: score}}`` with the models that share
    the top score of that month. See the module docstring for the rules."""
    reigns = []
    holder = None
    pending_gap = 0
    for month in months:
        candidates = tied.get(month)
        if not candidates:
            pending_gap += 1
            continue
        champion = holder if holder in candidates else min(candidates)
        score = candidates[champion]
        if reigns and reigns[-1]['model_id'] == champion:
            reign = reigns[-1]
            reign['last_month'] = month
            reign['months'] += 1
            reign['skipped_months'] += pending_gap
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
        pending_gap = 0
    return reigns


def compute_champion_history(domain):
    """Uncached computation (three queries). Returns ``{'reigns': [...],
    'last_month': str|None}`` with reigns newest first. Raises
    ``DatabaseError`` if the table is absent."""
    months = _all_months(domain)
    if not months:
        return {'reigns': [], 'last_month': None}

    tied = {}  # month -> {model_id: score}
    for month, model_id, score in _top_rows(domain):
        tied.setdefault(month, {})[model_id] = score
    reigns = build_reigns(months, tied)

    if not reigns:
        return {'reigns': [], 'last_month': months[-1]}

    info = {m['id']: m for m in Model.objects
            .filter(id__in={r['model_id'] for r in reigns})
            .values('id', 'name', 'owner__display_name')}
    for reign in reigns:
        model = info.get(reign['model_id'], {})
        reign['model_name'] = model.get('name') or f"Model #{reign['model_id']}"
        reign['submitter'] = _display_name(model.get('owner__display_name'))
        reign['first_label'] = month_label(reign['first_month'])
        reign['last_label'] = month_label(reign['last_month'])
        reign['is_current'] = False
    reigns[-1]['is_current'] = True
    reigns.reverse()
    return {'reigns': reigns, 'last_month': months[-1]}


def _cached_history(domain):
    key = _cache_key(domain)
    try:
        hit = cache.get(key)
    except Exception:  # cache backend unavailable: compute without it
        _logger.warning('hall of fame: cache read failed for %s', domain, exc_info=True)
        hit = None
    if hit is not None:
        return hit
    try:
        # a savepoint, so a failed read does not break a surrounding transaction
        with transaction.atomic():
            value = compute_champion_history(domain)
    except DatabaseError:
        _logger.warning('hall of fame: aggregate table unavailable for %s', domain, exc_info=True)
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
    one hour; an empty list when the table is empty or unavailable."""
    return _cached_history(domain)['reigns']


def champion_model_ids(domain):
    """The set of model ids that held the #1 spot at least one month."""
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
