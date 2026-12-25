"""Alerts with active-dedup + resolution."""
from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..database import db_session
from .helpers import require_write_key

router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertCreate(BaseModel):
    reference_type: Literal["train", "station"] = Field(description="'train' or 'station'")
    reference_id: str = Field(min_length=1, max_length=32)
    alert_type: str = Field(default="delay", min_length=1, max_length=40)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None


def _row(r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "reference_type": r["reference_type"],
        "reference_id": r["reference_id"], "alert_type": r["alert_type"],
        "severity": r["severity"], "title": r["title"],
        "description": r["description"], "status": r["status"],
        "created_at": r["created_at"], "resolved_at": r["resolved_at"],
    }


@router.get("")
@router.get("/", include_in_schema=False)
def list_alerts(
    status: str = "",
    severity: str = "",
    reference_id: str = "",
    limit: int = Query(200, ge=1, le=1000),
):
    q = "SELECT * FROM alerts WHERE 1=1"
    params: list[str | int] = []
    if status:
        q += " AND status = ?"; params.append(status)
    if severity:
        q += " AND severity = ?"; params.append(severity)
    if reference_id:
        q += " AND reference_id = ?"; params.append(reference_id)
    q += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(limit)
    with db_session() as conn:
        rows = conn.execute(q, params).fetchall()
        active = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE status = 'active'").fetchone()[0]
    alerts = [_row(r) for r in rows]
    return {"alerts": alerts, "total": len(alerts), "active": active}


@router.post("", dependencies=[Depends(require_write_key)])
@router.post("/", dependencies=[Depends(require_write_key)], include_in_schema=False)
def create_alert(body: AlertCreate):
    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM alerts WHERE reference_type = ? AND reference_id = ?"
            " AND alert_type = ? AND status = 'active'",
            (body.reference_type, body.reference_id, body.alert_type),
        ).fetchone()
        if existing:
            return _row(existing)  # dedup: active alert already exists
        cur = conn.execute(
            "INSERT INTO alerts(reference_type, reference_id, alert_type, severity,"
            " title, description, status) VALUES (?, ?, ?, ?, ?, ?, 'active')",
            (body.reference_type, body.reference_id, body.alert_type, body.severity,
             body.title, body.description),
        )
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row(row)


@router.post("/{alert_id}/resolve", dependencies=[Depends(require_write_key)])
def resolve_alert(alert_id: int):
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now')"
            " WHERE id = ?",
            (alert_id,),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, f"Alert {alert_id} not found")
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
    return _row(row)
