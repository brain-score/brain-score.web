import json

# all currently supported Brain-Score domains:
supported_domains = ["vision", "language"]


def domain_processor(request):

    # search for domain in the request path (not the query string): if none found, default to vision.
    for supported_domain in supported_domains:
        if supported_domain in request.path:
            return {
                "domain": supported_domain
            }

    # by default, return vision
    return {
        "domain": "vision"
    }

# Add empty comparison_data to all template contexts by default.
# This is used to avoid errors when the comparison_data is not 
# available (due to base.html being loaded before the model.html)
def common_variables(request):
    """Add common variables to all template contexts."""
    return {
        'comparison_data': json.dumps([]),  # Default empty array
    }


def benchmark_tutorials(request):
    """
    Make benchmark tutorials available in all templates.
    Used for dynamic sidebar navigation.
    """
    from benchmarks.views.tutorials import load_benchmark_tutorials
    return {
        'benchmark_tutorials': load_benchmark_tutorials()
    }


# Design directions: a direction is a token override block scoped by
# [data-design="<name>"] (static/benchmarks/css/_design_tokens.sass) plus an optional
# layout file (static/benchmarks/css/designs/_<name>.sass) and an optional hero graphic
# (templates/benchmarks/home/hero/_<name>.html, included by home/_home_hero.html). Add a
# name here only when its stylesheet exists. The direction "lab" has a dark and a light
# mode: data-mode on <html>, set in the browser (templates/benchmarks/landing_page.html).
DESIGNS = ("dashboard", "lab")
# The value of data-design when no direction is active. It is not a direction: no skin
# selector matches it, so the page is the former look and loads no direction script.
DEFAULT_DESIGN = "default"
# The URL names of the homepage (benchmarks/urls.py). The homepage direction of
# settings.HOME_DEFAULT_DESIGN applies to these and to no other page.
HOME_URL_NAMES = ("landing_page",)


def home_default_design():
    """The look of the homepage for every visitor: settings.HOME_DEFAULT_DESIGN when it
    names a direction or DEFAULT_DESIGN; a missing or invalid value gives DEFAULT_DESIGN."""
    from django.conf import settings

    name = getattr(settings, "HOME_DEFAULT_DESIGN", DEFAULT_DESIGN)
    return name if name in DESIGNS else DEFAULT_DESIGN


def _is_homepage(request):
    match = getattr(request, "resolver_match", None)
    return match is not None and match.url_name in HOME_URL_NAMES


def design_name(request):
    """The direction for this request.

    A direction exists on the homepage only. Every other page has DEFAULT_DESIGN, whatever
    the query string and the settings say: no direction token, mode script or mode button
    reaches it, and its cached HTML (benchmarks.utils.cache_page_for_anonymous and
    cache_page_for_public_only) cannot depend on a direction. The homepage has no page cache.

    The homepage has home_default_design() (production: "lab"). ``?design=<name>`` selects
    an alternative there only when settings.DEBUG or settings.HOME_DESIGN_SWITCH is true and
    the name is one of DESIGNS or DEFAULT_DESIGN. With the switch off, and for an unknown
    name, the parameter is ignored."""
    from django.conf import settings

    if request is None or not _is_homepage(request):
        return DEFAULT_DESIGN
    choice = request.GET.get("design")
    switch_on = settings.DEBUG or getattr(settings, "HOME_DESIGN_SWITCH", False)
    if switch_on and (choice in DESIGNS or choice == DEFAULT_DESIGN):
        return choice
    return home_default_design()


def site_design(request):
    name = design_name(request)
    return {"site_design": name, "site_design_active": name != DEFAULT_DESIGN}
