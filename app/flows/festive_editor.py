"""Autosave lead-host answers and stage captain changes until review."""

import secrets

from app.services import festive_admin_presenter as ui
from app.services import festive_flow_service as forms
from app.services import festive_service as domain
from app.services import festive_transport as transport
from app.services.festive_config import capabilities

PREFIX = "festive:editor:"
GROUPS = {
    "venue": ("Meeting details", ("location_description", "maps_url")),
    "route": (
        "Route & safety",
        ("route_description", "route_url", "pace_information", "safety_notes"),
    ),
    "extras": (
        "Title, walkers & coffee",
        ("title", "walkers_welcome", "coffee_arrangements"),
    ),
}
OPTIONAL = tuple(k for k in forms.DETAIL_FIELDS if k not in domain.REQUIRED)
HINTS = {
    "route_description": "Describe the route, for example two marked loops through the park.",
    "meeting_point": "Send the venue or meeting point, for example Irene clubhouse gate.",
    "start_time": "Send the new time, for example 06:30.",
    "distances": "Send the distances, for example 5km, 10km.",
    "maps_url": "Send a map link starting with https:// or share a WhatsApp location pin.",
    "route_url": "Send the route link starting with https://.",
}


def reset(state):
    for key in (
        "editing",
        "editing_field",
        "editing_group",
        "editor_tag",
        "pin",
        "pending_review",
    ):
        state.pop(key, None)


def show(sender, actor, state, notice=""):
    from app.flows import festive_flow as chat

    data = state["response"]["data"]
    host = state["kind"] in {"HOST", "MANAGE"}
    if host and "editing" not in state:
        with chat.get_cursor() as cur:
            session = forms.load_session(cur, state["token"], actor)
            state["pending_review"] = session["state"]["selected"].get(
                "pending_review", False
            )
    values = state.setdefault(
        "editing", {k: data[k] for k in forms.DETAIL_FIELDS if k in data}
    )
    field = state.get("editing_field")
    group = state.get("editing_group")
    tag = PREFIX + secrets.token_hex(6) + ":"
    state["editor_tag"] = tag
    try:
        clean = domain.validate_details(values)
    except domain.FestiveError:
        clean = values

    def current(k):
        if k == "maps_url" and "latitude" in clean:
            return "Location pin shared"
        return ui.value(k, clean)

    def item(k):
        return (tag + k, ui.FIELDS[k], current(k).replace("\n", " ")[:72])

    body = f"📅 *{data['summary'].split(' · ')[0]}*\n"
    if notice:
        body += notice + "\n"
    if host and state.get("pending_review"):
        body += "\n*Awaiting approval*\nChanging an answer will take this run out of review. Submit again when ready."
        options = [
            (tag + "revise", "Edit submission", "Start editing"),
            (tag + "finish", "Keep in review", "Close without changes"),
        ]
    elif field:
        if host:
            body += "Required for approval" if field in domain.REQUIRED else "Optional"
        body += f"\n*{ui.FIELDS[field]}*\nCurrent value\n{current(field)}\n\n"
        if field in {"walkers_welcome", "coffee_arrangements"}:
            body += "Choose the new value."
            options = [(tag + "yes", "Yes", ""), (tag + "no", "No", "")]
            if field == "coffee_arrangements":
                options.append((tag + "TBC", "To be confirmed", ""))
        else:
            body += HINTS.get(field, "Send the new value in one message.")
            options = []
            if field not in domain.REQUIRED and clean.get(field):
                options.append(
                    (tag + "clear", "Clear value", "Remove this optional detail")
                )
        options.append((tag + "back", "Back", "Keep the current value"))
    elif host and group == "optional":
        body += "\n*Optional details*\nChoose a detail to add or change. You can skip all of these."
        options = [item(k) for k in OPTIONAL] + [
            (tag + "back", "Back to essentials", "")
        ]
    elif group:
        title, keys = GROUPS[group]
        body += f"\n*{title}*\nChoose a detail to change."
        options = [item(k) for k in keys] + [(tag + "back", "Back to editor", "")]
    elif host:
        missing = [ui.FIELDS[k] for k in domain.REQUIRED if not clean.get(k)]
        body += f"\n*Essential details · {len(domain.REQUIRED) - len(missing)} of {len(domain.REQUIRED)} complete*"
        if missing:
            body += "\nStill needed for approval\n" + ", ".join(missing)
        else:
            body += "\nReady for review. Optional details can be skipped."
        body += "\n\nChoose a field and reply. Each valid answer saves automatically. Send HOST to resume."
        options = [
            item(k)
            for k in ("start_time", "meeting_point", "distances", "route_description")
        ]
        options += [
            (
                tag + "optional",
                "Optional details",
                "Meeting notes, links, pace, safety, title, walkers and coffee",
            ),
            (tag + "finish", "Save & finish later", "Return anytime with HOST"),
            (tag + "submit", "Review & submit", "Confirm before sending for approval"),
        ]
    else:
        missing = [ui.FIELDS[k] for k in domain.REQUIRED if not clean.get(k)]
        body += "\n*Edit run details*\nChoose a detail, then send its new value. Review before saving."
        if missing:
            body += "\n\nStill needed for approval\n" + ", ".join(missing)
        options = [item(k) for k in ("start_time", "meeting_point", "distances")]
        options += [
            (tag + k, title, ", ".join(ui.FIELDS[v] for v in keys))
            for k, (title, keys) in GROUPS.items()
        ]
        options += [
            (tag + "submit", "Review & submit", "Send for approval after confirmation"),
            (tag + "draft", "Review draft", "Save privately after confirmation"),
        ]
        body += "\n\nCANCEL discards unsaved changes."
    if len(body) > 950:
        chat.say(sender, body)
        body = "Choose an option below or send your new value."
    native = capabilities(state.get("client", "auto"))["native"]
    if field and not native and field not in {"walkers_welcome", "coffee_arrangements"}:
        state.update(shown=[], options=[], body=body)
        chat.save_chat(actor, state)
        if any(k.endswith(":clear") for k, _, _ in options):
            body += "\nSend CLEAR to remove this value."
        chat.say(
            sender, body + "\nBACK keeps the current value. CANCEL closes the editor."
        )
    elif field and len(options) <= 3 and native:
        state.update(shown=[o[0] for o in options], options=options, body=body)
        chat.save_chat(actor, state)
        transport.send(
            transport.buttons_payload(sender, body, [(k, t) for k, t, _ in options])
        )
    else:
        chat.menu(sender, actor, state, body, options)


def handle(sender, actor, state, command, key, raw, button):
    from app.flows import festive_flow as chat

    if (
        not state.get("token")
        or state.get("screen") != "DETAILS"
        or "editing" not in state
    ):
        if key.startswith(PREFIX):
            raise domain.FestiveError("That editor is closed. Open the run again.")
        return False
    if command in chat.COMMANDS or command == "CANCEL" or key == "festive:cancel":
        return False
    field = state.get("editing_field")
    if (
        not key
        and (raw or "").isdigit()
        and (not field or field in {"walkers_welcome", "coffee_arrangements"})
    ):
        index = int(raw) - 1
        if 0 <= index < len(state["shown"]):
            key = state["shown"][index]
    if state.get("pending_review") and key not in state["shown"] and command != "BACK":
        raise domain.FestiveError("Choose Edit submission or Keep in review.")
    if key.startswith(PREFIX):
        if key not in state["shown"] or not key.startswith(state["editor_tag"]):
            raise domain.FestiveError("That menu is old. Use the latest choices.")
        action = key.rsplit(":", 1)[1]
    elif command == "BACK" or key == "festive:back":
        action = "back"
    elif key == "festive:location":
        field = "maps_url"
        action = "pin"
    elif key:
        return False
    elif not field and "=" in (raw or ""):
        return False  # Existing multi-field shortcut.
    elif (
        command == "CLEAR"
        and field
        and field not in domain.REQUIRED
        and field not in {"walkers_welcome", "coffee_arrangements"}
    ):
        action = "clear"
    elif field and raw:
        action = "input"
    else:
        raise domain.FestiveError("Choose a detail from the latest menu.")
    with chat.get_cursor() as cur:
        forms.load_session(cur, state["token"], actor)
    values = state["editing"]
    host = state["kind"] in {"HOST", "MANAGE"}
    if host and action == "finish":
        chat.save_chat(actor, {})
        message = (
            "Your run is still in review."
            if state.get("pending_review")
            else "Booking saved. All saved answers are kept."
        )
        chat.say(sender, message + " Send HOST to return to your run.")
        return True
    if host and action == "revise":
        state.pop("pending_review", None)
    elif host and action == "optional":
        state["editing_group"] = action
    elif action == "back":
        if not state.pop("editing_field", None) and not state.pop(
            "editing_group", None
        ):
            if host:
                chat.host_home(sender, actor, state)
            else:
                chat.submit(sender, actor, state, {}, back=True)
            return True
    elif action in GROUPS:
        state["editing_group"] = action
    elif action in forms.DETAIL_FIELDS:
        state["editing_field"] = action
    elif action in {"draft", "submit"}:
        chat.submit(sender, actor, state, {**values, "save_mode": action})
        return True
    elif field:
        new = dict(values)
        if field == "maps_url":
            new.pop("latitude", None)
            new.pop("longitude", None)
        if action == "pin":
            new.update({k: button["location"][k] for k in ("latitude", "longitude")})
            new["maps_url"] = ""
        else:
            value = raw.strip() if action == "input" else action
            if field in {"walkers_welcome", "coffee_arrangements"}:
                value = "TBC" if value.upper() == "TBC" else value.lower()
            new[field] = "" if action == "clear" else value
        try:
            domain.validate_details(new)
        except domain.FestiveError as exc:
            show(sender, actor, state, str(exc))
            return True
        if host:
            state["revision"] = forms.autosave_host(
                state["token"], actor, state["revision"], new
            )
            state["response"]["data"].update(new, revision=state["revision"])
        state["editing"] = new
        state.pop("editing_field", None)
        state.pop("editing_group", None)
        result = "saved to draft" if host else "updated · unsaved"
        show(sender, actor, state, f"✓ {ui.FIELDS[field]} {result}")
        return True
    show(sender, actor, state)
    return True
