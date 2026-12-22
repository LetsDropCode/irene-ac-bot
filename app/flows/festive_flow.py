"""Festive command adapter. Returns None before any DB access when disabled."""

from urllib.parse import urlsplit

from psycopg2.extras import Json

from app.db import get_cursor
from app.flows import festive_admin_flow as admin_ui
from app.flows import festive_editor as editor
from app.flows import festive_weekly_flow as weekly
from app.services import festive_flow_service as flows
from app.services import festive_service as domain
from app.services import festive_transport as transport
from app.services.festive_config import capabilities, enabled

COMMANDS = (
    weekly.COMMANDS
    | admin_ui.COMMANDS
    | {
        "RUNS",
        "HOST",
        "MY HOSTS",
        "HOST SCHEDULE",
        "JOIN",
        "MY RUNS",
        "FESTIVE ADMIN",
        "FESTIVE SIMPLE",
        "FESTIVE TEXT",
        "FESTIVE HELP",
    }
)
HELP = "🎄 Irene AC Festive Run Adventures\nDifferent hosts. Different routes. One Irene family. 💚\nRUNS · calendar\nHOST · volunteer or resume a draft\nMY HOSTS · edit or withdraw hosting\nHOST SCHEDULE · public host schedule\nJOIN · optional RSVP\nMY RUNS · change or cancel RSVP\nFESTIVE SIMPLE · lists/buttons fallback\nFESTIVE TEXT · numbered fallback\nBACK · start this form again\nCANCEL · stop (saved drafts are kept)"


def chat_state(actor):
    with get_cursor() as cur:
        cur.execute(
            "SELECT data FROM festive_chat_sessions WHERE member_id=%s AND expires_at>now()",
            (actor,),
        )
        row = cur.fetchone()
        return row["data"] if row else {}


def save_chat(actor, data):
    with get_cursor() as cur:
        cur.execute(
            """INSERT INTO festive_chat_sessions(member_id,data) VALUES (%s,%s)
            ON CONFLICT(member_id) DO UPDATE SET data=EXCLUDED.data,expires_at=now()+interval '2 hours'""",
            (actor, Json(data)),
        )


def say(sender, body):
    # Paragraph boundaries keep long admin summaries/route notes readable.
    while body:
        split = body.rfind("\n", 0, 3900) if len(body) > 3900 else len(body)
        if split < 1:
            split = min(3900, len(body))
        transport.send(transport.text_payload(sender, body[:split]))
        body = body[split:].lstrip("\n")


def send_run_link(sender, state, day, details, *, route):
    """Use only published fields. Keep native pins and explicit text mode."""
    from app.whatsapp import club_link_payload

    caps = capabilities(state.get("client", "auto"))
    pin = "latitude" in details and "longitude" in details
    if not route and pin and caps["location"]:
        transport.send(transport.location_payload(sender, details))
        return
    url = domain.validate_url(details.get("route_url" if route else "maps_url"))
    if not url and pin and not route:
        url = ("https://www.google.com/maps/search/?api=1&query="
               f"{details['latitude']},{details['longitude']}")
    if not url:
        missing = "The route is" if route else "Directions are"
        raise domain.FestiveError(f"{missing} not available for this run.")
    if not caps["native"]:
        say(sender, url)
        return
    # iOS turns a bare hostname into a second link to the wrong page.
    host = urlsplit(url).hostname
    provider = {
        "share.google": "Google", "maps.google.com": "Google Maps",
        "maps.app.goo.gl": "Google Maps", "connect.garmin.com": "Garmin Connect",
        "strava.app.link": "Strava", "www.strava.com": "Strava", "strava.com": "Strava",
    }.get(host, host.replace(".", " · "))
    heading, label = ("🗺️ Run route", "View route") if route else ("📍 Meeting point", "Open map")
    transport.send(club_link_payload(
        sender, url, label=label,
        body=f"*{heading} · {day}*\n{provider}",
        footer="Send RUNS to return to the calendar.",
    ))


def menu(sender, actor, state, body, options, page=0):
    """8 content rows + two navigation rows fits Meta's 10-row limit."""
    pages = max(1, (len(options) + 7) // 8)
    page = max(0, min(page, pages - 1))
    shown = options[page * 8 : page * 8 + 8]
    if page > 0:
        shown += [(f"festive:page:{page - 1}", "Previous page", "")]
    if page + 1 < pages:
        shown += [(f"festive:page:{page + 1}", "Next page", "")]
    if len(body) > 950:
        say(sender, body)
        body = "🎄 Review the details above, then choose an action."
    state["menu_day"] = domain.now().date().isoformat()
    state.update(options=options, shown=[r[0] for r in shown], page=page, body=body)
    save_chat(actor, state)
    if not shown:
        say(sender, body + "\nNothing available. Send RUNS or BACK.")
    elif capabilities(state.get("client", "auto"))["native"]:
        transport.send(
            transport.list_payload(
                sender,
                body[:4000],
                [
                    {"id": key, "title": title[:24], "description": desc[:72]}
                    for key, title, desc in shown
                ],
            )
        )
    else:
        say(
            sender,
            body
            + "\n"
            + "\n".join(
                f"{n}. {title} {desc}" for n, (_, title, desc) in enumerate(shown, 1)
            )
            + "\nReply with a number. BACK / CANCEL.",
        )


def callback_revision(state):
    revision = str(state.get("revision", ""))
    if (state.get("kind") == "ADMIN" or "editing" in state) and state.get("token"):
        return revision + "." + flows.token_hash(state["token"])[:12]
    return revision


def render(sender, actor, state, response):
    is_admin = state.get("kind") == "ADMIN"
    if (
        state.get("hosting_only")
        and state.get("kind") == "MANAGE"
        and response["screen"] == "CHOOSE"
    ):
        data = response["data"]
        options = [o for o in data["options"] if o["id"].startswith("h:")]
        if not options:
            state.update(token=None, mode=None, shown=[], screen=None)
            save_chat(actor, state)
            say(
                sender,
                "You have no hosting dates. Send HOST to volunteer or MY RUNS to manage RSVPs.",
            )
            return
        response = {
            **response,
            "data": {
                **data,
                "options": options,
                "summary": "📅 *My hosting dates*\nChoose a run to manage.",
            },
        }
    if is_admin and response["screen"] == "CHOOSE":
        response = admin_ui.selection(actor, state, response)
    screen, data = response["screen"], response["data"]
    if is_admin:
        state.update(mode="form", replacement_pending=False)
    state.update(
        screen=screen,
        revision=data["revision"],
        response=response,
        pending_distance=None,
    )
    summary = data.get("summary", "")
    if data.get("error"):
        summary = data["error"] + "\n\n" + summary
    if screen not in {"DETAILS", "REVIEW"}:
        editor.reset(state)
    if screen in {"CHOOSE", "ACTION", "RSVP"}:
        options = [
            (
                f"festive:pick:{callback_revision(state)}:{n}",
                o["title"],
                o.get("description", ""),
            )
            for n, o in enumerate(data.get("options", []))
        ]
        if state.get("kind") == "HOST" and screen == "CHOOSE":
            summary = "📅 *Reserve a date*\nChoose a date and role, then confirm. Lead hosts can finish later by sending HOST."
        if is_admin:
            options.append(
                (
                    "festive:admin:home",
                    "Captain desk",
                    "Review queues and weekly announcements",
                )
            )
        menu(sender, actor, state, summary, options)
    elif screen == "ADD_DATE" and is_admin:
        state["shown"] = []
        save_chat(actor, state)
        say(sender, summary)
    elif screen in {"BOOK", "REVIEW"}:
        state["shown"] = [
            "festive:confirm:" + callback_revision(state),
            "festive:back",
            "festive:cancel",
        ]
        if screen == "BOOK":
            state["shown"] = [
                "festive:confirm:" + data["revision"],
                "festive:confirm_remind:" + data["revision"],
                "festive:cancel",
            ]
        save_chat(actor, state)
        if capabilities(state.get("client", "auto"))["native"]:
            if len(summary) > 850:
                say(sender, summary)
                summary = "Review the details above, then confirm."
            buttons = [
                (state["shown"][0], data.get("confirm_label", "Confirm")),
                (
                    state["shown"][1],
                    "Confirm + reminders" if screen == "BOOK" else "Back",
                ),
                ("festive:cancel", "Close menu" if is_admin else "Cancel"),
            ]
            transport.send(
                transport.buttons_payload(
                    sender,
                    summary
                    + ("\nType BACK to change the date." if screen == "BOOK" else ""),
                    buttons,
                )
            )
        else:
            say(
                sender,
                summary
                + (
                    "\n1. Confirm\n2. Confirm + reminders\n3. Cancel\nBACK to change date."
                    if screen == "BOOK"
                    else f"\n1. {data.get('confirm_label', 'Confirm')}\n2. Back\n3. {'Close menu' if is_admin else 'Cancel'}"
                ),
            )
    elif screen == "DETAILS":
        editor.show(sender, actor, state, data.get("error", ""))
    else:
        state.update(token=None, shown=[])
        save_chat(actor, state)
        say(sender, summary)
        if is_admin:
            menu(
                sender,
                actor,
                state,
                "What would you like to do next?",
                [
                    (
                        "festive:admin:add",
                        "Add another date",
                        "Open another hosting slot",
                    )
                    if data.get("date_added")
                    else (
                        "festive:admin:queue:review",
                        "Next review",
                        "See details awaiting approval",
                    ),
                    ("festive:admin:queue:all", "All dates", "Open another run"),
                    ("festive:admin:home", "Captain desk", "Return to the dashboard"),
                ],
            )


def upcoming_runs(actor):
    today = domain.now().date()
    with get_cursor() as cur:
        return [r for r in domain.calendar(cur, actor) if r["run_date"] >= today]


def calendar(sender, actor, state, page=0):
    rows = upcoming_runs(actor)
    client = state.get("client", "auto")
    state.clear()
    state["client"] = client
    if not rows:
        save_chat(actor, state)
        say(sender, "There are no upcoming festive runs.")
        return
    labels = {
        "OPEN": "Host needed",
        "HOST_ASSIGNED": "Details pending",
        "DETAILS_PENDING": "Details pending",
        "PENDING_APPROVAL": "Details pending",
        "PUBLISHED": "Ready to join",
        "CANCELLED": "Cancelled",
        "COMPLETED": "Completed",
    }
    state.update(mode="calendar", token=None, screen=None)
    menu(
        sender,
        actor,
        state,
        f"🎄 Irene AC Festive Run Adventures\nDifferent hosts. Different routes. One Irene family. 💚\n{len(rows)} festive dates · select a run. HOST to volunteer or resume.",
        [
            (
                "festive:run:" + str(r["run_date"]),
                r["run_date"].strftime("%a %d %b %Y"),
                labels[r["status"]],
            )
            for r in rows
        ],
        page,
    )


def host_home(sender, actor, state):
    rows = upcoming_runs(actor)
    bookings = [
        (row, h["host_role"])
        for row in rows
        if row["status"] not in {"CANCELLED", "COMPLETED"}
        for h in row["hosts"]
        if h["member_id"] == actor
    ]
    if not bookings:
        start(sender, actor, state, "HOST")
        return
    client = state.get("client", "auto")
    state.clear()
    state.update(kind="HOST", mode="form", client=client, screen="HOST_HOME")
    options = []
    for row, role in bookings:
        if role != "LEAD":
            continue
        day = row["run_date"]
        draft = row.get("draft") or {}
        count = sum(bool(draft.get(k)) for k in domain.REQUIRED)
        status = {"PENDING": "In review", "APPROVED": "Published"}.get(
            row.get("approval_status"), "Draft"
        )
        options.append(
            (
                f"festive:resume:{day}",
                "Continue editing"
                if len(bookings) == 1
                else day.strftime("Edit %a %d %b"),
                f"{day:%a %d %b} · {status} · {count} of {len(domain.REQUIRED)} required details",
            )
        )
    body = "🎄 *My festive runs*"
    if not options:
        body += "\nYou’re a co-host. Only the lead host can edit run details."
    elif len(bookings) == 1:
        body += "\n" + options[0][2]
    options.extend(
        [
            ("festive:host:new", "Host another date", "See available hosting slots"),
            ("festive:host:all", "View my bookings", "Manage lead and co-host dates"),
        ]
    )
    menu(sender, actor, state, body, options)


def resume_host(sender, actor, state, day):
    token, response = flows.create_session(actor, "MANAGE")
    for choice in ("h:" + day, "edit"):
        if choice not in {o["id"] for o in response["data"].get("options", [])}:
            raise domain.FestiveError(
                "This date is no longer editable. Send HOST to refresh."
            )
        response = flows.exchange(
            {
                "flow_token": token,
                "action": "data_exchange",
                "screen": response["screen"],
                "data": {"revision": response["data"]["revision"], "choice": choice},
            },
            actor,
        )
    editor.reset(state)
    state.update(mode="form", token=token, kind="MANAGE", hosting_only=True)
    open_edit(sender, actor, state, response)


def open_edit(sender, actor, state, response):
    caps = capabilities(state.get("client", "auto"))
    if (
        response["screen"] != "DETAILS"
        or not caps["flows"]
        or not caps["flow_ids"].get("EDIT")
    ):
        render(sender, actor, state, response)
        return
    day, fields = flows.prepare_edit(state["token"], actor)
    payload = transport.flow_payload(sender, "EDIT", state["token"])
    interactive = payload["interactive"]
    # Open DETAILS directly. Review and confirmation still use data_exchange.
    interactive["action"]["parameters"].update(
        flow_cta="Edit run details",
        flow_action="navigate",
        flow_action_payload={"screen": "DETAILS", "data": fields},
    )
    interactive["body"]["text"] = (
        f"📅 *Edit run · {day}*\nOpen the form with your saved details. "
        "Tap Review details to keep progress for this session, then confirm to save or submit. "
        "Closing before review loses new typing.\n\nSend FESTIVE SIMPLE for guided editing or FESTIVE TEXT for numbered replies."
    )
    editor.reset(state)
    state.update(
        screen="NATIVE_EDIT",
        shown=[],
        options=[],
        mode="form",
        revision=response["data"]["revision"],
    )
    state.pop("response", None)
    save_chat(actor, state)
    transport.send(payload)


def start(sender, actor, state, kind, *, add_date=False, guided=False):
    editor.reset(state)
    state.pop("replacement_pending", None)
    state["hosting_only"] = guided
    token, response = flows.create_session(actor, kind, add_date=add_date)
    state.update(mode="form", token=token, kind=kind, screen=None)
    caps = capabilities(state.get("client", "auto"))
    if not response["data"].get("options") and kind != "ADMIN" and not guided:
        state.update(token=None, mode=None)
        save_chat(actor, state)
        say(sender, response["data"]["summary"])
        return
    if kind != "HOST" and not guided and caps["flows"] and caps["flow_ids"].get(kind):
        save_chat(actor, state)
        transport.send(transport.flow_payload(sender, kind, token))
    else:
        render(sender, actor, state, response)


def submit(sender, actor, state, data, back=False):
    response = flows.exchange(
        {
            "flow_token": state["token"],
            "action": "BACK" if back else "data_exchange",
            "screen": state.get("screen"),
            "data": {"revision": state.get("revision"), **data},
        },
        actor,
    )
    if data.get("choice") == "edit":
        open_edit(sender, actor, state, response)
    else:
        render(sender, actor, state, response)


def handle(actions, sender, raw_text, button):
    if not enabled(sender):
        return None
    command = (raw_text or "").strip().upper()
    key = (button or {}).get("id", "")
    recognized = command in COMMANDS or key.startswith("festive:")
    # Numbered festive replies overlap the main TT menu.
    if not recognized and command.isdecimal():
        profile = actions.get_member(sender)
        if profile:
            active = chat_state(profile["id"])
            recognized = bool(
                (
                    active.get("mode") == "calendar"
                    or (
                        active.get("kind") in {"ADMIN", "MANAGE", "HOST"}
                        and active.get("mode")
                        in {"form", "admin_home", "admin_search_results"}
                    )
                )
                and active.get("shown")
            )
    if not recognized and (
        getattr(actions, "is_help_command", lambda value: value in {"HELP", "MENU"})(
            command
        )
        or getattr(actions, "resolve_menu_action", lambda *a, **k: None)(
            command, admin=False
        )
        or (button and not key.startswith("festive:"))
    ):
        m = actions.get_member(sender)
        if m:
            save_chat(m["id"], {})
        return None
    # No festive DB work for unrelated TT messages unless a festive session exists.
    m = actions.get_member(sender)
    if not m:
        if recognized:
            say(sender, "Please register with the TT bot first. Send HELP.")
            return {"status": "festive_member_required"}
        return None
    actor = m["id"]
    state = chat_state(actor)
    if not recognized and not state.get("mode"):
        return None
    if (
        not recognized
        and not state.get("token")
        and command not in {"BACK", "CANCEL"}
        and not (raw_text or "").isdigit()
        and state.get("mode") != "admin_search"
    ):
        return None
    if not recognized and command in {"BACK", "CANCEL"} and not state.get("mode"):
        return None
    try:
        weekly_result = weekly.handle(sender, actor, state, command, key, raw_text)
        if weekly_result is not None:
            return weekly_result
        if editor.handle(sender, actor, state, command, key, raw_text, button):
            return {"status": "festive"}
        admin_result = admin_ui.handle(sender, actor, state, command, key, raw_text)
        if admin_result is not None:
            return admin_result
        with get_cursor() as cur:
            domain.member(cur, actor)
        if command == "FESTIVE HELP":
            say(sender, HELP)
        elif command in {"FESTIVE SIMPLE", "FESTIVE TEXT"}:
            state["client"] = "text" if command == "FESTIVE TEXT" else "no_flow"
            if state.get("screen") == "HOST_HOME":
                host_home(sender, actor, state)
            elif state.get("token"):
                response = flows.exchange(
                    {"flow_token": state["token"], "action": "INIT"}, actor
                )
                render(sender, actor, state, response)
            else:
                calendar(sender, actor, state)
        elif command in {"RUNS", "HOST SCHEDULE"}:
            calendar(sender, actor, state)
        elif command == "HOST":
            host_home(sender, actor, state)
        elif command in {"JOIN", "MY RUNS", "MY HOSTS", "FESTIVE ADMIN"}:
            kind = {
                "MY RUNS": "MANAGE",
                "MY HOSTS": "MANAGE",
                "FESTIVE ADMIN": "ADMIN",
            }.get(command, command)
            start(sender, actor, state, kind, guided=command == "MY HOSTS")
        elif key == "festive:completion":
            completed = button.get("flow_token")
            say(sender, flows.completion(completed, actor))
            if completed == state.get("token"):
                save_chat(actor, {})
        else:
            if (
                not key
                and (raw_text or "").isdigit()
                and not state.get("replacement_pending")
                and state.get("screen") != "ADD_DATE"
            ):
                number = int(raw_text) - 1
                if not 0 <= number < len(state.get("shown", [])):
                    raise domain.FestiveError("Choose one of the numbers shown.")
                key = state["shown"][number]
            today = domain.now().date().isoformat()
            stale_menu = state.get("menu_day") != today
            if (
                key.startswith(
                    ("festive:run:", "festive:directions:", "festive:route:")
                )
                and key.rsplit(":", 1)[1] < today
            ):
                calendar(sender, actor, state)
                return {"status": "festive"}
            if (
                key.startswith(("festive:page:", "festive:pick:", "festive:resume:"))
                and stale_menu
                and (state.get("kind") == "HOST" or state.get("hosting_only"))
                and state.get("screen") in {"HOST_HOME", "CHOOSE"}
            ):
                host_home(sender, actor, state)
                return {"status": "festive"}
            if key.startswith(("festive:resume:", "festive:host:")):
                if key not in state.get("shown", []):
                    raise domain.FestiveError("Send HOST for your latest bookings.")
                if key == "festive:host:new":
                    start(sender, actor, state, "HOST")
                elif key == "festive:host:all":
                    start(sender, actor, state, "MANAGE", guided=True)
                else:
                    resume_host(sender, actor, state, key.split(":")[-1])
            elif command == "CANCEL" or key == "festive:cancel":
                if state.get("token"):
                    with get_cursor() as cur:
                        cur.execute(
                            "UPDATE festive_run_sessions SET expires_at=now() WHERE token_hash=%s AND member_id=%s",
                            (flows.token_hash(state["token"]), actor),
                        )
                save_chat(actor, {})
                say(
                    sender,
                    "Festive session cancelled. Saved registrations and drafts are kept.",
                )
            elif command == "BACK" or key == "festive:back":
                if state.get("kind") == "ADMIN" and state.get("screen") == "ADD_DATE":
                    admin_ui.home(sender, actor, state)
                elif state.get("token"):
                    submit(sender, actor, state, {}, back=True)
                elif state.get("kind") == "ADMIN":
                    admin_ui.home(sender, actor, state)
                else:
                    calendar(sender, actor, state)
            elif key.startswith("festive:calendar:"):
                calendar(sender, actor, state, int(key.rsplit(":", 1)[1]))
            elif key.startswith("festive:page:") and state.get("mode") == "calendar":
                page = int(key.rsplit(":", 1)[1]) if not stale_menu else 0
                calendar(sender, actor, state, page)
            elif key.startswith("festive:page:"):
                menu(
                    sender,
                    actor,
                    state,
                    state["body"],
                    state["options"],
                    int(key.rsplit(":", 1)[1]),
                )
            elif key.startswith("festive:run:"):
                day = key.rsplit(":", 1)[1]
                with get_cursor() as cur:
                    rows = domain.calendar(cur, actor)
                row = next((r for r in rows if str(r["run_date"]) == day), None)
                if not row:
                    raise domain.FestiveError("Choose a festive date.")
                options = [
                    ("festive:start:JOIN:" + day, "I'm joining", "Optional RSVP"),
                    ("festive:calendar:0", "Back to calendar", "All festive dates"),
                ]
                if row["status"] != "PUBLISHED":
                    options = [
                        (
                            "festive:start:HOST:" + day,
                            "Host a run",
                            "See available dates",
                        ),
                        options[-1],
                    ]
                d = row.get("published") or {}
                if d.get("maps_url") or "latitude" in d:
                    options.insert(
                        1, ("festive:directions:" + day, "Directions", "Meeting point")
                    )
                if d.get("route_url"):
                    options.insert(
                        1, ("festive:route:" + day, "View route", "Host's route link")
                    )
                menu(sender, actor, state, domain.public_summary(row), options)
            elif key.startswith(("festive:directions:", "festive:route:")):
                day = key.rsplit(":", 1)[1]
                with get_cursor() as cur:
                    row = next(
                        (
                            r
                            for r in domain.calendar(cur, actor)
                            if str(r["run_date"]) == day
                        ),
                        None,
                    )
                d = (row or {}).get("published") or {}
                send_run_link(sender, state, day, d, route=key.startswith("festive:route:"))
            elif key.startswith("festive:start:"):
                _, _, kind, day = key.split(":", 3)
                if kind == "HOST":
                    host_home(sender, actor, state)
                    return {"status": "festive"}
                start(sender, actor, state, kind)
                # Flow uses dynamic discovery; fallback can preselect the viewed run.
                if (
                    not capabilities(state.get("client", "auto"))["flows"]
                    and kind == "JOIN"
                ):
                    submit(sender, actor, state, {"choice": day})
            elif state.get("token"):
                if key.startswith(("festive:confirm:", "festive:confirm_remind:")):
                    if key.rsplit(":", 1)[1] != callback_revision(state):
                        raise domain.FestiveError(
                            "This confirmation is old. Use the latest form."
                        )
                    submit(
                        sender,
                        actor,
                        state,
                        {
                            "confirm": True,
                            "reminders": key.startswith("festive:confirm_remind:"),
                        },
                    )
                elif key.startswith("festive:pick:"):
                    _, _, revision, index = key.split(":")
                    if revision != callback_revision(state):
                        raise domain.FestiveError(
                            "That menu is old. Use the latest choices."
                        )
                    option = state["response"]["data"]["options"][int(index)]["id"]
                    if state["screen"] == "RSVP":
                        state["pending_distance"] = option
                        state["shown"] = ["festive:reminder:yes", "festive:reminder:no"]
                        save_chat(actor, state)
                        if capabilities(state.get("client", "auto"))["native"]:
                            transport.send(
                                transport.buttons_payload(
                                    sender,
                                    "Opt in to reminders and change/cancellation alerts for this run?",
                                    [
                                        (state["shown"][0], "Yes please"),
                                        (state["shown"][1], "No thanks"),
                                    ],
                                )
                            )
                        else:
                            say(
                                sender,
                                "Reminders and change/cancellation alerts?\n1. Yes please\n2. No thanks",
                            )
                    elif option == "REASSIGN":
                        admin_ui.search_prompt(sender, actor, state)
                    else:
                        values = {"choice": option}
                        if state["kind"] == "HOST" and state["screen"] == "CHOOSE":
                            with get_cursor() as cur:
                                row = next(
                                    r
                                    for r in domain.calendar(cur, actor)
                                    if str(r["run_date"]) == option
                                )
                            values["role"] = (
                                "COHOST"
                                if any(h["host_role"] == "LEAD" for h in row["hosts"])
                                else "LEAD"
                            )
                        submit(sender, actor, state, values)
                elif key.startswith("festive:reminder:") and state.get(
                    "pending_distance"
                ):
                    submit(
                        sender,
                        actor,
                        state,
                        {
                            "distance": state["pending_distance"],
                            "reminders": key.endswith(":yes"),
                        },
                    )
                elif state.get("screen") == "ADD_DATE" and raw_text and not key:
                    submit(sender, actor, state, {"day": raw_text})
                elif state.get("replacement_pending") and (raw_text or "").isdigit():
                    state["replacement_pending"] = False
                    submit(
                        sender,
                        actor,
                        state,
                        {"choice": "REASSIGN", "replacement": raw_text},
                    )
                elif state.get("screen") == "DETAILS" and (
                    (raw_text and "=" in raw_text) or key == "festive:location"
                ):
                    values = {
                        k: v
                        for k, v in state["response"]["data"].items()
                        if k in flows.DETAIL_FIELDS
                    }
                    values.update(state.get("editing", {}))
                    if key == "festive:location":
                        state["pin"] = button["location"]
                        save_chat(actor, state)
                        say(
                            sender,
                            "Pin received for your draft. Send the remaining fields with save_mode=draft or save_mode=submit.",
                        )
                    else:
                        for line in raw_text.splitlines():
                            k, separator, value = line.partition("=")
                            if not separator or k.strip() not in flows.DETAIL_FIELDS + [
                                "save_mode"
                            ]:
                                raise domain.FestiveError(
                                    "Use one field=value per line. Send BACK or CANCEL anytime."
                                )
                            values[k.strip()] = value.strip()
                        pin = state.get("pin") or {}
                        for k in ("latitude", "longitude"):
                            if k in pin:
                                values[k] = pin[k]
                        if "editing" in state:
                            state["editing"] = {
                                k: v for k, v in values.items() if k != "save_mode"
                            }
                        submit(sender, actor, state, values)
                else:
                    # TT commands must remain reachable during an interrupted festive form.
                    return None
            else:
                return None
    except (domain.FestiveError, ValueError, IndexError, KeyError) as exc:
        say(
            sender,
            str(exc)
            if isinstance(exc, domain.FestiveError)
            else "That choice is no longer available. Send BACK or RUNS.",
        )
    return {"status": "festive"}
