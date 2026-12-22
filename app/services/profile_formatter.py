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
    sharing = "Off" if member.get("leaderboard_opt_out") else "On"
    command = "START SHARING" if member.get("leaderboard_opt_out") else "STOP LEADERBOARD"
    activity = (member.get("participation_type") or "Not set").title()
    return (
        f"👤 *{member['first_name']} {member['last_name']}*\n"
        f"{activity} · Lifetime activities: {data['total_runs']}\n"
        f"Leaderboard sharing: {sharing} · {command}\n\n"
        "Send NOTIFICATIONS for alerts or EDIT CHAT to edit without a form."
    )
