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
# selector matches it, so the page is the default look and loads no direction script.
DEFAULT_DESIGN = "default"


def design_name(request):
    """The direction for this request. A direction is active only when settings.DEBUG or
    settings.HOME_DESIGN_SWITCH is true and ``?design=<name>`` names one of DESIGNS; in
    every other case (production, no parameter, unknown name) this is DEFAULT_DESIGN."""
    from django.conf import settings

    choice = request.GET.get("design") if request is not None else None
    switch_on = settings.DEBUG or getattr(settings, "HOME_DESIGN_SWITCH", False)
    if switch_on and choice in DESIGNS:
        return choice
    return DEFAULT_DESIGN


# Hero graphics of the direction "lab" (templates/benchmarks/home/hero/_lab_<variant>.html):
# "a" lays the predicted activity over the recorded activity, "b" sweeps it over as a front.
HERO_VARIANTS = ("a", "b")
DEFAULT_HERO = "a"


def hero_variant(request, design):
    """The hero graphic for this request: ``?hero=<variant>`` while the direction "lab" is
    active (so only with the design switch on); in every other case DEFAULT_HERO."""
    choice = request.GET.get("hero") if request is not None else None
    if design == "lab" and choice in HERO_VARIANTS:
        return choice
    return DEFAULT_HERO


def site_design(request):
    name = design_name(request)
    return {"site_design": name, "site_design_active": name != DEFAULT_DESIGN,
            "site_hero": hero_variant(request, name)}
