"""Template helpers for countdowns, progress bars and navigation."""

from __future__ import annotations

from django import template

register = template.Library()


@register.filter
def absval(value):
    try:
        return abs(int(value))
    except (TypeError, ValueError):
        return value


@register.filter
def pct(part, total) -> int:
    try:
        part, total = float(part or 0), float(total or 0)
    except (TypeError, ValueError):
        return 0
    if total <= 0:
        return 0
    return max(0, min(100, round(part * 100 / total)))


@register.filter
def initials(user) -> str:
    name = (user.get_full_name() or user.get_username() or "?").strip()
    parts = [p for p in name.split() if p]
    letters = "".join(p[0] for p in parts[:2]) if parts else "?"
    return letters.upper()


@register.inclusion_tag("partials/countdown.html")
def countdown(project, size: str = ""):
    days = project.days_to_start()
    urgency = project.urgency()
    if urgency in ("closed", "ready"):
        number, label = "✓", "closed" if urgency == "closed" else "ready"
    elif urgency == "clear":
        number, label = "–", "clear"
    elif days is None:
        number, label = "?", "no date"
    elif days == 0:
        number, label = "0", "today"
    elif days > 0:
        number, label = str(days), "day left" if days == 1 else "days left"
    else:
        number, label = str(-days), "day in" if days == -1 else "days in"
    return {"number": number, "label": label, "urgency": urgency, "size": size, "project": project}


@register.inclusion_tag("partials/progress.html")
def progress(filed, referenced, total, waiting=None):
    filed, referenced, total = int(filed or 0), int(referenced or 0), int(total or 0)
    ref_only = max(referenced - filed, 0)
    waiting = int(waiting) if waiting is not None else max(total - referenced, 0)
    return {
        "filed": filed,
        "ref_only": ref_only,
        "waiting": waiting,
        "total": total,
        "filed_pct": pct(filed, total),
        "ref_pct": pct(ref_only, total),
        "wait_pct": pct(waiting, total),
    }


@register.simple_tag(takes_context=True)
def nav_current(context, prefix: str, exact: bool = False) -> str:
    request = context.get("request")
    if request is None:
        return ""
    path = request.path
    hit = path == prefix if exact else path.startswith(prefix)
    return 'aria-current="page"' if hit else ""
