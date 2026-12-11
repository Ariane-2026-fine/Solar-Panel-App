import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def asset(path):
    """Static URL with ?v=<file time>, so browsers pick up a changed CSS/JS file at once."""
    found = finders.find(path)
    version = int(os.path.getmtime(found)) if found else 0
    return f"{static(path)}?v={version}"


@register.simple_tag(takes_context=True)
def querystring_with(context, **changes):
    """The current page's query string with some values replaced (used by pagination)."""
    params = context["request"].GET.copy()
    for key, value in changes.items():
        params[key] = value
    return "?" + params.urlencode()
