"""Post-race figures, recognition and one committee-confirmed thank-you per volunteer."""
from collections import defaultdict
from datetime import datetime
import requests

from app import graph_api
from app.config import WHATSAPP_TOKEN
from app.flows import festival_messages as messages, festival_window as window

TEMPLATE = "irene_festival_thanks_2027"
TEMPLATE_ID = "2351735132341670"
BODY = ("Irene Festival Run · 22 March 2027. Thank you for volunteering at the race. "
        "Your support helped make the day possible. With gratitude, the race committee. "
        "Reply VOLUNTEER ALERTS OFF to stop volunteer updates.")


def verify_template():
    try:
        response = requests.get(f"{graph_api.BASE}/{TEMPLATE_ID}",
                                params={"fields":"status,name,language,components"},
                                headers={"Authorization":f"Bearer {WHATSAPP_TOKEN}"}, timeout=(2, 5))
        response.raise_for_status()
        data = response.json()
        if (data["status"] == "APPROVED" and data["name"] == TEMPLATE and data["language"] == "en_US"
                and any(c.get("type") == "BODY" and c.get("text") == BODY for c in data["components"])):
            return
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    raise ValueError("Could not verify the approved Meta template. Nothing was queued.")


def can_send(now):
    return now >= window.LIMIT


def summary(d, consent):
    people = {p["id"]: p["name"] for p in d["people"]}
    sent = {a["volunteer"]: a["status"] for a in d["alerts"] if a["kind"] == "Thank you"}
    shifts = {s["id"]: s for s in d["shifts"]}
    counts = {}
    def group(key, label):
        return counts.setdefault(key, dict(name=label, required=shifts.get(key, {}).get("needed"),
                                           present=0, absent=0, unknown=0))
    for key, s in shifts.items():
        group(key, s["name"]+" - "+s["start"])
    contributors = defaultdict(list)
    assigned = set()
    for o in d["offers"]:
        mid = o["volunteer"]
        status = o["attendance"]
        if status == "Expected" and o["status"] not in ("Pending","Accepted"):
            continue
        assigned.add(mid)
        row = group(o["duty"], o["label"])
        if status == "Checked in":
            row["present"] += 1
            contributors[mid].append(o)
        elif status == "No-show":
            row["absent"] += 1
        else:
            row["unknown"] += 1
    recognition = []
    for mid, offers in contributors.items():
        periods = len({o["slot"] for o in offers})
        recognition.append(dict(id=mid, name=people.get(mid, f"#{mid}"), named=mid in people,
                                duties=[o["label"]+" ("+o["slot"]+")" for o in offers],
                                distinction="Multi-period service" if periods > 1 else "Volunteer service",
                                thanks=sent.get(mid) or ("Ready" if mid in consent else "No opt-in")))
    recognition.sort(key=lambda r: (r["name"].casefold(), r["id"]))
    return dict(assigned=len(assigned), present=len(recognition), shifts=list(counts.values()),
                recognition=recognition, body=BODY, open=d["practice"] or can_send(datetime.fromisoformat(d["time"])),
                **{key:sum(s[key] for s in counts.values()) for key in ("absent","unknown")},
                checkins=sum(s["present"] for s in counts.values()))


def eligible(cur, practice, member=0):
    source = ("festival_practice_2027 v" if practice else
              "festival_volunteers_2027 v JOIN members m ON m.id=v.member_id AND m.popia_acknowledged AND m.phone=v.thanks_phone")
    consent = "AND v.thanks_opted" if practice else ""
    cur.execute(f"""SELECT DISTINCT v.member_id FROM {source}
                    JOIN festival_offers_2027 o ON o.volunteer=v.member_id AND o.practice=%s
                    WHERE v.confirmed IS NOT NULL AND o.attendance='Checked in' {consent}
                    AND (%s=0 OR v.member_id=%s)""", (practice, member, member))
    return {r["member_id"] for r in cur.fetchall()}


def send(cur, c):
    if not c.practice and not can_send(datetime.now(window.TZ)):
        raise ValueError("Official thank-yous open on 23 March 2027 SAST.")
    if not messages.options(cur, c.practice)["notify_volunteers"]:
        raise ValueError("Volunteer notifications are paused.")
    ids = eligible(cur, c.practice, c.member)
    cur.execute("""SELECT volunteer FROM festival_alerts_2027
                   WHERE practice=%s AND dispatch='thanks-2027'""", (c.practice,))
    ids.difference_update(r["volunteer"] for r in cur.fetchall())
    if not ids or sorted(ids) != sorted(c.recipients):
        raise ValueError("Recipient list changed or already thanked. Refresh and review.")
    if not c.practice:
        verify_template()
    count = sum(messages.queue(cur, c.practice, mid, "Thank you", BODY, "Recognition", "thanks-2027")
                for mid in sorted(ids))
    return ("Simulated" if c.practice else "Queued") + f" {count} thank-you messages"
