"""Template filters for homepage text."""
import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

_SEPARATOR = re.compile(r"([_\-:/])")


@register.filter
def break_at_separators(value):
    """Escape ``value`` and allow a line break after each "_", "-", ":" and "/".

    A long identifier such as "mehrer2020_alexnet_training_seed_06" then wraps at an
    underscore; CSS ``overflow-wrap: anywhere`` stays the fallback for a part that is still
    too long. The text is escaped before the <wbr> tags are added."""
    return mark_safe(_SEPARATOR.sub(r"\1<wbr>", escape(str(value))))
