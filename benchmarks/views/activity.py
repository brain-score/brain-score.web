"""Homepage community activity: the numbers row, "New this month" and the blog teaser.

``landing_context()`` calls ``build_activity(now, ...)`` inside the landing cache. The
functions that turn rows into context take ``now`` (an aware datetime) so tests can fix the
date. All month and week boundaries are UTC: "this week" is the 7 days before ``now``,
"this month" starts at 00:00 UTC on the first day of the month of ``now``.

Sources
- Models: public models of every domain in ``mv_final_model_context``; ``timestamp`` is the
  submission time. Its ``submitter`` JSON carries the email, so ``public_display_name`` can
  test the name against it; the email does not leave this module.
- Benchmarks: ``news.yaml`` entries that list ``benchmarks`` (an announced benchmark
  family), by entry date. No database query.
- New submitters: submitters of the public models above whose earliest submission
  (``brainscore_submission``) falls in the period.
- Institutions: see ``count_institutions``. Only an integer leaves this module.
- Blog: ``benchmarks.views.blog.load_blog_posts`` (files, no database).

Queries on a cold homepage: at most 3 (models, earliest submissions, institution hosts).
"""
import logging
import re
from datetime import datetime, timedelta, timezone

from django.db.models import Exists, Min, OuterRef, Value
from django.db.models.functions import Lower, StrIndex, Substr

from benchmarks.models import FinalModelContext, Submission, User
from benchmarks.public_names import public_display_name


_logger = logging.getLogger(__name__)

# The account that runs automatic submissions; it is not a participant.
SERVICE_ACCOUNT_ID = 2
NEW_MODELS_SHOWN = 6
FALLBACK_DAYS = 30
FALLBACK_MINIMUM = 3
BLOG_POSTS_SHOWN = 3
BLOG_SUMMARY_CHARS = 180

# Public mail providers, matched on the first label of the registrable domain
# ("gmail" matches gmail.com, gmail.co.uk) ...
PUBLIC_MAIL_NAMES = frozenset({
    "126", "163", "aliyun", "aol", "daum", "foxmail", "free", "gmail", "gmx", "googlemail",
    "hanmail", "hotmail", "icloud", "laposte", "libero", "live", "mac", "mail", "me", "msn",
    "naver", "orange", "outlook", "pm", "proton", "protonmail", "qq", "rambler", "rediffmail",
    "seznam", "sina", "sohu", "tutanota", "yahoo", "yandex", "yeah", "ymail", "zoho",
})
# ... and providers whose name label alone is too general, matched on the whole domain.
PUBLIC_MAIL_DOMAINS = frozenset({
    "bk.ru", "freenet.de", "inbox.ru", "list.ru", "mail.ru", "o2.pl", "t-online.de",
    "web.de", "wp.pl",
})
# Second-level labels that are a registry suffix under a two-letter country code
# (ox.ac.uk, tsinghua.edu.cn, unimelb.edu.au).
COUNTRY_SECOND_LEVELS = frozenset({"ac", "co", "com", "edu", "gov", "net", "org"})


def month_start(now):
    return now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _plural(count, singular, plural):
    return singular if count == 1 else plural


def registrable_domain(host):
    """The registrable part of a mail host: the last two labels, or the last three when
    the top label is a two-letter country code and the second-level label is one of
    COUNTRY_SECOND_LEVELS. cs.stanford.edu -> stanford.edu, ox.ac.uk -> ox.ac.uk,
    mail.tsinghua.edu.cn -> tsinghua.edu.cn, ethz.ch -> ethz.ch. "" for no host."""
    labels = [label for label in (host or "").strip().strip(".").lower().split(".") if label]
    if len(labels) < 2:
        return ""
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in COUNTRY_SECOND_LEVELS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_public_mail(domain):
    return domain in PUBLIC_MAIL_DOMAINS or domain.split(".")[0] in PUBLIC_MAIL_NAMES


def count_institutions(hosts):
    """Distinct registrable domains of ``hosts`` that are not public mail providers."""
    domains = {registrable_domain(host) for host in hosts}
    return len({domain for domain in domains if domain and not is_public_mail(domain)})


def institution_hosts():
    """Distinct lower-case mail hosts (the part after "@") of participants: active users with
    at least one submission, without the service account, staff and superusers (test and
    team accounts, identified by these flags, not by an address). The database cuts the
    host from the address, so no full address reaches Python."""
    host = Lower(Substr("email", StrIndex("email", Value("@")) + 1))
    return (
        User.objects.filter(is_active=True, is_staff=False, is_superuser=False,
                            email__contains="@")
        .exclude(id=SERVICE_ACCOUNT_ID)
        .filter(Exists(Submission.objects.filter(submitter=OuterRef("pk"))))
        .annotate(host=host)
        .values_list("host", flat=True)
        .distinct()
    )


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def recent_public_models(since, until):
    """Public models of every domain submitted from ``since`` up to ``until``, newest first."""
    rows = (
        FinalModelContext.objects.filter(public=True, timestamp__gte=since, timestamp__lte=until)
        .order_by("-timestamp")
        .values("model_id", "name", "domain", "timestamp", "submitter")
    )
    models = []
    for row in rows:
        submitter = row["submitter"] if isinstance(row["submitter"], dict) else {}
        email = submitter.get("email")
        models.append({
            "id": row["model_id"],
            "name": row["name"],
            "domain": row["domain"],
            "timestamp": _aware(row["timestamp"]),
            "submitter_id": submitter.get("id"),
            "submitter": public_display_name(submitter.get("display_name"),
                                             email if isinstance(email, str) else None),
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


def benchmark_news(news, since, until):
    """``news.yaml`` entries that announce benchmarks, dated from the UTC date of ``since``
    to the UTC date of ``until``, newest first."""
    first_day = since.astimezone(timezone.utc).date()
    last_day = until.astimezone(timezone.utc).date()
    entries = [
        entry for entry in news
        if entry.get("benchmarks") and entry.get("date") and first_day <= entry["date"] <= last_day
    ]
    return sorted(entries, key=lambda entry: entry["date"], reverse=True)


def _benchmark_item(entry):
    name = _ADDED.sub("", entry["text"]).strip() or entry["text"]
    return {"name": name, "url": entry.get("link"), "date": entry["date"]}


def activity_stats(models, benchmarks, institutions, now):
    """The numbers row: a list of dict(value: int, label: str, link: str | None).

    Models: the 7-day count; the month count as well when it is larger, or alone when the
    7-day count is 0. Benchmarks: ``news.yaml`` entries of this month. Institutions: the
    count of ``count_institutions``. An item whose value is 0 is left out.
    """
    start = month_start(now)
    times = [model["timestamp"] for model in models if model["timestamp"] and model["timestamp"] <= now]
    week = sum(1 for timestamp in times if timestamp >= now - timedelta(days=7))
    month = sum(1 for timestamp in times if timestamp >= start)
    month_benchmarks = benchmark_news(benchmarks, start, now)

    stats = []
    if week:
        stats.append({"value": week, "link": None, "label": _plural(
            week, "new model submitted this week", "new models submitted this week")})
    if month > week:
        stats.append({"value": month, "link": None, "label": _plural(
            month, "new model submitted this month", "new models submitted this month")})
    if month_benchmarks:
        count = len(month_benchmarks)
        stats.append({"value": count, "link": month_benchmarks[0].get("link"), "label": _plural(
            count, "new benchmark added this month", "new benchmarks added this month")})
    if institutions:
        stats.append({"value": institutions, "link": None, "label": _plural(
            institutions, "institution participating", "institutions participating")})
    return stats


def _new_items(models, benchmarks, firsts, since, now, feed_ids):
    models = [model for model in models
              if model["timestamp"] and since <= model["timestamp"] <= now]
    shown_models = [model for model in models if model["id"] not in feed_ids]
    new_benchmarks = [_benchmark_item(entry) for entry in benchmark_news(benchmarks, since, now)]

    names, hidden, seen = [], 0, set()
    for model in models:  # newest first, so names keep the order of arrival
        submitter_id = model["submitter_id"]
        if submitter_id in seen or submitter_id == SERVICE_ACCOUNT_ID:
            continue
        first = firsts.get(submitter_id)
        if first is None or not since <= first <= now:
            continue
        seen.add(submitter_id)
        if model["submitter"]:
            names.append(model["submitter"])
        else:
            hidden += 1

    return {
        "models": [
            {"id": model["id"], "name": model["name"], "domain": model["domain"],
             "url": f"/model/{model['domain']}/{model['id']}", "submitter": model["submitter"],
             "date": model["timestamp"].date()}
            for model in shown_models[:NEW_MODELS_SHOWN]
        ],
        "benchmarks": new_benchmarks,
        "contributors": names,
        "contributors_hidden": hidden,
        "total": len(shown_models) + len(new_benchmarks) + len(names) + hidden,
    }


def new_this_month(models, benchmarks, firsts, now, feed_ids=frozenset()):
    """The "New this month" section, or {} when it has nothing to show.

    Items: public models of the period (newest first, at most NEW_MODELS_SHOWN, without the
    models that the "New model submissions" feed already shows), benchmark families of
    ``news.yaml`` and first-time submitters (earliest submission in the period, at least one
    public model, not the service account). A submitter whose name may not be shown counts
    in ``contributors_hidden`` ("+N more").

    Fallback: when the calendar month has fewer than FALLBACK_MINIMUM items in total
    (models, benchmarks and submitters, hidden ones included), the period is the last
    FALLBACK_DAYS days instead and the title is "New in the last 30 days". This keeps the
    section from being almost empty in the first days of a month.
    """
    section = _new_items(models, benchmarks, firsts, month_start(now), now, feed_ids)
    title = "New this month"
    if section["total"] < FALLBACK_MINIMUM:
        fallback_start = now - timedelta(days=FALLBACK_DAYS)
        if fallback_start < month_start(now):
            section = _new_items(models, benchmarks, firsts, fallback_start, now, feed_ids)
            title = f"New in the last {FALLBACK_DAYS} days"
    if not section["total"]:
        return {}
    section["title"] = title
    return section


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


def build_activity(now, news, feed_ids=frozenset()):
    """The context keys activity_stats, new_this_month and blog_posts.

    A database failure gives empty activity sections and leaves the blog teaser; the
    failure is logged by type only (a message can hold personal data).
    """
    activity = empty_activity()
    activity["blog_posts"] = blog_teaser()
    try:
        since = min(month_start(now), now - timedelta(days=FALLBACK_DAYS))
        models = recent_public_models(since, now)
        firsts = first_submissions(model["submitter_id"] for model in models)
        institutions = count_institutions(institution_hosts())
    except Exception as exc:
        _logger.warning("Could not build homepage activity data: %s", type(exc).__name__)
        return activity
    activity["activity_stats"] = activity_stats(models, news, institutions, now)
    activity["new_this_month"] = new_this_month(models, news, firsts, now, feed_ids)
    return activity
