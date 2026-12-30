from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def pct(value):
    return "—" if value is None else f"{value:.1%}"


@register.filter
def signed(value):
    return "—" if value is None else f"{value:+.2f}"


@register.filter
def odds(value, fmt):
    if fmt == "american":
        if value <= 1:
            return "—"
        net = value - 1
        return f"{(net * 100 if net >= 1 else -Decimal(100) / net):+.0f}"
    return format(value, ".4f").rstrip("0").rstrip(".") if value % Decimal("0.01") else f"{value:.2f}"


@register.simple_tag
def badge(team, sport):
    import re

    from django.conf import settings
    from django.contrib.staticfiles import finders
    from django.templatetags.static import static
    from django.utils.html import format_html

    name = settings.LOGOS.get(f"{sport}:{team.external_id}", "")
    if name and re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:png|webp)", name) and finders.find("licensed/" + name):
        return format_html(
            '<img class="crest" width="32" height="32" src="{}" alt="{} logo">', static("licensed/" + name), team
        )
    return format_html('<span aria-hidden="true" class="crest">{}</span>', team.abbreviation[:3])
