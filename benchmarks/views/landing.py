"""Homepage view and its content contract.

The homepage (benchmarks/landing_page.html) is layout only: it includes one partial per
section from benchmarks/templates/benchmarks/home/. A partial holds structure and semantic
class names; colour, type, spacing, radius, shadow and motion come from the design tokens
(static/benchmarks/css/_design_tokens.sass), so a design direction never changes a partial.
Feature work fills a partial and its keys in ``landing_context()``; it does not edit a
skin file. A partial marked "optional" renders nothing while its keys are absent or empty.

Partial                 Context keys and types
----------------------  --------------------------------------------------------------------
_home_hero              none
_home_activity          news_items: list[dict(text: str, link: str | None, date: date | None,
                            kind: str)], first 3 shown;
                        recent_models: list[model summary] (see below), the 4 newest
                            vision models that are public now, none later than now;
                        activity_stats (optional, the numbers row at the top):
                            list[dict(value: int, label: str, link: str | None)]; the label
                            follows the number ("3" + "new models in the last 7 days")
_home_onboarding        none (sits beside _home_activity in the opening row)
_home_new_this_month    optional. new_this_month: dict(title: str ("New in the last 30
                            days"), items: list[dict(kind: "benchmark" | "model",
                            name: str, domain: str | None, url: str | None, date: date)],
                            one grid of equal cards, benchmarks first, then models, newest
                            first inside each kind, at most 4 of each;
                            more_models, more_benchmarks: dict(count: int, url: str) | None,
                            the header link "View all N new models" ("... benchmarks")
                            when more exist than are shown;
                            contributors: list[str] (first-time submitters, one line under
                            the cards), contributors_hidden: int (first-time submitters
                            without a public name: "+N more", or the count alone),
                            total: int), or {} when empty
_home_map               benchmark_space: dict(points: list[dict], variance: list[float],
                            benchmarks: list[str], benchmark_total: int, 0 when the leaf
                            count is unknown), written as JSON
                            for static/benchmarks/js/landing-dashboard.js; hosts
                            _home_leaderboard beside the map
_home_leaderboard       leaderboard_models: list[model summary];
                        public_model_count: int | None; benchmark_count: int | None
_home_compare           none
_home_quotes            optional. quotes: list[dict(quote: str, name: str,
                            institution: str, role: str | None,
                            photo: static path str | None, link: http(s) URL str | None,
                            initials: str)], from testimonials.yaml
                            (benchmarks.utils.load_testimonials), file order; 1 to 3 form
                            a static row, 4 or more rotate
                            (static/benchmarks/js/home-quotes.js). Only when the setting
                            HOME_QUOTES_ENABLED is true (web/settings.py, default False);
                            when it is false the file is not read and quotes is [].
                            Never in the shared landing cache: read on every request,
                            cache hit or miss, through the per-process memo of
                            load_testimonials (keyed by a SHA-256 digest of the file content)
_home_blog              optional. blog_posts: list[dict(title: str, url: str,
                            date: date | None, summary: str | None)]
_home_participate       none

activity_stats, new_this_month and blog_posts come from benchmarks/views/activity.py
(build_activity), computed inside the landing cache (benchmarks/home_cache.py); its
docstrings give the rules (rolling 7- and 30-day windows). Every model in any list or count
is public now (Model.public), not only in the materialized view. A cache failure leaves the
activity sections empty; a database failure leaves every data section empty; the blog
teaser reads files and stays in both cases.

Model summary (``_model_summary``): dict(id: int, name: str, rank: int | None,
score: float | None, timestamp: datetime | None, submitter: str, initials: str).
A person is shown by display name only, never by email address or email domain: submitter
names pass benchmarks.public_names.public_display_name before they enter the cache; a name
that may not be shown becomes "Brain-Score community" with initials "BS".
"""
import logging
import math
from datetime import datetime, timezone

from django.conf import settings
from django.db import DatabaseError
from django.shortcuts import render
from django.views import View

from benchmarks.models import FinalBenchmarkContext, FinalModelContext
from benchmarks.public_names import initials, public_display_name
from benchmarks.utils import load_news, load_testimonials
from benchmarks.home_cache import read_generation, read_payload, write_payload
from benchmarks.views.activity import blog_teaser, build_activity, current_public_models


_logger = logging.getLogger(__name__)

PCA_BENCHMARKS = (
    ("V1", "V1"),
    ("V2", "V2"),
    ("V4", "V4"),
    ("IT", "IT"),
    ("behavior_vision", "Behavior"),
)


def _finite_score(value):
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(score) or score == 0:
        return None
    return score


def _score_lookup(model):
    return {
        score.get("benchmark_type_id"): _finite_score(score.get("score_ceiled"))
        for score in (model.scores or [])
    }


def _completed(model, leaf_ids):
    """Count leaf benchmarks with a numeric score (a score of 0 counts)."""
    scored = set()
    for score in model.scores or []:
        try:
            if math.isfinite(float(score.get("score_ceiled"))):
                scored.add(score.get("benchmark_type_id"))
        except (TypeError, ValueError):
            pass
    return len(scored & leaf_ids)


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    if length <= 1e-12:
        return None
    return [value / length for value in vector]


def _principal_vector(covariance, orthogonal_to=()):
    dimension = len(covariance)
    vector = _normalize([1 / (index + 1) for index in range(dimension)])
    if vector is None:
        return None, 0

    for _ in range(100):
        candidate = [
            sum(covariance[row][column] * vector[column] for column in range(dimension))
            for row in range(dimension)
        ]
        for basis in orthogonal_to:
            projection = sum(candidate[index] * basis[index] for index in range(dimension))
            candidate = [
                candidate[index] - projection * basis[index]
                for index in range(dimension)
            ]
        candidate = _normalize(candidate)
        if candidate is None:
            return None, 0
        if sum(abs(candidate[index] - vector[index]) for index in range(dimension)) < 1e-10:
            vector = candidate
            break
        vector = candidate

    transformed = [
        sum(covariance[row][column] * vector[column] for column in range(dimension))
        for row in range(dimension)
    ]
    eigenvalue = max(0, sum(vector[index] * transformed[index] for index in range(dimension)))
    return vector, eigenvalue


def _orthogonal_vector(dimension, orthogonal_to):
    """Return a deterministic unused axis when a component has zero variance."""
    best = None
    best_length = 0
    for axis in range(dimension):
        candidate = [1 if index == axis else 0 for index in range(dimension)]
        for basis in orthogonal_to:
            projection = sum(candidate[index] * basis[index] for index in range(dimension))
            candidate = [
                candidate[index] - projection * basis[index]
                for index in range(dimension)
            ]
        length = math.sqrt(sum(value * value for value in candidate))
        if length > best_length:
            best = candidate
            best_length = length
    return _normalize(best) if best is not None else None


COMMUNITY_NAME = "Brain-Score community"
COMMUNITY_INITIALS = "BS"


def _submitter_name(model):
    """The public name of the submitter (benchmarks.public_names), or the community label."""
    submitter = model.submitter if isinstance(model.submitter, dict) else {}
    email = submitter.get("email")
    name = public_display_name(submitter.get("display_name"),
                               email if isinstance(email, str) else None)
    return name or COMMUNITY_NAME


def _submitter_initials(name):
    if name == COMMUNITY_NAME:
        return COMMUNITY_INITIALS
    return initials(name) or COMMUNITY_INITIALS


def _model_summary(model):
    scores = _score_lookup(model)
    submitter = _submitter_name(model)
    return {
        "id": model.model_id,
        "name": model.name,
        "rank": model.rank,
        "score": scores.get("average_vision"),
        "timestamp": model.timestamp,
        "submitter": submitter,
        "initials": _submitter_initials(submitter),
    }


def _skip_warning(model, exc):
    # model id and error type only: the message can hold a submitter's text
    _logger.warning("Skipped homepage data of model %s: %s",
                    getattr(model, "model_id", None), type(exc).__name__)


def _model_summaries(models):
    """Summaries of the models that can be summarised; a bad row is skipped, not fatal."""
    summaries = []
    for model in models:
        try:
            summaries.append(_model_summary(model))
        except Exception as exc:
            _skip_warning(model, exc)
    return summaries


def _empty_space(leaf_ids=frozenset()):
    return {"points": [], "variance": [0, 0, 0], "benchmarks": [], "benchmark_total": len(leaf_ids)}


def build_benchmark_space(models, leaf_ids=frozenset()):
    """Project complete high-level vision scores onto three principal components."""
    identifiers = [identifier for identifier, _ in PCA_BENCHMARKS]
    rows = []
    for model in models:
        try:
            scores = _score_lookup(model)
            values = [scores.get(identifier) for identifier in identifiers]
        except Exception as exc:
            _skip_warning(model, exc)
            continue
        if any(value is None for value in values):
            continue
        rows.append((model, values))

    if len(rows) < 3:
        return _empty_space(leaf_ids)

    columns = list(zip(*(values for _, values in rows)))
    means = [sum(column) / len(column) for column in columns]
    deviations = [
        math.sqrt(sum((value - means[index]) ** 2 for value in column) / len(column))
        for index, column in enumerate(columns)
    ]
    standardized = [
        [
            (value - means[index]) / deviations[index] if deviations[index] > 1e-12 else 0
            for index, value in enumerate(values)
        ]
        for _, values in rows
    ]

    dimension = len(identifiers)
    covariance = [
        [
            sum(row[left] * row[right] for row in standardized) / (len(standardized) - 1)
            for right in range(dimension)
        ]
        for left in range(dimension)
    ]
    first, first_value = _principal_vector(covariance)
    second, second_value = _principal_vector(covariance, (first,)) if first else (None, 0)
    if second is None and first is not None:
        second = _orthogonal_vector(dimension, (first,))
    third, third_value = (
        _principal_vector(covariance, (first, second))
        if first and second else (None, 0)
    )
    if third is None and first is not None and second is not None:
        third = _orthogonal_vector(dimension, (first, second))
    if first is None or second is None or third is None:
        return _empty_space(leaf_ids)

    total_variance = sum(covariance[index][index] for index in range(dimension))
    variance = [
        round(100 * value / total_variance, 1) if total_variance > 0 else 0
        for value in (first_value, second_value, third_value)
    ]
    points = []
    for (model, values), row in zip(rows, standardized):
        try:
            summary = _model_summary(model)
            completed = _completed(model, leaf_ids)
        except Exception as exc:
            _skip_warning(model, exc)
            continue
        points.append({
            "id": summary["id"],
            "name": summary["name"],
            "rank": summary["rank"],
            "score": summary["score"],
            "x": round(sum(row[index] * first[index] for index in range(dimension)), 5),
            "y": round(sum(row[index] * second[index] for index in range(dimension)), 5),
            "z": round(sum(row[index] * third[index] for index in range(dimension)), 5),
            "completed": completed,
            "neural": _score_lookup(model).get("neural_vision"),
            "behavior": values[identifiers.index("behavior_vision")],
        })

    return {
        "points": points,
        "variance": variance,
        "benchmarks": [label for _, label in PCA_BENCHMARKS],
        "benchmark_total": len(leaf_ids),
    }


def _update_kind(item):
    text = item.get("text", "").lower()
    if "benchmark" in text:
        return "Benchmark"
    if text.startswith("blog:"):
        return "Story"
    if "compare" in text or "leaderboard" in text or "released" in text:
        return "Platform"
    return "Update"


def _with_current_submitter(model, current):
    """The view row with the current submitter: id and the name that
    ``public_display_name`` already passed with the current email (``current_public_models``).
    The submitter data of the view row (old name, old email) is dropped."""
    submitter_id, name = current
    model.submitter = {"id": submitter_id, "display_name": name}
    return model


def landing_context(now=None):
    """The homepage context. On a cold build every listed or counted model is public now
    (``activity.current_public_models``) and named by its current display name; the feed
    has no row later than ``now``. Cache: benchmarks.home_cache (generations, explicit
    failures, accepted limits)."""
    now = now or datetime.now(timezone.utc)
    news = load_news()
    updates = []
    for item in news[:4]:
        updates.append({**item, "kind": _update_kind(item)})

    context = {
        "comparison_data": "[]",
        "news_items": updates,
        "recent_models": [],
        "leaderboard_models": [],
        "benchmark_space": _empty_space(),
        "public_model_count": None,
        "benchmark_count": None,
        # optional sections: the partials render nothing while these are empty
        "activity_stats": [],
        "new_this_month": {},
        "quotes": [],
        "blog_posts": [],
    }
    # The generation is read before any query (benchmarks.home_cache). When it or the payload
    # cannot be read, the cache is down for this request: build the PR 582 sections, run no
    # activity query, do not write; the activity sections stay empty, the blog reads files.
    cache_ok, generation = read_generation()
    cached_data = None
    if cache_ok:
        cache_ok, cached_data = read_payload(generation)
    if cached_data:
        context.update(cached_data)
        context["quotes"] = _current_quotes()
        return context

    context["quotes"] = _current_quotes()

    try:
        current = current_public_models()
        public_models = [
            _with_current_submitter(model, current[model.model_id])
            for model in FinalModelContext.objects.filter(domain="vision", public=True)
            .order_by("rank")
            if model.model_id in current
        ]
        recent_models = sorted(
            (model for model in public_models if model.timestamp and model.timestamp <= now),
            key=lambda model: model.timestamp, reverse=True,
        )[:4]
        # average_vision holds only the neural and behavioral branches, so this
        # leaves out the engineering benchmarks.
        leaf_ids = set(
            FinalBenchmarkContext.objects.filter(
                domain="vision", visible=True, number_of_all_children=0,
                root_parent="average_vision",
            ).values_list("benchmark_type_id", flat=True)
        )
        recent_summaries = _model_summaries(recent_models)
        dashboard_data = {
            "recent_models": recent_summaries,
            "leaderboard_models": _model_summaries(public_models[:5]),
            "benchmark_space": build_benchmark_space(public_models, leaf_ids),
            "public_model_count": len(public_models),
            "benchmark_count": FinalBenchmarkContext.objects.filter(
                domain="vision", visible=True
            ).count(),
        }
        if cache_ok:
            dashboard_data.update(build_activity(
                now, news, current, {summary["id"] for summary in recent_summaries}))
        else:
            dashboard_data["blog_posts"] = blog_teaser()
        context.update(dashboard_data)
        if cache_ok and not write_payload(generation, dashboard_data):
            # Accepted limit (benchmarks.home_cache): the activity queries of this request
            # ran; its page shows no activity sections, so that an outage does not look like
            # data. The next request fails the generation read and runs no activity query.
            context.update(activity_stats=[], new_this_month={})
    except DatabaseError as exc:
        _logger.warning("Could not build landing dashboard data: %s", type(exc).__name__)
        context["blog_posts"] = blog_teaser()
    return context


def _current_quotes():
    """The quotes of this request, never from the shared cache: the file and the switch
    change only with a deploy, and the shared cache outlives a deploy. Switch off: [] and
    the file is not read. load_testimonials memoises the parsed file inside the process."""
    if not getattr(settings, "HOME_QUOTES_ENABLED", False):
        return []
    try:
        return load_testimonials()
    except Exception as exc:
        _logger.warning("Could not load homepage quotes: %s", type(exc).__name__)
        return []


class LandingPage(View):
    def get(self, request):
        context = landing_context()
        try:
            return render(request, "benchmarks/landing_page.html", context)
        except Exception as exc:
            # last guard: the page must not depend on testimonials.yaml
            if not context.get("quotes"):
                raise
            _logger.warning("Rendered the homepage without quotes: %s", type(exc).__name__)
            context["quotes"] = []
            return render(request, "benchmarks/landing_page.html", context)
