"""Usage telemetry API.

Exposes usage data, token metrics, estimated costs, and fallback occurrences.
"""

from fastapi import APIRouter, Query, Request

from vexgateway import db

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("")
async def get_usage(
    request: Request,
    session_id: str | None = Query(None),
    provider_id: str | None = Query(None),
):
    """Retrieve usage statistics and cost estimations."""
    db_path = request.app.state.usage_meter.db_path

    summary = await db.get_usage_summary(db_path, session_id, provider_id)
    records = await db.list_usage_metrics(db_path, session_id, provider_id)

    return {
        "summary": summary,
        "records": records,
    }
