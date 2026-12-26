"""Operator-facing configuration for anomaly and delay alert thresholds."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..database import db_session
from ..rules import DEFAULT_RULES, load_rules, save_rule, validate_rule
from .helpers import require_write_key

router = APIRouter(prefix="/rules", tags=["rules"])


class RuleUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: float = Field(allow_inf_nan=False)


@router.get("")
@router.get("/", include_in_schema=False)
def list_rules():
    with db_session() as conn:
        rules = load_rules(conn)
    return {"rules": rules, "defaults": DEFAULT_RULES, "mode": "DEMO configurable thresholds"}


@router.post("", dependencies=[Depends(require_write_key)])
@router.post("/", dependencies=[Depends(require_write_key)], include_in_schema=False)
def create_rule(body: RuleUpdate):
    try:
        validate_rule(body.key, body.value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with db_session() as conn:
        rules = save_rule(conn, body.key, body.value)
    return {"updated": body.key, "rules": rules}


@router.put("/{key}", dependencies=[Depends(require_write_key)])
def update_rule(key: str, body: RuleUpdate):
    if body.key != key:
        raise HTTPException(422, "Path key and body key must match")
    try:
        validate_rule(key, body.value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with db_session() as conn:
        rules = save_rule(conn, key, body.value)
    return {"updated": key, "rules": rules}
