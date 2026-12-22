from datetime import date
from app.services.insight_services import detect_trend, seconds_to_pace
from app.services.profile_formatter import _format_seconds

from app.services.club_updates import targets


def _next_milestone(total: int):
    for milestone in targets():
        if total < milestone:
            return milestone

    return None


def display_date(value):
    if not value:
        return ""
    try:
        day = date.fromisoformat(str(value)[:10])
        return f"{day.day} {day:%b %Y}"
    except ValueError:
        return str(value)


def distance_order(pb):
    value = str(pb["distance_text"])
    return (int(value) if value.isdecimal() else 9999, value)


def _format_latest(latest):
    if not latest:
        return "No TT activities logged yet."

    distance = latest.get("distance_text")
    time_text = latest.get("time_text")
    date_suffix = f" · {display_date(latest['event_date'])}" if latest.get("event_date") else ""

    if distance:
        pace = seconds_to_pace(latest.get("seconds"), distance)
        detail = f"{distance} km — {time_text}"
        if pace:
            detail += f" ({pace})"
        return detail + date_suffix

    return (time_text or "Workout logged") + date_suffix


def _is_walker(member: dict) -> bool:
    return member.get("participation_type") == "WALKER"


def _format_walker_progress(first_name: str, total: int, latest, compact=False) -> str:
    lines = [
        f"🚶 *{first_name}, your walking progress*",
        "",
        f"Lifetime activities logged: {total}",
        f"Latest: {_format_latest(latest)}",
    ]

    next_milestone = _next_milestone(total)
    if next_milestone:
        remaining = next_milestone - total
        lines.append(f"Next milestone: {next_milestone} {'walk' if next_milestone == 1 else 'walks'} ({remaining} to go)")
    else:
        lines.append("Next milestone: keep showing up strong")

    if compact:
        return "\n".join(lines)
    if total == 0:
        lines.extend(["", "Log your next walk after TT and I’ll track your consistency here."])
    elif total < 5:
        lines.extend(["", "Nice start. Keep stacking those walks."])
    else:
        lines.extend(["", "Great consistency. Your walking streak is becoming part of the rhythm."])

    return "\n".join(lines).strip()


def format_progress(member: dict, data: dict, *, compact=False) -> str:
    first_name = member.get("first_name") or "Runner"
    total = data.get("total_runs") or 0
    latest = data.get("latest")
    recent = data.get("recent") or []
    pbs = data.get("pbs") or []

    if _is_walker(member):
        if compact:
            return _format_walker_progress(first_name, total, latest, compact=True)
        lines = [_format_walker_progress(first_name, total, latest)]
        _append_runs(lines, pbs, recent)
        return "\n".join(lines)

    lines = [
        f"📈 *{first_name}, your progress*",
        "",
        f"Lifetime TT activities: {total}",
        f"Latest: {_format_latest(latest)}",
    ]

    next_milestone = _next_milestone(total)
    if next_milestone:
        remaining = next_milestone - total
        lines.append(f"Next milestone: {next_milestone} {'activity' if next_milestone == 1 else 'activities'} ({remaining} to go)")
    else:
        lines.append("Next milestone: keep building that legacy")

    if compact:
        return "\n".join(lines)
    _append_runs(lines, pbs, recent)

    comparison = data.get("pace_comparison") or []
    if comparison:
        lines.extend(["", "*Pace progress*", *comparison])
    elif recent:
        lines.extend(["", f"Trend: {detect_trend(recent)}"])

    return "\n".join(lines).strip()


def _append_runs(lines, pbs, recent):
    if pbs:
        lines.extend(["", "🥇 *All-time PBs*"])
        for pb in sorted(pbs, key=distance_order):
            lines.append(f"{pb['distance_text']} km — {_format_seconds(pb['best_seconds'])}")
    runs = [r for r in recent[:5] if r.get("time_text") and r.get("distance_text")]
    if runs:
        lines.extend(["", "*Recent runs*"])
        for row in runs:
            day = display_date(row.get("event_date"))
            lines.append(f"{day + ' · ' if day else ''}{row['distance_text']} km · {row['time_text']}")
