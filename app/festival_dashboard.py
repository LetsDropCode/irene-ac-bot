"""Private Festival Run dashboard. One-use WhatsApp codes never enter URLs."""
import hashlib
import os
from pathlib import Path
import re
import secrets

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from app.db import get_cursor
from app.flows import festival_report, festival_window, festival_web as web

router = APIRouter(prefix="/festival", include_in_schema=False)
COOKIE = "__Host-irene-festival-editor"
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}


def digest(value):
    return hashlib.sha256(("festival-editor-v1:"+value).encode()).hexdigest()


def issue(actions, sender, practice=False):
    if not festival_window.committee(sender):
        actions.send_text(sender, "The web dashboard is restricted to authorised race organisers.")
        return {"status":"festival_web_denied"}
    with get_cursor() as cur:
        if practice:
            _, _, w = festival_window.read(cur)
            if not w["opens"] or w["instant"] >= w["opens"]:
                actions.send_text(sender,"Practice is closed.")
                return {"status":"festival_practice_closed"}
        cur.execute("DELETE FROM festival_dashboard_access_2027 WHERE expires<=now()")
        cur.execute("SELECT pg_advisory_xact_lock(2027032205)")
        cur.execute("SELECT digest FROM festival_dashboard_access_2027 WHERE login")
        pending = {row["digest"] for row in cur.fetchall()}
        while True:
            code = f"{secrets.randbelow(100000):05d}"
            if digest(code) not in pending:
                break
        cur.execute("""INSERT INTO festival_dashboard_access_2027 VALUES (%s,%s,true,now()+interval '5 minutes')
                       ON CONFLICT (actor) WHERE login DO UPDATE SET digest=excluded.digest, expires=excluded.expires""",
                    (digest(code),sender))
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN") or "web-production-5cec.up.railway.app"
    url = f"https://{domain}/festival" + ("#practice" if practice else "")
    actions.send_text(sender, f"Festival Run dashboard\n{url}\n\nPrivate 5-digit code (5 minutes)\n{code}\n"
                              "Enter only on the dashboard. Do not forward.")
    return {"status":"festival_web"}


@router.get("")
def page():
    return HTMLResponse(Path(__file__).with_name("festival.html").read_text(), headers=HEADERS)


def result(data, status=200):
    return JSONResponse(data, status_code=status, headers=HEADERS)


@router.post("/login")
def login(request: Request):
    code = request.headers.get("X-Festival-Code","").strip()
    if not re.fullmatch("[0-9]{5}",code):
        return result({},401)
    with get_cursor() as cur:
        # Code-only login has no account identifier. Share the attempt limit across replicas.
        cur.execute("SELECT pg_advisory_xact_lock(2027032205)")
        cur.execute("""SELECT count(*) AS failures FROM festival_history_2027
                       WHERE kind='Invalid login code' AND occurred>now()-interval '5 minutes'""")
        if cur.fetchone()["failures"] >= 5:
            return result({},429)
        cur.execute("""DELETE FROM festival_dashboard_access_2027 WHERE digest=%s AND login
                       AND expires>now() RETURNING actor""",(digest(code),))
        row = cur.fetchone()
        if not row or not festival_window.committee(row["actor"]):
            cur.execute("SELECT 1 FROM festival_dashboard_access_2027 WHERE login AND expires>now() LIMIT 1")
            if cur.fetchone():
                web.audit(cur,"","Invalid login code",False)
            return result({},401)
        web.audit(cur,row["actor"],"Signed in",request.headers.get("X-Festival")=="practice")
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
        sender = actor(cur,request)
        if sender:
            web.audit(cur,sender,"Signed out",request.headers.get("X-Festival-Mode")=="practice")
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


@router.get("/manual")
def manual(request: Request, practice: bool = False):
    from app.services import festival_manual
    with get_cursor(False) as cur:
        if not actor(cur, request):
            return result({}, 401)
        try:
            pdf = festival_manual.read(cur, practice)
        except PermissionError:
            return result({}, 403)
    if not pdf:
        return result({}, 503)
    return Response(pdf, media_type="application/pdf", headers={
        **HEADERS, "Content-Disposition": f'attachment; filename="{festival_manual.FILENAME}"',
    })


@router.get("/data")
def data(request: Request, practice: bool=False):
    with get_cursor(False) as cur:
        consistent(cur)
        sender = actor(cur,request)
        if not sender:
            return result({},401)
        report = festival_report.snapshot(cur,practice)
        if report is None:
            return result({},403)
        return result(web.enrich(cur,report,sender))


def consistent(cur):
    # Integration fixtures already own a transaction.
    if not cur.connection.get_transaction_status():
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")


@router.post("/change")
def update(request:Request, change:web.Change):
    if request.headers.get("X-Festival") != ("practice" if change.practice else "official"):
        return result({},403)
    try:
        with get_cursor() as cur:
            sender=actor(cur,request)
            if not sender:
                return result({},401)
            message=web.change(cur,sender,change)
        return result(dict(message=message))
    except ValueError as exc:
        return result(dict(message=str(exc)),409)


@router.post("/export")
def export(request:Request,practice:bool,kind:str,fmt:str,shift:str="",member:int=0):
    from app.festival_exports import build, TITLES
    if request.headers.get("X-Festival") != ("practice" if practice else "official"):
        return result({},403)
    try:
        with get_cursor() as cur:
            consistent(cur)
            sender=actor(cur,request)
            if not sender:
                return result({},401)
            report=festival_report.snapshot(cur,practice)
            if not report:
                return result({},403)
            content=build(web.enrich(cur,report,sender),kind,shift,fmt,member)
            web.audit(cur,sender,"Exported "+TITLES[kind]+" - "+fmt,practice)
    except ValueError as exc:
        return result(dict(message=str(exc)),400)
    scope="practice" if practice else "official"
    mime="application/pdf" if fmt=="pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(content,media_type=mime,headers={**HEADERS,
                    "Content-Disposition":f'attachment; filename="festival-{scope}-{kind}.{fmt}"'})
