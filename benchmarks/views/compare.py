import json
from datetime import datetime
from functools import wraps

from django.http import JsonResponse, HttpResponseBadRequest, Http404
from django.shortcuts import render
from django.urls import reverse
from django.middleware.http import ConditionalGetMiddleware
from django.utils.cache import patch_cache_control
from django.utils.decorators import decorator_from_middleware
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET

from .index import get_context, get_datetime_range
from .compare_models import (
    _build_benchmark_domain_map,
    _build_compare_dashboard_payload,
    _build_model_metadata,
    _build_benchmark_url_map,
)
from .model_trends import load_and_build_comparison_trend
from ..models import FinalModelContext
from ..utils import cache_page_for_anonymous, cache_page_for_public_only


def revalidate_in_browser(view_func):
    """Cache-Control max-age=0 and no Expires, so that a browser asks again on each visit.

    Put it outside the page cache: cache_page takes its timeout from a max-age set inside it,
    and sets max-age and Expires to that timeout on the response it returns.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        response = view_func(request, *args, **kwargs)
        patch_cache_control(response, max_age=0)
        if response.has_header('Expires'):
            del response['Expires']
        return response
    return wrapper


# Anonymous visitors share a server copy of the page shell for 5 minutes, as on the explore and
# model pages: the shell names the compressed bundles of the current deploy, and a deploy does
# not clear the cache. refresh_cache also purges it. Logged-in users are not cached. Browsers
# revalidate each visit, so a refresh reaches them as it does through the data endpoint.
@revalidate_in_browser
@cache_page_for_anonymous(timeout=5 * 60)
def view(request, domain: str):
    context = get_context(show_public=True, domain=domain)
    benchmark_domain_map = _build_benchmark_domain_map(context["benchmarks"])
    context["benchmark_domain_map"] = json.dumps(benchmark_domain_map)
    context["model_metadata"] = json.dumps(
        _build_model_metadata(context["models"], domain)
    )
    context["benchmark_url_map"] = json.dumps(
        _build_benchmark_url_map(context["benchmarks"], domain)
    )
    context["compare_dashboard_data_url"] = reverse(f'{domain}-compare-data')
    # The dashboard payload is fetched after the page shell renders. Keep the
    # legacy matrix empty; the dashboard initializes it when the fetch resolves.
    context["comparison_data"] = "[]"
    return render(request, 'benchmarks/compare.html', context)


def _serialized_datetime_range(domain: str):
    datetime_range = get_datetime_range(domain=domain)
    min_timestamp = datetime.fromisoformat(datetime_range["min"])
    max_timestamp = datetime.fromisoformat(datetime_range["max"])
    return {
        "min": datetime_range["min"],
        "max": datetime_range["max"],
        "min_unix": int(min_timestamp.timestamp()),
        "max_unix": int(max_timestamp.timestamp()),
    }


# ETag from the body that is sent (cached or fresh): a browser that has the same
# payload gets 304 instead of the full body; a refreshed payload gets a new ETag.
conditional_get = decorator_from_middleware(ConditionalGetMiddleware)


@require_GET
@conditional_get
@cache_control(max_age=0)  # server cache only; refresh_cache must reach browsers
@cache_page_for_public_only(timeout=7 * 24 * 60 * 60)
def dashboard_data(request, domain: str):
    context = get_context(show_public=True, domain=domain)
    payload = _build_compare_dashboard_payload(
        context["benchmarks"],
        context["models"],
        domain,
        _serialized_datetime_range(domain),
    )
    return JsonResponse(
        payload,
        json_dumps_params={"separators": (",", ":")},
    )


@require_GET
def trend_pair(request, domain: str):
    """JSON for the compare-page overlaid trend. Query: ``mid_a``, ``mid_b``."""
    try:
        mid_a = int(request.GET.get('mid_a', ''))
        mid_b = int(request.GET.get('mid_b', ''))
    except (TypeError, ValueError):
        return HttpResponseBadRequest('mid_a and mid_b must be integer model ids')
    if mid_a == mid_b:
        return JsonResponse({'score': None, 'rank': None})
    # The compare page is public-only; gate the endpoint the same way so it
    # can't be used to read private models' aggregates by id.
    public_ids = set(FinalModelContext.objects
                     .filter(domain=domain, model_id__in=(mid_a, mid_b), public=True)
                     .values_list('model_id', flat=True))
    if mid_a not in public_ids or mid_b not in public_ids:
        raise Http404('unknown or non-public model id')
    return JsonResponse(load_and_build_comparison_trend(mid_a, mid_b, domain))
