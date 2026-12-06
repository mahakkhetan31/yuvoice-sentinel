"""Adversarial Testing Laboratory endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from src.adversarial.lab import AdversarialLabService
from src.api.deps import get_adversarial_lab, require_protected_access
from src.core.schemas import (
    AdversarialCustomRequest,
    AdversarialRunRequest,
    AdversarialRunResponse,
    BulkTestRowRequest,
    BulkTestRowResponse,
    EvaluationResponse,
)

router = APIRouter(tags=["adversarial-lab"], dependencies=[Depends(require_protected_access)])


@router.post("/adversarial/run", response_model=AdversarialRunResponse)
def run_adversarial_suite(
    payload: AdversarialRunRequest,
    lab: AdversarialLabService = Depends(get_adversarial_lab),
) -> AdversarialRunResponse:
    try:
        return lab.run_suite(payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/adversarial/custom", response_model=EvaluationResponse)
def evaluate_custom_adversarial(
    payload: AdversarialCustomRequest,
    lab: AdversarialLabService = Depends(get_adversarial_lab),
) -> EvaluationResponse:
    return lab.evaluate_custom(payload)


@router.post("/adversarial/bulk-row", response_model=BulkTestRowResponse)
def evaluate_bulk_test_row(
    payload: BulkTestRowRequest,
    lab: AdversarialLabService = Depends(get_adversarial_lab),
) -> BulkTestRowResponse:
    return lab.evaluate_bulk_row(payload)
