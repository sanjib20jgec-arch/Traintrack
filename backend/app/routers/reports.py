"""Exportable operations reports (CSV and JSON), with explicit DEMO provenance."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ..database import db_session
from ..simulation import TelemetryHub
from .helpers import get_hub, train_item

router = APIRouter(tags=["reports"])


@router.get("/export")
@router.get("/reports/export", include_in_schema=False)
def export_report(
    format: str = Query("json", pattern="^(json|csv)$"),
    hub: TelemetryHub = Depends(get_hub),
):
    with db_session() as conn:
        train_rows = conn.execute("SELECT * FROM trains ORDER BY train_number").fetchall()
        alert_rows = conn.execute("SELECT * FROM alerts ORDER BY created_at DESC, id DESC LIMIT 1000").fetchall()
    trains = [train_item(row, hub) for row in train_rows]
    alerts = [{
        "id": r["id"], "reference_type": r["reference_type"], "reference_id": r["reference_id"],
        "alert_type": r["alert_type"], "severity": r["severity"], "title": r["title"],
        "description": r["description"], "status": r["status"], "created_at": r["created_at"],
        "resolved_at": r["resolved_at"],
    } for r in alert_rows]
    generated_at = datetime.now(timezone.utc).isoformat()
    if format == "csv":
        output = io.StringIO()
        fields = [
            "train_number", "train_name", "origin", "destination", "zone", "status",
            "delay_minutes", "speed_kmh", "route_progress", "data_freshness", "anomaly_types",
        ]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for train in trains:
            writer.writerow({
                **{key: train.get(key) for key in fields if key != "anomaly_types"},
                "anomaly_types": ";".join(train.get("anomaly_types") or []),
            })
        return Response(
            content=output.getvalue(), media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=traintrack-ops.csv"},
        )
    return {
        "generated_at": generated_at,
        "mode": "DEMO (simulated telemetry) — not a live NTES feed",
        "trains": trains,
        "alerts": alerts,
        "summary": {
            "trains": len(trains),
            "active_alerts": sum(a["status"] == "active" for a in alerts),
            "average_delay_minutes": round(
                sum(float(t.get("delay_minutes") or 0) for t in trains) / len(trains), 1
            ) if trains else 0,
        },
    }
