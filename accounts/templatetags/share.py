from django import template
from django.conf import settings
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def absolute(path):
    """A page or picture of ours, by its full address on the configured site."""
    return settings.SITE_URL.rstrip("/") + path


@register.simple_tag
def absolute_static(path):
    """A static file's full URL on the site's configured address (SITE_URL),
    for link previews; never built from the request's Host header."""
    return settings.SITE_URL.rstrip("/") + static(path)
