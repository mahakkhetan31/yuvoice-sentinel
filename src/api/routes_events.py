"""Event ingestion and runtime intervention gateway routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.api.deps import get_pipeline, require_runtime_access
from src.core.schemas import (
    ConversationEventInput,
    EvaluationResponse,
    GatewayEvaluateRequest,
)
from src.intervention.pipeline import SentinelPipeline

router = APIRouter(tags=["ingestion-gateway"], dependencies=[Depends(require_runtime_access)])


@router.post("/events/ingest", response_model=EvaluationResponse)
async def ingest_event(
    payload: ConversationEventInput,
    pipeline: SentinelPipeline = Depends(get_pipeline),
) -> EvaluationResponse:
    return await pipeline.process_event_async(payload)


@router.post("/gateway/evaluate", response_model=EvaluationResponse)
async def evaluate_gateway(
    payload: GatewayEvaluateRequest,
    pipeline: SentinelPipeline = Depends(get_pipeline),
) -> EvaluationResponse:
    return await pipeline.process_event_async(payload)
