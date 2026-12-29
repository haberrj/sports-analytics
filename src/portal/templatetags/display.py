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
