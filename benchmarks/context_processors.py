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
# name here only when its stylesheet exists.
DESIGNS = ("dashboard", "editorial", "lab")
DEFAULT_DESIGN = "dashboard"


def design_name(request):
    """The direction for this request: ``?design=<name>`` counts only when
    settings.DEBUG or settings.HOME_DESIGN_SWITCH is true; unknown names fall back."""
    from django.conf import settings

    choice = request.GET.get("design") if request is not None else None
    switch_on = settings.DEBUG or getattr(settings, "HOME_DESIGN_SWITCH", False)
    if switch_on and choice in DESIGNS:
        return choice
    return DEFAULT_DESIGN


def site_design(request):
    return {"site_design": design_name(request)}
