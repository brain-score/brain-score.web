"""The homepage data cache entry: one key for the homepage view and for the code that
deletes it when model visibility changes (benchmarks.views.user.PublicAjax) or when the
leaderboard caches are refreshed (benchmarks.utils.refresh_cache).

Accepted limit: the homepage reads current visibility on every cold build, and the entry
is deleted at each visibility change. A cached homepage can still show a model for up to
LANDING_CACHE_SECONDS after it became private only if that delete failed (logged).
"""
import logging

from django.core.cache import cache

_logger = logging.getLogger(__name__)

LANDING_CACHE_KEY = "landing_dashboard_data_v10"
LANDING_CACHE_SECONDS = 15 * 60


def invalidate_landing_cache():
    """Delete the homepage data entry; a cache failure is logged by type and never raised."""
    try:
        cache.delete(LANDING_CACHE_KEY)
    except Exception as exc:
        _logger.warning("Could not delete the homepage cache entry: %s", type(exc).__name__)
