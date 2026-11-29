"""Tiny SQLite step-plan cache: each video is processed once."""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from .config import DB_PATH
from .models import Plan, PlanSummary

_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.execute(
        "CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at REAL NOT NULL)"
    )
    return c


def save_plan(plan: Plan) -> Plan:
    now = time.time()
    if not plan.created_at:
        plan.created_at = now
    plan.updated_at = now
    with _lock, _conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO plans (id, data, updated_at) VALUES (?, ?, ?)",
            (plan.id, plan.model_dump_json(), now),
        )
    return plan


def get_plan(plan_id: str) -> Plan | None:
    with _lock, _conn() as c:
        row = c.execute("SELECT data FROM plans WHERE id = ?", (plan_id,)).fetchone()
    return Plan.model_validate(json.loads(row[0])) if row else None


def list_plans() -> list[PlanSummary]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT data FROM plans ORDER BY updated_at DESC").fetchall()
    out = []
    for (data,) in rows:
        p = Plan.model_validate(json.loads(data))
        out.append(
            PlanSummary(
                id=p.id,
                title=p.title,
                source_type=p.source_type,
                video_date=p.video_date,
                target_site=p.target_site,
                status=p.status,
                step_count=len(p.steps),
                extractor=p.extractor,
                updated_at=p.updated_at,
            )
        )
    return out


def delete_plan(plan_id: str) -> bool:
    with _lock, _conn() as c:
        cur = c.execute("DELETE FROM plans WHERE id = ?", (plan_id,))
    return cur.rowcount > 0
