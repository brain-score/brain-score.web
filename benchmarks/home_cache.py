"""The homepage data cache: every homepage cache access goes through this module.

Generations. The payload lives at ``<LANDING_CACHE_KEY>:<generation>``. The generation key
holds a random value without expiry; ``invalidate_landing_cache()`` (model visibility toggle
in benchmarks.views.user.PublicAjax, leaderboard cache refresh in benchmarks.utils) sets a
new value. A cold request reads the generation BEFORE its queries and writes only to the
key of that generation, so a request that started before an invalidation writes to a key
that no reader uses any more; that entry expires after LANDING_CACHE_SECONDS. A missing
generation (first start, eviction) is created with ``add``; every reader then uses the
value that is stored, so concurrent readers agree.

Failures are explicit. Production Redis runs with IGNORE_EXCEPTIONS, so the plain cache API
of django_redis answers a miss on a read error and drops a write error. For django_redis this
module calls the backend's ``client``, which raises, and reports the failure; other backends
use the plain cache API. Each function returns ``ok`` (and a value) and never raises; a
failure is logged by error type only, never with its message.

Availability rule of the homepage (benchmarks.views.landing): the generation read is the
check. When it fails, the request builds the shared sections only, runs no activity query
and does not write.

Accepted limits.
- A failure that starts only at the final write: the activity queries of that one request
  have already run. That request shows its page without the activity sections; the next
  request fails the generation read and runs no activity query.
- An invalidation that fails (logged): a cached homepage can then be up to
  LANDING_CACHE_SECONDS old. Every cold build reads the current visibility.
"""
import logging
import uuid

from django.core.cache import caches

try:
    from django_redis.cache import RedisCache
except ImportError:  # pragma: no cover - django_redis is a dependency of the site
    RedisCache = None

_logger = logging.getLogger(__name__)

LANDING_CACHE_KEY = "landing_dashboard_data_v12"
LANDING_GENERATION_KEY = "landing_dashboard_generation"
LANDING_CACHE_SECONDS = 15 * 60


def _store():
    """The object to call: the raising client of django_redis, else the plain cache."""
    backend = caches["default"]
    if RedisCache is not None and isinstance(backend, RedisCache):
        return backend.client
    return backend


def _warn(action, exc):
    _logger.warning("Homepage cache %s failed: %s", action, type(exc).__name__)


def payload_key(generation):
    return f"{LANDING_CACHE_KEY}:{generation}"


def read_generation():
    """(ok, generation). Creates the generation when it is missing; ok is False when the
    cache cannot be read or the generation cannot be created."""
    try:
        store = _store()
        generation = store.get(LANDING_GENERATION_KEY)
        if generation is None:
            store.add(LANDING_GENERATION_KEY, uuid.uuid4().hex, timeout=None)
            generation = store.get(LANDING_GENERATION_KEY)
    except Exception as exc:
        _warn("generation read", exc)
        return False, None
    if generation is None:
        _logger.warning("Homepage cache generation read failed: no value after add")
        return False, None
    return True, generation


def read_payload(generation):
    """(ok, payload or None) of this generation."""
    try:
        return True, _store().get(payload_key(generation))
    except Exception as exc:
        _warn("read", exc)
        return False, None


def write_payload(generation, payload):
    """True when the payload of this generation was stored."""
    try:
        stored = _store().set(payload_key(generation), payload, timeout=LANDING_CACHE_SECONDS)
    except Exception as exc:
        _warn("write", exc)
        return False
    if stored is False:  # django_redis reports a refused write as False
        _logger.warning("Homepage cache write failed: refused")
        return False
    return True


def invalidate_landing_cache():
    """Start a new generation; True on success. A failure is logged and never raised."""
    try:
        stored = _store().set(LANDING_GENERATION_KEY, uuid.uuid4().hex, timeout=None)
    except Exception as exc:
        _warn("invalidation", exc)
        return False
    if stored is False:
        _logger.warning("Homepage cache invalidation failed: refused")
        return False
    return True
