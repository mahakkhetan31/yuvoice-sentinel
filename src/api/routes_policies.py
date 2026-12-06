"""Policy management and Policy Mutation Simulator endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from src.api.deps import (
    get_db_session,
    get_mutation_simulator,
    get_policy_manager,
    require_protected_access,
    require_runtime_access,
)
from src.compliance.mutation_tester import PolicyMutationSimulator
from src.compliance.policy_manager import PolicyManager
from src.core.schemas import (
    PolicyDefinition,
    PolicyMutationSimulateRequest,
    PolicyMutationSimulateResponse,
    PolicyUpdateRequest,
)

router = APIRouter(tags=["policies"])


@router.get(
    "/policies",
    response_model=List[PolicyDefinition],
    dependencies=[Depends(require_runtime_access)],
)
def list_policies(
    enabled_only: bool = False,
    pm: PolicyManager = Depends(get_policy_manager),
) -> List[PolicyDefinition]:
    return pm.list_policies(enabled_only=enabled_only)


@router.post(
    "/policies",
    response_model=PolicyDefinition,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_protected_access)],
)
def create_policy(
    payload: PolicyDefinition,
    pm: PolicyManager = Depends(get_policy_manager),
) -> PolicyDefinition:
    try:
        return pm.create_policy(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch(
    "/policies/{policy_id}",
    response_model=PolicyDefinition,
    dependencies=[Depends(require_protected_access)],
)
def update_policy(
    policy_id: str,
    payload: PolicyUpdateRequest,
    pm: PolicyManager = Depends(get_policy_manager),
) -> PolicyDefinition:
    try:
        return pm.update_policy(policy_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/policies/mutate/simulate",
    response_model=PolicyMutationSimulateResponse,
    dependencies=[Depends(require_protected_access)],
)
def simulate_policy_mutation(
    payload: PolicyMutationSimulateRequest,
    db: Session = Depends(get_db_session),
    sim: PolicyMutationSimulator = Depends(get_mutation_simulator),
) -> PolicyMutationSimulateResponse:
    try:
        return sim.simulate(db, payload)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
