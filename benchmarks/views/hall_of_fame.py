"""Hall of Fame: every public model that led its domain, month by month.

Source: ``ModelMonthlyAggregate``, written by ``recompute_score_trends``. A
month's row is a stored snapshot of a model's aggregate score. It counts the
scores with a timestamp up to the month cutoff of that command
(``_month_end_utc``: the start of the last day of the month in UTC,
inclusive), on the benchmarks that were visible when that row was last
recomputed. The regular run refreshes only the two latest months, so older
months keep the benchmark visibility of their own last recompute. The current
month is partial. This list is therefore a reconstruction, not a record of
what the leaderboard showed on those dates.

Nothing is cached: each call reads the database in one SQL statement, so the
leaders and the "leaders through" month always come from the same state. A model
that becomes private or is deleted leaves the page at the next request.

Rules (also stated on the page):

* Pool: models that are public now (``Model.public``) and of the domain.
  Every read joins on both, so a private or deleted model cannot show and
  cannot set a month, a gap or the "leaders through" month (the last month of
  the newest reign). A model that was private while it led is listed;
  visibility history is not stored.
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
  counts the calendar months without a champion inside the reign.
* Current: the newest reign is the current one (``is_current``).
"""
import logging
from contextlib import nullcontext
from datetime import datetime

from django.db import DatabaseError, connection, transaction
from django.db.models import F, Max, Window
from django.shortcuts import render

from ..models import ModelMonthlyAggregate

_logger = logging.getLogger(__name__)

_ANONYMOUS_NAMES = {'anonymous user'}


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
    """``(month, model_id, score, submission_time, name, display_name, email)``
    rows that hold the top public score above 0 of their month (more than one
    row when tied). One query: a window maximum per month, filtered to the rows
    that equal it. The model details come from the same read as the scores."""
    qs = (_public_rows(domain)
          .filter(score__isnull=False, score__gt=0)
          .annotate(month_max=Window(Max('score'), partition_by=[F('month')]))
          .filter(score=F('month_max'))
          .order_by('month', 'model_id')
          .values_list('month', 'model_id', 'score', 'model__submission__timestamp',
                       'model__name', 'model__owner__display_name', 'model__owner__email'))
    return list(qs)


def _top_rows_by_domain(domains):
    """``(domain, month, model_id, score, submission_time)`` rows of
    ``_top_rows`` for several domains in one query (a window maximum per domain
    and month). Same pool and score rules; no names or emails."""
    qs = (ModelMonthlyAggregate.objects
          .filter(domain__in=list(domains), model__public=True, model__domain=F('domain'))
          .filter(score__isnull=False, score__gt=0)
          .annotate(month_max=Window(Max('score'), partition_by=[F('domain'), F('month')]))
          .filter(score=F('month_max'))
          .order_by('domain', 'month', 'model_id')
          .values_list('domain', 'month', 'model_id', 'score', 'model__submission__timestamp'))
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
    """One SQL statement (``_top_rows``). Returns ``{'reigns': [...],
    'last_month': str|None}`` with reigns newest first; ``last_month`` is the
    newest month that has a leader (the last month of the newest reign), or
    ``None`` when there is no reign. Raises ``DatabaseError`` if the table is
    absent. Never returns an email address: it is read only to compare with
    the name."""
    tied = {}  # month -> {model_id: score}
    times = {}  # model_id -> submission time or None
    details = {}  # model_id -> (name, submitter)
    for month, model_id, score, submitted, name, display_name, email in _top_rows(domain):
        tied.setdefault(month, {})[model_id] = score
        times[model_id] = submitted
        details[model_id] = (name, _display_name(display_name, email))
    reigns = build_reigns(tied, times)
    if not reigns:
        return {'reigns': [], 'last_month': None}
    last_month = reigns[-1]['last_month']

    for reign in reigns:
        reign['model_name'], reign['submitter'] = details[reign['model_id']]
        reign['first_label'] = month_label(reign['first_month'])
        reign['last_label'] = month_label(reign['last_month'])
        reign['is_current'] = False
    reigns[-1]['is_current'] = True
    reigns.reverse()
    return {'reigns': reigns, 'last_month': last_month}


def _savepoint():
    """A savepoint inside a surrounding transaction, so a failed read does not
    break it; nothing in autocommit, where it would cost two round trips."""
    return transaction.atomic() if connection.in_atomic_block else nullcontext()


def history(domain):
    """``compute_champion_history`` with the empty-state fallback: when the
    table is unavailable, ``{'reigns': [], 'last_month': None, 'unavailable':
    True}``. Reads the database on each call."""
    try:
        with _savepoint():
            return compute_champion_history(domain)
    except DatabaseError:
        _logger.warning('hall of fame: aggregate table unavailable for %s', domain, exc_info=True)
        return {'reigns': [], 'last_month': None, 'unavailable': True}


def champion_history(domain):
    """Reigns of the #1 public model, newest first. Each reign is a dict:
    ``model_id``, ``model_name``, ``submitter`` (display name or ``None``),
    ``first_month``, ``last_month`` ('YYYY-MM'), ``is_current`` (show "present"),
    ``months``, ``skipped_months``, ``start_score``, ``end_score``. Runs the
    queries on each call; an empty list when the table is empty or unavailable."""
    return history(domain)['reigns']


def champion_model_ids(domain):
    """The set of model ids that held the #1 spot at least one month. Runs the
    queries on each call (no cache). A caller that needs it on a busy page,
    or more than once in one request, must memoise it per request."""
    return {reign['model_id'] for reign in champion_history(domain)}


def champion_model_ids_by_domain(domains):
    """``{domain: champion_model_ids(domain)}`` for several domains in one SQL
    statement, with the same rules (``build_reigns``). Not cached. Empty sets
    when the aggregate table is unavailable."""
    tied = {domain: {} for domain in domains}  # domain -> month -> {model_id: score}
    times = {}  # model_id -> submission time or None
    try:
        with _savepoint():
            rows = _top_rows_by_domain(domains)
    except DatabaseError:
        _logger.warning('hall of fame: aggregate table unavailable for %s', list(domains), exc_info=True)
        rows = []
    for domain, month, model_id, score, submitted in rows:
        tied[domain].setdefault(month, {})[model_id] = score
        times[model_id] = submitted
    return {domain: {reign['model_id'] for reign in build_reigns(months, times)}
            for domain, months in tied.items()}


def view(request, domain):
    data = history(domain)  # computed once for the request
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
