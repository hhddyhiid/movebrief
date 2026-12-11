"""Display helpers, kept out of the templates so they can be tested."""
from __future__ import annotations

from datetime import datetime, timezone


def usd(value) -> str:
    if value is None:
        return "—"
    value = float(value)
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1_000_000:
        return f"{sign}${value / 1_000_000:,.2f}M"
    if value >= 10_000:
        return f"{sign}${value:,.0f}"
    if value >= 1:
        return f"{sign}${value:,.2f}"
    if value >= 0.01:
        return f"{sign}${value:.4f}"
    text = f"{value:.10f}".rstrip("0")
    while len(text.split(".")[1]) < 4:
        text += "0"
    return f"{sign}${text}"


def num(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.{digits}f}"


def compact(value) -> str:
    if value is None:
        return "—"
    value = float(value)
    for cut, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(value) >= cut:
            return f"{value / cut:,.2f}{suffix}"
    if abs(value) >= 1:
        return f"{value:,.2f}"
    return f"{value:.6f}".rstrip("0").rstrip(".")


def price(value) -> str:
    """A SOL-per-token price with enough digits to be meaningful at any scale."""
    if value is None:
        return "—"
    value = float(value)
    if value == 0:
        return "0"
    if value >= 1:
        return f"{value:,.4f}"
    if value >= 0.001:
        return f"{value:.6f}"
    return f"{value:.9f}".rstrip("0")


def bps(value, signed: bool = True) -> str:
    if value is None:
        return "—"
    value = float(value)
    if signed:
        return f"{value:+,.0f} bps"
    return f"{value:,.0f} bps"


def addr(value: str, head: int = 6, tail: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= head + tail + 1:
        return value
    return f"{value[:head]}…{value[-tail:]}"


def when(iso: str) -> str:
    if not iso:
        return ""
    try:
        stamp = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return iso
    return stamp.strftime("%d %b %Y %H:%M UTC")


def age(iso: str) -> str:
    if not iso:
        return ""
    try:
        stamp = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return iso
    seconds = (datetime.now(timezone.utc) - stamp).total_seconds()
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{int(seconds / 60)} min ago"
    if seconds < 172800:
        return f"{int(seconds / 3600)} h ago"
    return f"{int(seconds / 86400)} d ago"


def register(app) -> None:
    app.jinja_env.filters.update(usd=usd, num=num, compact=compact, price=price,
                                 bps=bps, addr=addr, when=when, age=age)
