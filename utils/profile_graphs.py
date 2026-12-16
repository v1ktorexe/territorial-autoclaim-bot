"""UTC-aware profile series and high-resolution, headless chart rendering."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
from threading import Lock

import matplotlib.dates as mdates
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator


PERIODS = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "all": "All Time"}
PERIOD_DETAILS = {
    "daily": "Today, by hour", "weekly": "Last 7 calendar days",
    "monthly": "Last 30 calendar days", "all": "Complete recorded history",
}
EXPORT_DPI = 400
_RENDER_LOCK = Lock()
BACKGROUND, PANEL = "#FFFFFF", "#FFFFFF"
TEXT, MUTED, GRID = "#4B5563", "#6B7280", "#D9DEE5"
ACCENTS = {"points": "#2F9FE8", "wins": "#8064D9"}


def period_start(period, now):
    if period not in PERIODS:
        raise ValueError("Unknown graph period")
    midnight = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"daily": midnight, "weekly": midnight - timedelta(days=6),
            "monthly": midnight - timedelta(days=29), "all": None}[period]


def graph_pipeline(user_id, guild_id, period, now):
    start = period_start(period, now)
    opening = [
        {"$match": {"timestamp": {"$lt": start}}},
        {"$group": {"_id": None, "balance": {"$sum": "$amount"}}},
    ] if start else [
        {"$limit": 1}, {"$project": {"_id": 0, "balance": {"$literal": 0}}},
    ]
    activity = [{"$match": {"timestamp": {"$gte": start}}}] if start else []
    activity.extend([
        {"$group": {
            "_id": {"$dateToString": {
                "date": "$timestamp", "timezone": "UTC",
                "format": "%Y-%m-%dT%H:00:00" if period == "daily" else "%Y-%m-%d",
            }},
            "net": {"$sum": "$amount"},
            "added": {"$sum": {"$cond": [{"$gt": ["$amount", 0]}, "$amount", 0]}},
            "removed": {"$sum": {"$cond": [{"$lt": ["$amount", 0]}, "$amount", 0]}},
            "transactions": {"$sum": 1},
        }},
        {"$sort": {"_id": 1}},
    ])
    return [
        {"$match": {
            "user_id": user_id, "guild_id": guild_id,
            "timestamp": {"$type": "date", "$lte": now}, "amount": {"$type": "number"},
        }},
        {"$facet": {
            "opening": opening, "activity": activity,
            "summary": [{"$group": {"_id": None, "transactions": {"$sum": 1}}}],
        }},
    ]


def _decimal(value):
    if hasattr(value, "to_decimal"):
        value = value.to_decimal()
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Graph amounts must be finite")
    return number


def _date(value):
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


@dataclass
class GraphSeries:
    metric: str
    dates: list
    net: list
    added: list
    removed: list
    counts: list
    balances: list
    opening: float
    has_history: bool


def prepare_graphs(packets, period, now):
    """Fill inactive buckets and retain the balance preceding a filtered period."""
    now = now.astimezone(timezone.utc)
    start = period_start(period, now)
    if start is None:
        dates = [_date(row["_id"]) for packet in packets.values() for row in packet.get("activity", [])]
        start = min(dates) if dates else now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now.replace(minute=0, second=0, microsecond=0)
    step = timedelta(hours=1)
    if period != "daily":
        end = end.replace(hour=0)
        step = timedelta(days=1)
    dates = [start + index * step for index in range(int((end - start) / step) + 1)]
    graphs = {}
    for metric, packet in packets.items():
        grouped = {}
        for row in packet.get("activity", []):
            key = _date(row["_id"])
            bucket = grouped.setdefault(key, {"net": Decimal(0), "added": Decimal(0), "removed": Decimal(0), "transactions": 0})
            for field in ("net", "added", "removed"):
                bucket[field] += _decimal(row.get(field, 0))
            bucket["transactions"] += int(row.get("transactions", 0))
        opening = sum((_decimal(row["balance"]) for row in packet.get("opening", [])), Decimal(0))
        balance = opening
        net, added, removed, counts, balances = [], [], [], [], []
        for date in dates:
            bucket = grouped.get(date, {})
            change = bucket.get("net", Decimal(0))
            balance += change
            net.append(float(change))
            added.append(float(bucket.get("added", 0)))
            removed.append(float(bucket.get("removed", 0)))
            counts.append(bucket.get("transactions", 0))
            balances.append(float(balance))
        graphs[metric] = GraphSeries(
            metric, dates, net, added, removed, counts, balances, float(opening),
            any(row.get("transactions", 0) > 0 for row in packet.get("summary", [])),
        )
    return graphs


def format_number(value, signed=False):
    text = f"{abs(value) if signed else value:,.2f}".rstrip("0").rstrip(".")
    return ("+" if value >= 0 else "-") + text if signed else text


def _axis_number(value, position):
    for scale, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if abs(value) >= scale:
            return f"{value / scale:.1f}".rstrip("0").rstrip(".") + suffix
    return format_number(value)


def _label(value, limit=65):
    return " ".join(str(value).replace("\u2014", "-").split())[:limit]


def _style_axes(axis, *, hourly=False):
    axis.set_facecolor(PANEL)
    axis.grid(True, color=GRID, linewidth=0.8, alpha=0.95)
    axis.set_axisbelow(True)
    for name, spine in axis.spines.items():
        spine.set_visible(name in ("bottom", "left"))
        spine.set_color(GRID)
    axis.tick_params(colors=MUTED, labelsize=10, length=0, pad=7)
    axis.yaxis.set_major_formatter(FuncFormatter(_axis_number))
    axis.yaxis.set_major_locator(MaxNLocator(nbins=7, integer=False))
    axis.xaxis.get_offset_text().set_color(MUTED)


def _set_chart_limits(axis, values):
    low, high = min(min(values), 0), max(max(values), 0)
    span = high - low
    padding = max(span * 0.14, 1 if max(abs(low), abs(high)) < 100 else max(abs(high) * 0.04, 1))
    if span == 0:
        padding = max(abs(high) * 0.18, 1)
    axis.set_ylim(low if low < 0 else 0, high + padding)


def build_graph_figure(graphs, user_name, guild_name, period):
    """Build one simple, high-resolution dated balance chart."""
    metric = next(iter(graphs))
    series = graphs[metric]
    hourly = period == "daily"
    figure = Figure(figsize=(24, 7), dpi=EXPORT_DPI, facecolor=BACKGROUND)
    FigureCanvasAgg(figure)
    axis = figure.add_axes((0.045, 0.18, 0.925, 0.64))
    _style_axes(axis, hourly=hourly)
    dates = mdates.date2num(series.dates)
    axis.set_xlabel("Date (UTC)", color=MUTED, labelpad=14)
    axis.set_ylabel(metric.title(), color=MUTED, labelpad=12)
    span_days = max((series.dates[-1] - series.dates[0]).total_seconds() / 86400, 0)
    if hourly:
        locator = mdates.HourLocator(interval=2, tz=timezone.utc)
        date_format = "%H:%M"
    elif period == "all" and span_days >= 365:
        # Long histories get one label per month, matching the reference
        # layout while keeping enough room for the line to breathe.
        interval = 1 if span_days <= 5 * 365 else 3
        locator = mdates.MonthLocator(interval=interval, tz=timezone.utc)
        date_format = "%B %y"
    elif period == "all" and span_days >= 90:
        locator = mdates.MonthLocator(interval=1, tz=timezone.utc)
        date_format = "%B %d"
    else:
        interval = 1 if period in ("weekly", "monthly") else max(1, int(span_days // 12) or 1)
        locator = mdates.DayLocator(interval=interval, tz=timezone.utc)
        date_format = "%b %d"
    axis.xaxis.set_major_locator(locator)
    axis.xaxis.set_major_formatter(mdates.DateFormatter(date_format, tz=timezone.utc))
    axis.plot(
        dates, series.balances, color=ACCENTS[metric], linewidth=2.6,
        solid_capstyle="round", solid_joinstyle="round", label=metric.title(),
    )
    _set_chart_limits(axis, series.balances + [series.opening, 0])
    margin = max((dates[-1] - dates[0]) * 0.02, 0.04)
    axis.set_xlim(dates[0] - margin, dates[-1] + margin)
    for label in axis.get_xticklabels():
        label.set_rotation(42)
        label.set_ha("right")
    figure.suptitle(
        f"{metric.title()} over time", x=0.5, y=0.965,
        color=TEXT, fontsize=25, fontweight="bold",
    )
    legend = figure.legend(
        handles=[Patch(facecolor=ACCENTS[metric], edgecolor=ACCENTS[metric], alpha=0.35, label=metric.upper())],
        loc="upper center", bbox_to_anchor=(0.5, 0.895),
        frameon=False, fontsize=11, handlelength=2.8,
    )
    for text in legend.get_texts():
        text.set_color(MUTED)
    return figure


def render_profile_graph(graphs, user_name, guild_name, period):
    # Matplotlib rendering is serialized and called in a worker thread by the UI.
    with _RENDER_LOCK:
        figure = build_graph_figure(graphs, user_name, guild_name, period)
        try:
            buffer = io.BytesIO()
            figure.savefig(buffer, format="png", dpi=EXPORT_DPI, facecolor=BACKGROUND,
                           metadata={"Title": "Profile activity report", "Description": "UTC activity and cumulative balances"})
            buffer.seek(0)
            return buffer
        finally:
            figure.clear()
            figure.set_canvas(None)
