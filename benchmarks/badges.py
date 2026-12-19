"""Contributor badges (issue 606), computed at read time. No table, no migration.

Badges come only from what is public now, so a badge never shows that a
private model exists:

* ``reached_1`` -- the user owns a public model that held the #1 spot of its
  domain at least one month (``hall_of_fame.champion_model_ids_by_domain``,
  which reads only models that are public now).
* ``models`` -- the user owns at least 5 public models; one badge with a level
  (5, 10 or 25).

The user of a model is ``Model.owner``: the account that the model page shows
as "Contributed by" and that the Hall of Fame shows as the submitter.

Cost: one query for the user's public models and, only when there is at least
one, one query for the #1 models of all domains. Nothing is cached here, so a
signed-in user and the profile page see the current state at once. The only
delay is the existing anonymous page cache of the model page
(``cache_page_for_anonymous_by_public_now(5 * 60)`` in ``views/model.py``): a
badge on a model page for anonymous visitors can be up to 300 seconds old, like
every other part of that page. That cache is keyed by the live ``Model.public``,
so a page cached while the model was public is not served after it becomes
private.

To add a badge later: add a definition to ``BADGES`` and a rule to
``_earned``.
"""
from .models import Model
from .views.hall_of_fame import champion_model_ids_by_domain

DOMAINS = ('vision', 'language')
MODEL_LEVELS = (5, 10, 25)

# key -> label and the colour family of the mark (see _badges.sass)
BADGES = {
    'reached_1': {'label': 'Reached #1', 'tone': 'gold'},
    'models': {'label': '{level}+ models', 'tone': 'model'},
}


def facts_for_user(user_id):
    """Public facts for one user: ``{'public_models': int, 'champion_domains': [...],
    'public_model_ids': [...]}``. At most two queries; not cached."""
    model_ids = list(Model.objects.filter(owner_id=user_id, public=True)
                     .values_list('id', flat=True))
    champion_domains = []
    if model_ids:
        owned = set(model_ids)
        champions = champion_model_ids_by_domain(DOMAINS)
        champion_domains = [domain for domain in DOMAINS if champions[domain] & owned]
    return {'public_models': len(model_ids), 'champion_domains': champion_domains,
            'public_model_ids': model_ids}


def model_level(count):
    """The highest level of ``MODEL_LEVELS`` that ``count`` reaches, or ``None``."""
    reached = [level for level in MODEL_LEVELS if count >= level]
    return reached[-1] if reached else None


def next_model_level(count):
    """The next level above ``count``, or ``None`` after the last level."""
    return next((level for level in MODEL_LEVELS if count < level), None)


def _domain_list(domains):
    return ' and '.join(domain.capitalize() for domain in domains)


def _earned(facts):
    """``[(key, level, description)]`` for the badges that the facts give."""
    earned = []
    if facts['champion_domains']:
        earned.append(('reached_1', None,
                       f"Submitted a model that held the #1 spot on the "
                       f"{_domain_list(facts['champion_domains'])} leaderboard"))
    level = model_level(facts['public_models'])
    if level:
        earned.append(('models', level,
                       f"Submitted {facts['public_models']} public models"))
    return earned


def badges_from_facts(facts):
    """A list of ``{'key', 'label', 'level', 'description', 'tone'}``."""
    return [{
        'key': key,
        'label': BADGES[key]['label'].format(level=level),
        'level': level,
        'description': description,
        'tone': BADGES[key]['tone'],
    } for key, level, description in _earned(facts)]


def badges_for_user(user_id):
    """The badges of one user. Pure read, at most two queries (see module docstring)."""
    if user_id is None:
        return []
    return badges_from_facts(facts_for_user(user_id))


def badges_for_model_page(user_id, model_id):
    """The badges of ``user_id`` for the page of ``model_id``: none unless that model
    is public now (read live from the first facts query, not from a materialized
    view). At most two queries."""
    if user_id is None or model_id is None:
        return []
    facts = facts_for_user(user_id)
    if model_id not in facts['public_model_ids']:
        return []
    return badges_from_facts(facts)


def model_progress(facts):
    """For the user's own profile: ``{'count', 'next', 'remaining'}`` toward the
    next model level, or ``None`` after the last level."""
    following = next_model_level(facts['public_models'])
    if following is None:
        return None
    return {'count': facts['public_models'], 'next': following,
            'remaining': following - facts['public_models']}
