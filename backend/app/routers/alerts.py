"""Alerts with active-dedup + resolution."""
from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..database import db_session
from .helpers import require_write_key

router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference_type: Literal["train", "station"] = Field(description="'train' or 'station'")
    reference_id: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_.:-]+$")
    alert_type: str = Field(default="delay", min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_:-]*$")
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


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
    alert_type: str = "",
    reference_id: str = "",
    since: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=1000),
    pageSize: int | None = Query(None, alias="pageSize", ge=1, le=1000),
    limit: int | None = Query(None, ge=1, le=1000),
):
    """Paginated alert list. Defaults to active alerts (the dashboard only wants
    the open ones every poll); pass status=all to see resolved too. `since` is an
    ISO timestamp to page forward in time."""
    if not status:
        status = "active"
    if pageSize is not None:
        page_size = pageSize
    elif limit is not None:
        page_size = limit  # backwards-compatible alias for older dashboards
    where: list[str] = []
    params: list[str | int] = []
    if status.lower() != "all":
        where.append("status = ?")
        params.append(status)
    if severity:
        where.append("severity = ?")
        params.append(severity)
    if alert_type:
        where.append("alert_type = ?")
        params.append(alert_type)
    if reference_id:
        where.append("reference_id = ?")
        params.append(reference_id)
    if since:
        where.append("created_at >= ?")
        params.append(since)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    offset = (page - 1) * page_size
    with db_session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM alerts{where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM alerts{where_sql} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        active = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE status = 'active'").fetchone()[0]
    alerts = [_row(r) for r in rows]
    return {"alerts": alerts, "total": total, "active": active,
            "page": page, "page_size": page_size, "pageSize": page_size}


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
