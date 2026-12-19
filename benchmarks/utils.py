from typing import Callable, Optional, Dict, Any, List, Union
from django.contrib.auth.models import User
import hashlib
import logging
import requests
import threading
from functools import wraps
from django.core.cache import caches, cache as default_cache
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import cache_page
from django.views.decorators.gzip import gzip_page
from django.http import JsonResponse, HttpRequest
import time
import pickle
import gzip
import os
import yaml

from benchmarks.context_accounts import reduce_context_accounts

logger = logging.getLogger(__name__)

NEWS_FILE = os.path.join(settings.BASE_DIR, 'news.yaml')


def load_news():
    """Load homepage news entries from ``news.yaml``, newest first.

    Each returned entry is a dict with ``date`` (coerced to ``datetime.date`` or None),
    ``text``, and an optional ``link``. Returns an empty list if the file is missing or invalid.
    """
    if not os.path.exists(NEWS_FILE):
        return []
    try:
        with open(NEWS_FILE, encoding='utf-8') as f:
            raw = yaml.safe_load(f) or []
    except (yaml.YAMLError, OSError) as exc:
        logger.warning(f"Could not load news.yaml: {exc}")
        return []

    from datetime import date
    entries = []
    for item in raw:
        if not isinstance(item, dict) or not item.get('text'):
            continue
        item_date = item.get('date')  # yaml parses unquoted YYYY-MM-DD to date
        if not isinstance(item_date, date):
            item_date = None
        slug = item.get('slug')
        benchmarks = item.get('benchmarks') or []
        link = item.get('link')
        if not link and slug and benchmarks:
            link = f'/vision/leaderboard?new={slug}'
        entries.append({
            'date': item_date, 'text': item['text'], 'link': link,
            'slug': slug, 'benchmarks': benchmarks,
            'leaderboard_default': item.get('leaderboard_default', True),
        })
    return entries


TESTIMONIALS_FILE = os.path.join(settings.BASE_DIR, 'testimonials.yaml')
TESTIMONIAL_PHOTO_DIR = 'benchmarks/img/testimonials'
TESTIMONIAL_QUOTE_LIMIT = 280
TESTIMONIAL_TEXT_FIELDS = ('name', 'institution', 'quote', 'role', 'photo', 'link')
_ALLOWED_CONTROL = frozenset('\t\n\r')


def _testimonial_text(item, field, required):
    """The string of ``field`` with spaces collapsed; None when absent or blank.

    Raises ValueError with a fixed reason when the value is not a string after YAML parsing
    (a date, number, list or mapping), cannot be encoded as UTF-8 (a lone surrogate), or
    holds a control, format, private-use or unassigned character other than tab or newline.
    """
    import unicodedata

    value = item.get(field)
    if value is None:
        if required:
            raise ValueError(f"missing {field}")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} is not text")
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError(f"{field} is not valid text") from None
    if any(unicodedata.category(char)[0] == 'C' and char not in _ALLOWED_CONTROL
           for char in value):
        raise ValueError(f"{field} holds an invisible or control character")
    text = " ".join(value.split())
    if not text:
        if required:
            raise ValueError(f"missing {field}")
        return None
    return text


def _testimonial_photo(photo):
    """The static path of a photo file name, or (None, reason) when it may not be used.

    The file must be a regular file directly inside the photo folder after the path is
    resolved: no folder part, no hidden name, no symbolic link.
    """
    if '/' in photo or '\\' in photo or photo.startswith('.'):
        return None, "photo is not a plain file name"
    folder = os.path.realpath(os.path.join(settings.BASE_DIR, 'static', TESTIMONIAL_PHOTO_DIR))
    path = os.path.join(folder, photo)
    if os.path.islink(path):
        return None, "photo is a symbolic link"
    resolved = os.path.realpath(path)
    if os.path.dirname(resolved) != folder or not os.path.isfile(resolved):
        return None, "photo file not found"
    return f"{TESTIMONIAL_PHOTO_DIR}/{photo}", None


def _testimonial_link(link):
    """True when ``link`` is an http or https address with a host; never raises."""
    from urllib.parse import urlsplit
    try:
        parsed = urlsplit(link)
        return parsed.scheme.lower() in ('http', 'https') and bool(parsed.netloc)
    except ValueError:
        return False


def _testimonial(item):
    """One valid homepage quote from a ``testimonials.yaml`` entry; ValueError names the reason.

    Every text field is checked before anything else. Problems with the optional ``photo``
    and ``link`` drop that field and are returned as warnings; the entry itself stays.
    """
    from benchmarks.public_names import initials, public_display_name

    if not isinstance(item, dict):
        raise ValueError("not a mapping")
    if item.get('consent') is not True and str(item.get('consent')).strip().lower() != 'yes':
        raise ValueError("no consent: yes")
    text = {field: _testimonial_text(item, field, required=field in ('name', 'institution', 'quote'))
            for field in TESTIMONIAL_TEXT_FIELDS}
    name = public_display_name(text['name'])
    if not name:
        raise ValueError("name may not be shown")
    if len(text['quote']) > TESTIMONIAL_QUOTE_LIMIT:
        raise ValueError(f"quote longer than {TESTIMONIAL_QUOTE_LIMIT} characters")

    problems = []
    photo = None
    if text['photo']:
        photo, problem = _testimonial_photo(text['photo'])
        if problem:
            problems.append(problem)
    link = text['link']
    if link and not _testimonial_link(link):
        problems.append("link is not an http or https address")
        link = None

    entry = {
        'quote': text['quote'], 'name': name, 'institution': text['institution'],
        'role': text['role'], 'photo': photo, 'link': link, 'initials': initials(name),
    }
    return entry, problems


def _parse_testimonials(data):
    """The valid entries of the bytes of ``testimonials.yaml``; raises on a file-level error."""
    raw = yaml.safe_load(data.decode('utf-8')) or []
    if not isinstance(raw, list):
        raise ValueError("the top level is not a list")

    entries = []
    for index, item in enumerate(raw):
        try:
            entry, problems = _testimonial(item)
        except ValueError as exc:
            logger.warning("Skipped testimonials.yaml entry %d: %s", index, exc)
            continue
        for problem in problems:
            logger.warning("testimonials.yaml entry %d: %s", index, problem)
        entries.append(entry)
    return entries


TESTIMONIALS_MAX_BYTES = 256 * 1024
_testimonials_memo = {}
_testimonials_lock = threading.Lock()


def load_testimonials():
    """Load the homepage quotes from ``testimonials.yaml``, in file order. Never raises.

    Each call reads the bytes of the file (at most TESTIMONIALS_MAX_BYTES; a larger file gives
    an empty list and a warning) and compares their SHA-256 digest with the memo of this
    process: the same content is not parsed again, other content is, whatever the file's
    modification time and size. A missing or unreadable file gives an empty list and clears
    the memo. The memo holds only validated entries with consent (or an empty list for
    content that could not be parsed); it is not shared between processes. Callers get copies.

    Each returned entry is a dict with ``quote``, ``name`` (passed through
    ``public_display_name``), ``institution``, ``initials``, and ``role``, ``photo`` (a static
    path) and ``link`` (http or https), each None when absent. An invalid entry is skipped with
    a warning that names its index and a fixed reason, never its content. A missing file gives
    an empty list; any error while the file is read, parsed or checked (broken YAML, a
    malformed date such as 2026-19-52) gives an empty list and one warning.
    """
    path = TESTIMONIALS_FILE
    with _testimonials_lock:
        try:
            with open(path, 'rb') as f:
                data = f.read(TESTIMONIALS_MAX_BYTES + 1)
        except FileNotFoundError:
            _testimonials_memo.pop(path, None)
            return []
        except Exception as exc:
            _testimonials_memo.pop(path, None)
            logger.warning("Could not load testimonials.yaml: %s", type(exc).__name__)
            return []
        if len(data) > TESTIMONIALS_MAX_BYTES:
            _testimonials_memo.pop(path, None)
            logger.warning("Could not load testimonials.yaml: %s", "FileTooLarge")
            return []
        digest = hashlib.sha256(data).digest()
        memo = _testimonials_memo.get(path)
        if memo is None or memo[0] != digest:
            try:
                entries = _parse_testimonials(data)
            except Exception as exc:
                logger.warning("Could not load testimonials.yaml: %s", type(exc).__name__)
                entries = []
            memo = (digest, entries)
            _testimonials_memo[path] = memo
    return [dict(entry) for entry in memo[1]]


def cache_page_for_public_only(timeout: int, key_prefix: Optional[str] = None):
    """
    Cache decorator that only caches public leaderboard requests.
    Profile views (user_view=true) bypass the cache entirely.

    Args:
        timeout: Cache timeout in seconds
        key_prefix: Optional page-cache key prefix; change it to drop pages cached before
    """
    def decorator(view_func):
        # Gzip before caching so cache hits skip re-compressing the response.
        cached_view = cache_page(timeout, key_prefix=key_prefix)(gzip_page(view_func))

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            # Check if this is a user-specific view
            user_view = request.GET.get('user_view', 'false').lower() == 'true'

            if user_view and request.user.is_authenticated:
                # Profile view - skip page cache, call view directly
                return view_func(request, *args, **kwargs)
            else:
                # Public view - use cached version
                return cached_view(request, *args, **kwargs)

        return wrapper
    return decorator

def cache_page_for_anonymous(timeout: int):
    """Gzipped page cache for anonymous visitors; logged-in users always get a fresh render."""
    def decorator(view_func):
        cached_view = cache_page(timeout)(gzip_page(view_func))

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if request.user.is_authenticated:
                return view_func(request, *args, **kwargs)
            return cached_view(request, *args, **kwargs)
        return wrapper
    return decorator

# Compression utilities for cache
def compress_data(data: Any) -> bytes:
    """Compress data using pickle + gzip for cache storage"""
    pickled_data = pickle.dumps(data, protocol=pickle.HIGHEST_PROTOCOL)
    return gzip.compress(pickled_data, compresslevel=6)

def decompress_data(compressed_data: bytes) -> Any:
    """Decompress cached data"""
    pickled_data = gzip.decompress(compressed_data)
    return pickle.loads(pickled_data)

def estimate_size(obj: Any) -> int:
    """Estimate object size in bytes for logging"""
    try:
        return len(pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL))
    except Exception:
        return 0

# Cache utility functions and decorators
# Part of every context cache key. Change it when the cached content changes shape, so that
# entries written by older code are never read; they expire after their timeout.
# "accounts1": user, owner and submitter of the model rows hold only id, display_name and
# email (migration 0037 and benchmarks.context_accounts).
CONTEXT_KEY_VERSION = "accounts1"


def cache_get_context(timeout=24 * 60 * 60, key_prefix: Optional[str] = None, use_compression: bool = False) -> Callable:
    """
    Decorator that caches get_context-like functions in Redis under a versioned key prefix.
    
    Args:
        timeout (int): Cache timeout in seconds. Defaults to 24 hours.
        key_prefix (Optional[str]): Additional prefix to namespace cache keys for different pages/views.
        use_compression (bool): Whether to compress cached data. Defaults to False for backward compatibility.
    """
    def decorator(func):  # Take function to be decorated (i.e., get_context)
        @wraps(func)  # Preserving original function's metadata attributes
        def wrapper(
            user: Optional[User] = None,
            domain: str = "vision",
            benchmark_filter: Optional[str] = None,
            model_filter: Optional[str] = None,
            show_public: bool = False,
            force_user_cache: bool = False,
            **kwargs  # Accept any additional parameters
        ) -> Dict[str, Any]:
            """
            Wrapper function that implements the caching logic.
            
            Args:
                user (Optional[User]): The user requesting the context, if any
                domain (str): The domain to get context for (e.g. "vision", "language")
                benchmark_filter (Optional[str]): Filter to apply to benchmarks
                model_filter (Optional[str]): Filter to apply to models
                show_public (bool): Whether to show only public data
                force_user_cache (bool): Force user-specific caching even when show_public=True
            
            Returns:
                Dict[str, Any]: The context dictionary containing models, benchmarks, and other data
            """
            # Try to use Redis cache if available, otherwise fall back to default cache
            try:
                cache_backend = caches["redis"]
            except Exception as e:
                cache_backend = default_cache
                if os.getenv("DJANGO_ENV") != "test":
                    logger.warning(f"Redis/Valkey cache not available for domain {domain}, using LocMemCache: {e}")

            # Grab or initialize version
            version_key = f"cache_version_{domain}"
            cache_version = cache_backend.get(version_key, 1)
            
            # Generate key prefix - include custom key_prefix if provided
            base_parts = []
            if key_prefix:
                base_parts.append(key_prefix)
            
            # Determine caching strategy based on user context and force_user_cache
            if show_public and not force_user_cache and not user:
                # (CASE 1: Global public data) Use global cache for anonymous public views
                key_parts = base_parts + ['global', domain, 'public', f'v{cache_version}']
            elif user:
                # (CASE 2: User-specific data) Always use user-specific cache when user is present
                # This includes both user-only views and user+public views (profile toggle)
                cache_type = 'forced' if force_user_cache else 'normal'
                key_parts = base_parts + ['user', domain, str(user.id), str(show_public), cache_type, f'v{cache_version}']
            else:
                # (CASE 3: No caching) Neither public nor user-specific
                return func(user=user, domain=domain, benchmark_filter=benchmark_filter, 
                          model_filter=model_filter, show_public=show_public, force_user_cache=force_user_cache, **kwargs)
            
            # Profile view renders an extra column, so it must not share a key with a plain user view
            if kwargs.get('is_profile_view'):
                key_parts.append("profile")

            # Add filters to key prefix
            if benchmark_filter:
                key_parts.append("bench_filtered")
            if model_filter:
                key_parts.append("model_filtered")

            # Generate SHA256 hash for key prefix
            fingerprint = hashlib.sha256('_'.join(key_parts).encode()).hexdigest()
            
            # Include key_prefix in visible cache key structure if provided
            if key_prefix:
                cache_key = f"{domain}:{key_prefix}:{CONTEXT_KEY_VERSION}:v{cache_version}:{fingerprint}"
            else:
                cache_key = f"{domain}:{CONTEXT_KEY_VERSION}:v{cache_version}:{fingerprint}"
            
            # Add compression suffix to cache key if using compression
            if use_compression:
                cache_key += ":gzip"
            
            # Try to get cached result
            try:
                cached_result = cache_backend.get(cache_key)
                if cached_result is not None:
                    logger.debug(f"Cache hit for {cache_key}")

                    # Decompress if needed
                    if use_compression and isinstance(cached_result, bytes):
                        try:
                            decompressed_result = decompress_data(cached_result)
                            return decompressed_result
                        except Exception as e:
                            logger.warning(f"Failed to decompress cache data: {e}, falling back to function call")
                            # Fall through to recalculate
                    else:
                        return cached_result
            except Exception as e:
                logger.error(f"Cache GET error {cache_backend}: {e}")

            # If no cache found, calculate result
            logger.debug(f"Cache miss for key: {cache_key}")
            func_start = time.time()
            result = func(user=user, domain=domain, benchmark_filter=benchmark_filter,
                        model_filter=model_filter, show_public=show_public, force_user_cache=force_user_cache, **kwargs)
            func_end = time.time()
            logger.debug(f"Context execution took {func_end - func_start:.3f}s")
            
            
            # Store result in cache, with the account JSON of the model rows reduced first
            try:
                reduce_context_accounts(result)
                if use_compression:
                    # Compress the data before storing
                    compress_start = time.time()
                    compressed_result = compress_data(result)
                    compress_end = time.time()

                    compressed_size = len(compressed_result)
                    original_size = estimate_size(result)
                    compression_ratio = compressed_size / original_size if original_size > 0 else 1.0

                    logger.debug(f"Compressed cache {original_size / (1024 * 1024):.2f} MB -> {compressed_size / (1024 * 1024):.2f} MB "
                              f"(ratio: {compression_ratio:.2f}, time: {compress_end - compress_start:.3f}s)")

                    cache_backend.set(cache_key, compressed_result, timeout)
                else:
                    cache_backend.set(cache_key, result, timeout)
                    
                logger.debug(f"[CACHE SET] {cache_key}")
            except Exception as e:
                logger.warning(f"Cache SET error ({cache_backend}): {e}")
            return result
        return wrapper
    return decorator

def invalidate_domain_cache(domain: str = "vision", preserve_sessions: bool = True) -> dict:
    """
    Invalidates all cache keys for a specific domain and increments the version from
    Redis if available; otherwise only bump
    """ 
    version_key = f"cache_version_{domain}"
    
    # Try to use Redis cache if available, otherwise fall back to default cache
    try:
        cache_backend = caches["redis"]
        client        = cache_backend.client.get_client(write=True)
    except Exception:
        cache_backend = default_cache
        client        = None
        logger.warning("Redis cache unavailable, version will bump but old keys will not be purged")

    # Always bump the domain version (for cache key versioning)
    current_version = cache_backend.get(version_key, 1)
    new_version = current_version + 1
    cache_backend.set(version_key, new_version)

    # If Redis client is unavailable, return warning but still bump version
    if not client:
        return {
            "status": "warning",
            "message": "Redis client unavailable, version bumped but keys not purged",
            "version": new_version
        }

    cache_patterns = [
        f"*:{domain}:*",           # All keys containing this domain
        f"*cache_page*{domain}*",  # Page caches for this domain
        "*cache_page*",         # Django page caches
        "*cache_header*",       # Django cache_page header entries (companion to cache_page body)
        "*compressor*",         # Django compressor caches
        "*django_compressor*",  # Django compressor alternative pattern
        "*cache_version*",      # Cache version keys (prefixed by django-redis KEY_PREFIX)
        "*leaderboard*",        # Leaderboard-specific caches
        "*index*",              # Index/profile caches
        "*models*",             # Model-related caches
        "*compare*",            # Comparison caches
        f"*:user:{domain}:*",      # User-specific caches for this domain
        f"*user_*:{domain}:*",     # Alternative user cache format
        f"*:{domain}:*:user_*",    # User caches with domain prefix
    ] 

    # Clear cache keys and track preserved ones
    deleted_count = 0
    preserved_sessions = 0
    preserved_keys = []
    total_keys = len(list(client.scan_iter(match="*", count=1000)))

    # First, collect all keys that match our patterns
    matching_keys = set()
    for pattern in cache_patterns:
        for key in client.scan_iter(match=pattern, count=100):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else str(key)
            matching_keys.add(key_str)

    # Process each matching key
    for key_str in matching_keys:
        # Preserve sessions if requested
        if preserve_sessions and ('session' in key_str.lower() or key_str.startswith('django.contrib.sessions')):
            preserved_sessions += 1
            # Add preserved key
            preserved_keys.append(f"SESSION: {key_str}")
            continue

        try:
            # Delete key that is not supposed to be preserved
            client.delete(key_str)
            deleted_count += 1
        except Exception as e:
            logger.warning(f"Error deleting cache key {key_str}: {e}")
            preserved_keys.append(f"ERROR: {key_str}")

    # Find keys that weren't matched by any pattern (these are the "other" preserved keys)
    # We now record this so we can explore any stray keys that are not being cleared.
    all_keys = set()
    for key in client.scan_iter(match="*", count=1000):
        key_str = key.decode('utf-8') if isinstance(key, bytes) else str(key)
        all_keys.add(key_str)
    
    unmatched_keys = all_keys - matching_keys
    for key_str in unmatched_keys:
        if not ('session' in key_str.lower() or key_str.startswith('django.contrib.sessions')):
            preserved_keys.append(f"UNMATCHED: {key_str}")

    logger.info(f"Deleted {deleted_count} cache keys for domain '{domain}' (including user-specific caches)")
    if preserved_keys:
        logger.info(f"Preserved keys: {preserved_keys[:10]}")  # Log first 10
    
    return {
        "status": "success",
        "domain": domain,
        "version": new_version,
        "keys_deleted": deleted_count,
        "total_keys": total_keys,
        "preserved_keys": total_keys - deleted_count,
        "preserved_sessions": preserved_sessions if preserve_sessions else None,
        "preserved_key_samples": preserved_keys[:10],  # Return first 10 preserved keys
        "message": f"Cleared {deleted_count} cache keys including user-specific caches" + 
                  (f", preserved {preserved_sessions} sessions" if preserve_sessions and preserved_sessions > 0 else "")
    }



@csrf_exempt
@require_http_methods(["GET", "POST"])
def refresh_cache(request: HttpRequest, domain: str = "vision") -> JsonResponse:
    """
    Endpoint to manually trigger cache refresh for leaderboard data.
    Can be called via Jenkins job with proper authentication token or URL visit

    
    Usage:
    - POST /benchmarks/refresh_cache/vision/?token=your_secret_token
    - GET /benchmarks/refresh_cache/vision/?token=your_secret_token&preserve_sessions=false

    Request Args:
        domain: The domain to refresh cache for (e.g., "vision", "language")
        token: Token to authenticate request
        preserve_sessions: oolean whether to preserve sessions (default: true)
    """
    # Extract hostname from request without port
    hostname = request.get_host().split(':')[0]

    # For debugging - show token info
    if settings.DEBUG and request.GET.get('show_token') == 'true' and hostname in ['localhost', '127.0.0.1']:
        return JsonResponse({
            "token": settings.CACHE_REFRESH_TOKEN,
            "note": "Use this token in the 'token' parameter to refresh the cache",
            "preserve_sessions": "Add &preserve_sessions=false to allow session deletion (default: true)"
        })
    
    # Check for valid token
    token = request.GET.get('token')
    if token != settings.CACHE_REFRESH_TOKEN:
        logger.warning(f"Invalid token attempt for cache refresh: {domain}")
        return JsonResponse({
            "status": "error", 
            "message": "Invalid authentication token"
        }, status=403)
    
    # Check if preserve_sessions parameter is provided (default to True for safety)
    preserve_sessions = request.GET.get('preserve_sessions', 'true').lower() == 'true'
    
    # Clear cache (now includes user-specific caches by default)
    result = invalidate_domain_cache(domain=domain, preserve_sessions=preserve_sessions)
    # The homepage entry matches none of the patterns above; it never raises.
    from benchmarks.home_cache import invalidate_landing_cache
    invalidate_landing_cache()
    
    if result["status"] != "success":
        return JsonResponse(result, status=500 if result["status"] == "error" else 200)
    
    # Rebuild the leaderboard cache immediately
    try:
        from benchmarks.views.leaderboard import get_ag_grid_context
        logger.info(f"Rebuilding public leaderboard cache for domain '{domain}' after cache clear")
        public_context = get_ag_grid_context(domain=domain, show_public=True)
        logger.info(f"Cache rebuild completed for domain '{domain}'")
        rebuild_success = True
    except Exception as e:
        logger.error(f"Error rebuilding cache: {e}")
        rebuild_success = False
    
    return JsonResponse({
        "status": "success", 
        "domain": result["domain"],
        "version": result["version"],
        "keys_deleted": result["keys_deleted"],
        "total_keys": result["total_keys"],
        "preserved_keys": result["preserved_keys"],
        "preserved_sessions": result.get("preserved_sessions"),
        "preserved_key_samples": result["preserved_key_samples"],
        "rebuilt": rebuild_success,
        "message": f"{result['message']}. " + 
                  ("Rebuilt public leaderboard cache." if rebuild_success else "Cache rebuild failed.")
    })


# Process-local lock so concurrent triggers don't both kick off recompute.
_score_trends_lock = threading.Lock()


@csrf_exempt
@require_http_methods(["POST"])
def refresh_score_trends(request: HttpRequest, domain: str = "vision") -> JsonResponse:
    """Token-gated trigger for the ``recompute_score_trends`` management command.

    Runs the command in a daemon thread so the request returns immediately.
    Reuses ``settings.CACHE_REFRESH_TOKEN`` (the same token as ``refresh_cache``).

    Usage:
        POST /benchmarks/refresh_score_trends/vision/?token=...&mode=latest
        POST /benchmarks/refresh_score_trends/vision/?token=...&mode=backfill&since=2024-01
    """
    if request.GET.get('token') != settings.CACHE_REFRESH_TOKEN:
        logger.warning(f"Invalid token attempt for score-trend refresh: {domain}")
        return JsonResponse({"status": "error", "message": "Invalid authentication token"}, status=403)

    mode = request.GET.get('mode', 'latest')
    if mode not in ('latest', 'backfill'):
        return JsonResponse({"status": "error", "message": f"invalid mode={mode}"}, status=400)
    since = request.GET.get('since')

    if not _score_trends_lock.acquire(blocking=False):
        return JsonResponse({"status": "already_running", "domain": domain}, status=409)

    def _run():
        try:
            from django.core.management import call_command
            kwargs = {'domain': domain, 'mode': mode}
            if since:
                kwargs['since'] = since
            logger.info(f"recompute_score_trends start domain={domain} mode={mode} since={since}")
            call_command('recompute_score_trends', **kwargs)
            logger.info(f"recompute_score_trends done domain={domain}")
        except Exception:
            logger.exception("recompute_score_trends failed")
        finally:
            _score_trends_lock.release()

    threading.Thread(target=_run, daemon=True).start()

    return JsonResponse({
        "status": "started",
        "domain": domain,
        "mode": mode,
        "since": since,
    }, status=202)


def trigger_recache(domain: str = "vision", rebuild: bool = True, base_url: str = "http://localhost:8000") -> dict:
    """
    Trigger cache refresh via code. Not used in production.
    
    Args:
        domain: The domain to refresh cache for (e.g., "vision", "language")
        rebuild: Whether to rebuild the cache immediately
        base_url: Base URL of the application
        
    Returns:
        Dict: The response JSON
    """    
    token = settings.CACHE_REFRESH_TOKEN
    url = f"{base_url}/refresh_cache/{domain}/"
    params = {"token": token, "rebuild": str(rebuild).lower()}
    
    try:
        response = requests.post(url, params=params)
        return response.json()
    except Exception as e:
        logger.error(f"Error triggering cache refresh: {str(e)}")
        return {"status": "error", "message": str(e)} 
    
@require_http_methods(["GET"])
def show_token(request: HttpRequest) -> JsonResponse:
    """
    Debug view to show the current token and optionally test Redis.
    Available in DEBUG mode on localhost, or on staging with proper authentication.
    """
    hostname = request.get_host().split(':')[0]

    # Allow on localhost in DEBUG mode, or on staging with token authentication
    is_localhost = hostname in ['localhost', '127.0.0.1'] and settings.DEBUG
    is_staging_with_token = 'staging' in hostname.lower() and request.GET.get('token') == settings.CACHE_REFRESH_TOKEN
    
    if not (is_localhost or is_staging_with_token):
        return JsonResponse({"error": "Only available in DEBUG mode on localhost, or on staging with valid token"}, status=403)

    response_data = {
        "environment": "localhost" if is_localhost else "staging",
        "token": settings.CACHE_REFRESH_TOKEN if is_localhost else "***hidden token***"
    }
    
    # Use /debug/show_token/?test_redis=true to test Redis
    if request.GET.get('test_redis') == 'true':
        try:
            import time
            
            redis_cache = caches['redis']
            
            # Test SET
            start = time.time()
            redis_cache.set('debug_test_key', 'debug_test_value', 30)
            set_time = time.time() - start
            
            # Test GET
            start = time.time()
            result = redis_cache.get('debug_test_key')
            get_time = time.time() - start
            
            response_data.update({
                "redis_status": "success" if result == 'debug_test_value' else "failed",
                "redis_set_time": f"{set_time:.3f}s",
                "redis_get_time": f"{get_time:.3f}s",
                "redis_result": result,
                "redis_backend": str(redis_cache.__class__)
            })
        except Exception as e:
            response_data.update({
                "redis_status": "error",
                "redis_error": str(e)
            })

    return JsonResponse(response_data)


