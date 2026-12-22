"""Private Festival Run dashboard. One-use WhatsApp codes never enter URLs."""
import hashlib
import os
from pathlib import Path
import re
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from app.db import get_cursor
from app.flows import festival_report, festival_window

router = APIRouter(prefix="/festival", include_in_schema=False)
COOKIE = "__Host-irene-festival"
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def issue(actions, sender, practice=False):
    if not festival_window.committee(sender):
        actions.send_text(sender, "The web dashboard is restricted to authorised race organisers.")
        return {"status":"festival_web_denied"}
    code = secrets.token_hex(10).upper()
    with get_cursor() as cur:
        if practice:
            _, _, w = festival_window.read(cur)
            if not w["opens"] or w["instant"] >= w["opens"]:
                actions.send_text(sender,"Practice is closed.")
                return {"status":"festival_practice_closed"}
        cur.execute("DELETE FROM festival_dashboard_access_2027 WHERE expires<=now()")
        cur.execute("""INSERT INTO festival_dashboard_access_2027 VALUES (%s,%s,true,now()+interval '5 minutes')
                       ON CONFLICT (actor) WHERE login DO UPDATE SET digest=excluded.digest, expires=excluded.expires""",
                    (digest(code),sender))
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN") or "web-production-5cec.up.railway.app"
    url = f"https://{domain}/festival" + ("#practice" if practice else "")
    actions.send_text(sender, f"Festival Run dashboard\n{url}\n\nPrivate one-time code (5 minutes)\n{code}\n"
                              "Enter only on the dashboard. Do not forward.")
    return {"status":"festival_web"}


@router.get("")
def page():
    return HTMLResponse(Path(__file__).with_name("festival.html").read_text(), headers=HEADERS)


def result(data, status=200):
    return JSONResponse(data, status_code=status, headers=HEADERS)


@router.post("/login")
def login(request: Request):
    code = request.headers.get("X-Festival-Code","").strip().upper()
    if not re.fullmatch("[A-F0-9]{20}",code):
        return result({},401)
    with get_cursor() as cur:
        cur.execute("""DELETE FROM festival_dashboard_access_2027 WHERE digest=%s AND login
                       AND expires>now() RETURNING actor""",(digest(code),))
        row = cur.fetchone()
        if not row or not festival_window.committee(row["actor"]):
            return result({},401)
        session = secrets.token_urlsafe(32)
        cur.execute("""INSERT INTO festival_dashboard_access_2027 VALUES (%s,%s,false,now()+interval '4 hours')""",
                    (digest(session),row["actor"]))
    response = result({"ok":True})
    response.set_cookie(COOKIE,session,secure=True,httponly=True,samesite="strict",max_age=14400)
    return response


@router.post("/logout")
def logout(request: Request):
    if request.headers.get("X-Festival") != "1":
        return result({},403)
    with get_cursor() as cur:
        cur.execute("DELETE FROM festival_dashboard_access_2027 WHERE digest=%s AND NOT login",
                    (digest(request.cookies.get(COOKIE,"")),))
    response = result({})
    response.delete_cookie(COOKIE,secure=True,httponly=True,samesite="strict")
    return response


def actor(cur,request):
    cur.execute("""SELECT actor FROM festival_dashboard_access_2027 WHERE digest=%s AND NOT login
                   AND expires>now()""",(digest(request.cookies.get(COOKIE,"")),))
    row = cur.fetchone()
    return row["actor"] if row and festival_window.committee(row["actor"]) else None


@router.get("/data")
def data(request: Request, practice: bool=False):
    with get_cursor(False) as cur:
        sender = actor(cur,request)
        if not sender:
            return result({},401)
        report = festival_report.snapshot(cur,practice)
        if report is None:
            return result({},403)
        return result(report)
