# app/services/event_code_service.py
import random
from datetime import datetime
from zoneinfo import ZoneInfo
from app.db import get_db, get_cursor

SA_TZ = ZoneInfo("Africa/Johannesburg")


def current_tt_code():
    with get_cursor(commit=False) as cur:
        cur.execute("SELECT code FROM event_codes WHERE event = 'TT' AND event_date = %s",
                    (datetime.now(SA_TZ).date(),))
        row = cur.fetchone()
        return row["code"] if row else None


def generate_tt_code(event: str = "TT") -> str:
    """
    Generates (or returns existing) TT code for today.
    Ensures ONE code per event per day.
    """
    conn = get_db()
    cur = conn.cursor()

    today = datetime.now(SA_TZ).date()

    cur.execute(
        """
        SELECT code
        FROM event_codes
        WHERE event = %s
          AND event_date = %s
        LIMIT 1
        """,
        (event, today),
    )

    row = cur.fetchone()
    if row:
        cur.close()
        conn.close()
        return row["code"]

    code = str(random.randint(1000, 9999))

    cur.execute(
        """
        INSERT INTO event_codes (event, code, event_date)
        VALUES (%s, %s, %s)
        ON CONFLICT (event, event_date)
        DO UPDATE SET code = event_codes.code
        RETURNING code
        """,
        (event, code, today),
    )
    row = cur.fetchone()

    conn.commit()
    cur.close()
    conn.close()

    return row["code"]
