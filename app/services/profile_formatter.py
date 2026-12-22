def _format_seconds(seconds):
    if seconds is None:
        return "n/a"

    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"

    return f"{minutes}:{secs:02d}"


def format_profile(member, data):

    msg = "👤 *Your TT Profile*\n\n"

    msg += f"Name: {member['first_name']} {member['last_name']}\n"
    msg += f"Participation: {member.get('participation_type') or 'Not set'}\n\n"

    if member.get("leaderboard_opt_out"):
        msg += "Leaderboard sharing: Off\n"
        msg += "Send START SHARING to show your results publicly.\n\n"
    else:
        msg += "Leaderboard sharing: On\n"
        msg += "Send STOP LEADERBOARD to hide your results publicly.\n\n"

    msg += f"Incomplete-result reminders: {'On' if member.get('reminders_opt_in') else 'Off'}\n"
    msg += f"Attendance milestones: {'On' if member.get('milestones_opt_in') else 'Off'}\n"
    msg += f"Monthly recaps: {'On' if member.get('recaps_opt_in') else 'Off'}\n"
    msg += "Send REMINDERS, MILESTONES or RECAPS followed by ON or OFF.\n"
    msg += "Send EDIT PROFILE to change details.\n\n"
    msg += f"🏃 Lifetime activities: {data['total_runs']}\n"
    msg += "MY STREAK · MY GOAL · MY RECAP · MY SEASON · MY HISTORY\n\n"

    # PBs
    msg += "🥇 *All-time Personal Bests*\n"
    if data["pbs"]:
        for pb in data["pbs"]:
            msg += f"{pb['distance_text']}km — {_format_seconds(pb['best_seconds'])}\n"
    else:
        msg += "Your first timed run will set your personal best.\n"

    # Recent runs
    msg += "\n📊 *Last 5 Runs*\n"
    if data["recent"]:
        for r in data["recent"]:
            date_label = f"{r['event_date']}: " if r.get("event_date") else ""
            msg += f"• {date_label}{r['distance_text']} — {r['time_text']}\n"
    else:
        msg += "Your first timed run will appear here. Walks are in MY HISTORY.\n"

    return msg.strip()
