"""Serve fresh assets when the local Django server uses unversioned static URLs."""

from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def portal_static(asset):
    url = static(asset)
    if not settings.DEBUG:
        return url
    source = finders.find(asset)
    if not source:
        return url
    try:
        version = Path(source).stat().st_mtime_ns
    except FileNotFoundError:
        return url
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    return parts._replace(query=urlencode([*query, ('v', version)])).geturl()
