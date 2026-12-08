import os
import sqlite3
import ipaddress
from pathlib import Path
from contextlib import closing
from flask import request, current_app


def security_db_path():
    if os.environ.get("RENDER") == "true":
        if not os.path.ismount("/var/data"):
            raise RuntimeError("Persistent disk unavailable")
        return Path("/var/data/security.db")

    return Path(current_app.instance_path) / "security.db"


def clean_ip(value):
    try:
        return str(ipaddress.ip_address(value))
    except (ValueError, TypeError):
        return ""


def connect_security():
    path = security_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=2)
    conn.row_factory = sqlite3.Row

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS security_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                event_type TEXT NOT NULL,
                outcome TEXT NOT NULL,
                account TEXT,
                path TEXT,
                peer_ip TEXT,
                reported_ip TEXT,
                request_id TEXT,
                user_agent TEXT,
                details TEXT
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS security_created_idx
            ON security_events(created_at)
        """)

        conn.commit()
        return conn

    except Exception:
        conn.close()
        raise


def record_event(event_type, outcome, account="", details=""):
    try:
        with closing(connect_security()) as conn:
            with conn:
                conn.execute("""
                    INSERT INTO security_events
                    (event_type, outcome, account, path,
                     peer_ip, reported_ip, request_id,
                     user_agent, details)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    event_type,
                    outcome,
                    str(account)[:254],
                    request.path[:200],
                    clean_ip(request.remote_addr),
                    clean_ip(request.headers.get("CF-Connecting-IP")),
                    request.headers.get("Rndr-Id", "")[:100],
                    request.headers.get("User-Agent", "")[:300],
                    str(details)[:300]
                ))

                conn.execute("""
                    DELETE FROM security_events
                    WHERE created_at < datetime('now', '-90 days')
                """)

    except Exception:
        current_app.logger.warning(
            "Security activity could not be recorded"
        )


def recent_activity():
    with closing(connect_security()) as conn:
        events = conn.execute("""
            SELECT * FROM security_events
            WHERE created_at >= datetime('now', '-90 days')
            ORDER BY id DESC
            LIMIT 200
        """).fetchall()

        counts = conn.execute("""
            SELECT event_type, outcome, COUNT(*) AS total
            FROM security_events
            WHERE created_at >= datetime('now', '-1 day')
            GROUP BY event_type, outcome
        """).fetchall()

        return events, counts
