"""Homepage community activity: the numbers row, "New in the last 30 days" and the blog teaser.

``landing_context()`` calls ``build_activity(now, ...)`` inside the landing cache. The
functions that turn rows into context take ``now`` (an aware datetime) so tests can fix the
date. Windows are rolling: the last 7 days and the last 30 days before ``now``, start
inclusive, rows later than ``now`` left out.

Sources
- Visibility and submitters: ``current_public_models`` reads the current ``Model.public``
  and the current submitter id, display name and email together; the name passes
  ``public_display_name`` there and the email goes no further. Every model listed or
  counted is public now; no submitter data comes from the materialized view.
- Models: rows of ``mv_final_model_context`` in the window (``timestamp`` is the submission
  time) whose model is public now.
- Benchmarks: ``news.yaml`` entries that list ``benchmarks`` (an announced benchmark
  family), by entry date. No database query.
- New submitters: submitters of the models above whose earliest submission
  (``brainscore_submission``) falls in the window.
- Blog: ``benchmarks.views.blog.load_blog_posts`` (files, no database).

Queries: 2 here (window models, earliest submissions), plus the visibility query that
``landing_context`` shares with the PR 582 lists. No email or email domain is read here
except inside ``current_public_models``, for the name rule.
"""
import logging
import re
from datetime import timedelta, timezone

from django.db.models import Min

from benchmarks.models import FinalModelContext, Model, Submission
from benchmarks.public_names import public_display_name


_logger = logging.getLogger(__name__)

# The account that runs automatic submissions; it is not a participant.
SERVICE_ACCOUNT_ID = 2
# At most this many cards of each kind in "New in the last 30 days".
NEW_ITEMS_SHOWN = 4
# The target of "View all models" in the feed; both "View all N new ..." links use it.
LEADERBOARD_URL = "/vision/leaderboard/"
# Rolling windows: from now - WEEK (or WINDOW), inclusive, to now; later rows do not count.
WEEK = timedelta(days=7)
WINDOW = timedelta(days=30)
BLOG_POSTS_SHOWN = 3
BLOG_SUMMARY_CHARS = 180


def _plural(count, singular, plural):
    return singular if count == 1 else plural


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def current_public_models():
    """Current visibility and submitters: {model id: (submitter id, public name or None)} for
    every model whose ``Model.public`` is true now, from the current Model -> Submission ->
    User rows. The materialized view keeps the flag and the submitter data of its last
    refresh; every homepage list and count is filtered, grouped and named through this map,
    so a model made private, a renamed submitter or a changed email shows at once on the
    next cold build. The name is the result of ``public_display_name`` with the current
    email; the email does not leave this function. One query."""
    rows = Model.objects.filter(public=True).values_list(
        "id", "submission__submitter_id", "submission__submitter__display_name",
        "submission__submitter__email")
    return {
        model_id: (submitter_id, public_display_name(name, email if isinstance(email, str) else None))
        for model_id, submitter_id, name, email in rows
    }


def recent_public_models(since, until, current):
    """Models of every domain submitted from ``since`` up to ``until`` (inclusive), newest
    first, that are public now (``current``, see ``current_public_models``). Submitter id
    and name come from ``current``, not from the view row."""
    rows = (
        FinalModelContext.objects.filter(timestamp__gte=since, timestamp__lte=until)
        .order_by("-timestamp")
        .values("model_id", "name", "domain", "timestamp")
    )
    models = []
    for row in rows:
        if row["model_id"] not in current:
            continue
        submitter_id, name = current[row["model_id"]]
        models.append({
            "id": row["model_id"],
            "name": row["name"],
            "domain": row["domain"],
            "timestamp": _aware(row["timestamp"]),
            "submitter_id": submitter_id,
            "submitter": name,
        })
    return models


def first_submissions(submitter_ids):
    """Earliest submission time of each of ``submitter_ids``."""
    ids = sorted({identifier for identifier in submitter_ids if isinstance(identifier, int)})
    if not ids:
        return {}
    rows = (Submission.objects.filter(submitter_id__in=ids)
            .values("submitter_id").annotate(first=Min("timestamp")))
    return {row["submitter_id"]: _aware(row["first"]) for row in rows}


_ADDED = re.compile(r"\s+benchmarks?\s+added\.?$", re.IGNORECASE)
_LEADERBOARD_LINK = re.compile(r"^/([a-z]+)/leaderboard(?:[/?#]|$)")


def _in_window(timestamp, since, now):
    return timestamp is not None and since <= timestamp <= now


def benchmark_news(news, since, until):
    """``news.yaml`` entries that announce benchmarks, dated from the UTC date of ``since``
    to the UTC date of ``until`` (both inclusive), newest first."""
    first_day = since.astimezone(timezone.utc).date()
    last_day = until.astimezone(timezone.utc).date()
    entries = [
        entry for entry in news
        if entry.get("benchmarks") and entry.get("date") and first_day <= entry["date"] <= last_day
    ]
    return sorted(entries, key=lambda entry: entry["date"], reverse=True)


def activity_stats(models, benchmarks, now):
    """The numbers row: a list of dict(value: int, label: str, link: str | None).

    Models: "N new models in the last 7 days" when N > 0, and "M new models in the last
    30 days" when M is larger than N. Benchmarks: ``news.yaml`` entries of the last 30 days.
    An item whose value is 0 is left out, so the row is empty when all are 0.
    """
    week = sum(1 for model in models if _in_window(model["timestamp"], now - WEEK, now))
    month = sum(1 for model in models if _in_window(model["timestamp"], now - WINDOW, now))
    recent_benchmarks = benchmark_news(benchmarks, now - WINDOW, now)

    stats = []
    if week:
        stats.append({"value": week, "link": None, "label": _plural(
            week, "new model in the last 7 days", "new models in the last 7 days")})
    if month > week:
        stats.append({"value": month, "link": None, "label": _plural(
            month, "new model in the last 30 days", "new models in the last 30 days")})
    if recent_benchmarks:
        count = len(recent_benchmarks)
        stats.append({"value": count, "link": recent_benchmarks[0].get("link"), "label": _plural(
            count, "new benchmark in the last 30 days", "new benchmarks in the last 30 days")})
    return stats


def _domain_of_link(url):
    """The domain of a leaderboard link ("/vision/leaderboard?new=x" -> "vision"), else None."""
    match = _LEADERBOARD_LINK.match(url or "")
    return match.group(1) if match else None


def _benchmark_item(entry):
    name = _ADDED.sub("", entry["text"]).strip() or entry["text"]
    url = entry.get("link")
    return {"kind": "benchmark", "name": name, "domain": _domain_of_link(url), "url": url,
            "date": entry["date"]}


def _model_item(model):
    return {"kind": "model", "name": model["name"], "domain": model["domain"],
            "url": f"/model/{model['domain']}/{model['id']}", "date": model["timestamp"].date()}


def new_this_month(models, benchmarks, firsts, now, feed_ids=frozenset()):
    """The "New in the last 30 days" section (context key ``new_this_month``), or {} when
    it has nothing to show.

    Items of the window ``now - 30 days`` to ``now``, as one list of equal cards:
    benchmark families of ``news.yaml`` first, then public models, newest first inside
    each kind, at most NEW_ITEMS_SHOWN of each kind. Models that the "New model
    submissions" feed already shows are left out. When more models (or benchmarks) exist
    than are shown, ``more_models`` (``more_benchmarks``) holds the count of the window and
    the link of "View all N new models": LEADERBOARD_URL, the target of "View all models".
    A benchmark's domain comes from its leaderboard link; None when the link has none.

    First-time submitters (earliest submission inside the window, at least one public model
    in it, not the service account) form one line under the cards. A submitter whose name
    may not be shown counts in ``contributors_hidden`` ("+N more"); the line shows only
    when at least one name may be shown, so hidden submitters alone do not make a section.
    """
    since = now - WINDOW
    models = [model for model in models if _in_window(model["timestamp"], since, now)]
    shown_models = [model for model in models if model["id"] not in feed_ids]
    new_benchmarks = [_benchmark_item(entry) for entry in benchmark_news(benchmarks, since, now)]

    names, hidden, seen = [], 0, set()
    for model in models:  # newest first, so names keep the order of arrival
        submitter_id = model["submitter_id"]
        if submitter_id in seen or submitter_id == SERVICE_ACCOUNT_ID:
            continue
        if not _in_window(firsts.get(submitter_id), since, now):
            continue
        seen.add(submitter_id)
        if model["submitter"]:
            names.append(model["submitter"])
        else:
            hidden += 1
    if not names:
        hidden = 0

    items = (new_benchmarks[:NEW_ITEMS_SHOWN]
             + [_model_item(model) for model in shown_models[:NEW_ITEMS_SHOWN]])
    total = len(items) + len(names) + hidden
    if not total:
        return {}
    return {
        "title": f"New in the last {WINDOW.days} days",
        "items": items,
        "more_models": ({"count": len(models), "url": LEADERBOARD_URL}
                        if len(shown_models) > NEW_ITEMS_SHOWN else None),
        "more_benchmarks": ({"count": len(new_benchmarks), "url": LEADERBOARD_URL}
                            if len(new_benchmarks) > NEW_ITEMS_SHOWN else None),
        "contributors": names,
        "contributors_hidden": hidden,
        "total": total,
    }


def _summary(text):
    text = " ".join((text or "").split())
    if len(text) <= BLOG_SUMMARY_CHARS:
        return text or None
    cut = text[:BLOG_SUMMARY_CHARS].rsplit(" ", 1)[0].rstrip(",;:.")
    return f"{cut}\u2026"


def blog_teaser(loader=None):
    """The latest BLOG_POSTS_SHOWN posts as dict(title, url, date, summary); [] on failure."""
    try:
        if loader is None:
            from benchmarks.views.blog import load_blog_posts as loader
        posts = list(loader())[:BLOG_POSTS_SHOWN]
        return [
            {"title": post.title, "url": post.get_absolute_url(),
             "date": post.created_at.date() if post.created_at else None,
             "summary": _summary(post.excerpt)}
            for post in posts
        ]
    except Exception as exc:
        _logger.warning("Could not load blog posts for the homepage: %s", type(exc).__name__)
        return []


def empty_activity():
    return {"activity_stats": [], "new_this_month": {}, "blog_posts": []}


def build_activity(now, news, current=None, feed_ids=frozenset()):
    """The context keys activity_stats, new_this_month and blog_posts.

    ``current`` is the map of ``current_public_models`` (read here when None). A database
    failure gives empty activity sections and leaves the blog teaser; the failure is logged
    by type only (a message can hold personal data).
    """
    activity = empty_activity()
    activity["blog_posts"] = blog_teaser()
    try:
        if current is None:
            current = current_public_models()
        models = recent_public_models(now - WINDOW, now, current)
        firsts = first_submissions(model["submitter_id"] for model in models)
    except Exception as exc:
        _logger.warning("Could not build homepage activity data: %s", type(exc).__name__)
        return activity
    activity["activity_stats"] = activity_stats(models, news, now)
    activity["new_this_month"] = new_this_month(models, news, firsts, now, feed_ids)
    return activity
