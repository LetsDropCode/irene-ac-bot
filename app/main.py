# app/main.py
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from app.webhook import router as webhook_router
from app.festival_dashboard import router as festival_dashboard_router
from app.festive_endpoint import router as festive_router
from app.config import ENV, JOB_RUNNER_BATCH_SIZE, JOB_RUNNER_TOKEN, validate_configuration
from app.migrations import require_current_schema
from app.services.health_service import get_readiness, get_system_health
from app.services.job_queue_service import run_due_jobs
from app.services.message_housekeeping import run_daily as maintain_messages
from app.services.incomplete_reminder_service import queue_incomplete_submission_reminders
from app.services.monthly_engagement_service import queue_monthly_recaps
from app.services.monthly_email_schedule_service import queue_monthly_attendance_email
from app.branding import BARK, DEEP_PURPLE, LEAF_GREEN, LOGO_PATH, TURQUOISE

app = FastAPI()
app.mount("/assets", StaticFiles(directory="app/static"), name="assets")

@app.on_event("startup")
def startup():
    # Uvicorn configures its own loggers, not the application's. Emit the
    # processing/delivery timings needed to verify live response latency.
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False
    validate_configuration()
    require_current_schema()

app.include_router(webhook_router)
app.include_router(festival_dashboard_router)
app.include_router(festive_router)

@app.get("/")
def read_root():
    return {
        "status": "ok",
        "env": ENV
    }


@app.get("/brand", response_class=HTMLResponse, include_in_schema=False)
def brand_preview():
    """A small, public reference page for the Irene AC bot identity."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Irene AC Bot</title><style>
body{{margin:0;font-family:Arial,sans-serif;background:#f2fbfa;color:{DEEP_PURPLE}}}
main{{max-width:680px;margin:48px auto;padding:32px;text-align:center;background:#fff;border-top:8px solid {TURQUOISE};border-radius:18px;box-shadow:0 12px 40px #342b8220}}
img{{width:116px;height:116px;object-fit:contain}} h1{{margin:12px 0 8px}} p{{color:{BARK};line-height:1.55}}
.palette{{display:flex;justify-content:center;gap:12px;margin-top:24px}} .swatch{{width:52px;height:52px;border-radius:50%}}
</style></head><body><main><img src="{LOGO_PATH}" alt="Irene Athletics Club tree logo">
<h1>Irene AC TT Bot</h1><p>Weekly time-trial check-ins, results and progress for Irene Athletics Club.</p>
<div class="palette" aria-label="Irene AC colour palette"><i class="swatch" style="background:{TURQUOISE}"></i><i class="swatch" style="background:{LEAF_GREEN}"></i><i class="swatch" style="background:{DEEP_PURPLE}"></i><i class="swatch" style="background:{BARK}"></i></div>
</main></body></html>"""

@app.get("/live")
def live():
    return {"status": "alive"}


@app.get("/ready")
def ready():
    result = get_readiness()
    status_code = 200 if result["status"] == "ready" else 503
    return JSONResponse(result, status_code=status_code)


@app.get("/health")
def health():
    result = get_system_health()
    # Queue failures and data-quality warnings need attention, but the web
    # process can still serve requests. Only an unavailable DB returns 503.
    status_code = 503 if result["status"] == "error" else 200
    return JSONResponse(result, status_code=status_code)


@app.post("/jobs/run")
def run_jobs(x_job_token: str | None = Header(default=None)):
    if JOB_RUNNER_TOKEN and x_job_token != JOB_RUNNER_TOKEN:
        raise HTTPException(status_code=403, detail="Forbidden")

    if not JOB_RUNNER_TOKEN and ENV not in {"development", "test"}:
        raise HTTPException(status_code=503, detail="JOB_RUNNER_TOKEN is not configured")

    reminder_result = queue_incomplete_submission_reminders()
    recap_result = queue_monthly_recaps()
    email_result = queue_monthly_attendance_email()
    from app.services.festive_notifications import schedule as schedule_festive
    try:
        schedule_festive()
    except Exception:
        logging.getLogger(__name__).exception("Festive scheduling failed; continuing the TT job runner")
    from app.services.festive_weekly_service import schedule as schedule_weekly
    try:
        schedule_weekly()
    except Exception:
        logging.getLogger(__name__).exception("Festive weekly scheduling failed; retrying on the next runner tick")
    try:
        from app.flows.festival_messages import schedule as schedule_reminders
        schedule_reminders()
    except Exception:
        logging.getLogger(__name__).exception("Festival reminder scheduling failed")
    processed = run_due_jobs(JOB_RUNNER_BATCH_SIZE)
    try:
        maintain_messages()
    except Exception:
        logging.getLogger(__name__).exception("Message housekeeping failed; retrying on next tick")
    return {
        "status": "ok",
        "processed": processed,
        "reminder_candidates": reminder_result["queued"],
        "recap_candidates": recap_result["queued"],
        "monthly_email_candidates": email_result["queued"],
    }
