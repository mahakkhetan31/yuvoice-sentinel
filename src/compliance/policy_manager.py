"""Policy-as-Code YAML loader, validator, versioning, and repository."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.core.schemas import PolicyDefinition, PolicyUpdateRequest
from src.database.engine import session_scope
from src.database.models import PolicyRecord, PolicyVersion


class PolicyLoadError(RuntimeError):
    """Raised when mandatory policy loading or validation fails."""


class PolicyManager:
    """Loads, validates, versions, and serves Policy-as-Code definitions."""

    def __init__(self, session_factory: sessionmaker[Session], policies_dir: Path | str = "policies") -> None:
        self.session_factory = session_factory
        self.policies_dir = Path(policies_dir)
        self._policies: Dict[str, PolicyDefinition] = {}
        self._bundle_version: str = "uninitialized"

    @property
    def bundle_version(self) -> str:
        return self._bundle_version

    def load_from_directory(self) -> List[PolicyDefinition]:
        """Load and validate all YAML policy files, then sync immutable versions to DB."""
        if not self.policies_dir.exists():
            raise PolicyLoadError(f"Policies directory does not exist: {self.policies_dir}")

        yaml_files = sorted(list(self.policies_dir.glob("*.yaml")) + list(self.policies_dir.glob("*.yml")))
        if not yaml_files:
            raise PolicyLoadError(f"No YAML policy files found in {self.policies_dir}")

        loaded: Dict[str, PolicyDefinition] = {}
        for yf in yaml_files:
            try:
                raw = yaml.safe_load(yf.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                raise PolicyLoadError(f"Malformed YAML in {yf}: {exc}") from exc

            if not isinstance(raw, dict) or "policies" not in raw or not isinstance(raw["policies"], list):
                raise PolicyLoadError(f"Policy file {yf} must contain a top-level 'policies' list")

            for item in raw["policies"]:
                try:
                    policy = PolicyDefinition.model_validate(item)
                except Exception as exc:
                    raise PolicyLoadError(f"Invalid policy schema in {yf}: {exc}") from exc
                if policy.policy_id in loaded:
                    raise PolicyLoadError(f"Duplicate policy_id '{policy.policy_id}' across policy files")
                loaded[policy.policy_id] = policy

        self._sync_to_db(list(loaded.values()))
        self._policies = loaded
        self._refresh_bundle_version()
        return list(loaded.values())

    def _sync_to_db(self, policies: List[PolicyDefinition]) -> None:
        with session_scope(self.session_factory) as db:
            for p in policies:
                existing_rec = db.get(PolicyRecord, p.policy_id)
                if existing_rec is None:
                    db.add(
                        PolicyRecord(
                            policy_id=p.policy_id,
                            active_version=p.version,
                            category=p.category,
                            description=p.description,
                            severity=p.severity.value,
                            enforcement_mode=p.enforcement_mode.value,
                            enabled=p.enabled,
                        )
                    )
                    db.flush()
                else:
                    existing_rec.active_version = p.version
                    existing_rec.category = p.category
                    existing_rec.description = p.description
                    existing_rec.severity = p.severity.value
                    existing_rec.enforcement_mode = p.enforcement_mode.value
                    existing_rec.enabled = p.enabled

                ver_stmt = select(PolicyVersion).where(
                    PolicyVersion.policy_id == p.policy_id,
                    PolicyVersion.version == p.version,
                )
                existing_ver = db.execute(ver_stmt).scalar_one_or_none()
                if existing_ver is None:
                    dump_json = p.model_dump(mode="json")
                    db.add(
                        PolicyVersion(
                            policy_id=p.policy_id,
                            version=p.version,
                            effective_date=p.effective_date,
                            enabled=p.enabled,
                            definition_yaml=yaml.safe_dump(dump_json, sort_keys=False),
                            definition_json=json.dumps(dump_json),
                        )
                    )

    def _refresh_bundle_version(self) -> None:
        signature_items = sorted(
            (p.policy_id, p.version, p.enabled, p.required_action.value)
            for p in self._policies.values()
        )
        digest = hashlib.sha256(json.dumps(signature_items).encode("utf-8")).hexdigest()[:8]
        versions = sorted({p.version for p in self._policies.values()})
        lead = versions[-1] if versions else "0.0.0"
        self._bundle_version = f"{lead}+{digest}"

    def list_policies(self, enabled_only: bool = False) -> List[PolicyDefinition]:
        items = list(self._policies.values())
        if enabled_only:
            items = [p for p in items if p.enabled]
        return sorted(items, key=lambda p: p.policy_id)

    def get_active_policies(self, as_of: Optional[date] = None) -> List[PolicyDefinition]:
        cutoff = as_of or date.today()
        return [
            p for p in self.list_policies(enabled_only=True)
            if p.effective_date <= cutoff
        ]

    def get_policy(self, policy_id: str) -> Optional[PolicyDefinition]:
        return self._policies.get(policy_id)

    def create_policy(self, policy: PolicyDefinition) -> PolicyDefinition:
        if policy.policy_id in self._policies:
            raise ValueError(f"Policy '{policy.policy_id}' already exists; use update_policy to publish a new version.")
        self._sync_to_db([policy])
        self._policies[policy.policy_id] = policy
        self._refresh_bundle_version()
        return policy

    def update_policy(self, policy_id: str, update: PolicyUpdateRequest) -> PolicyDefinition:
        """Publish a new immutable PolicyVersion without altering historical audit records."""
        current = self._policies.get(policy_id)
        if current is None:
            raise KeyError(f"Unknown policy_id: {policy_id}")
        if update.version == current.version:
            raise ValueError(
                f"New version '{update.version}' must differ from current active version '{current.version}'."
            )

        updated_data = current.model_dump()
        for field in [
            "description",
            "severity",
            "enforcement_mode",
            "conditions",
            "detection_requirements",
            "required_action",
            "fallback_template",
            "enabled",
            "version",
            "effective_date",
        ]:
            val = getattr(update, field)
            if val is not None:
                updated_data[field] = val

        new_policy = PolicyDefinition.model_validate(updated_data)
        self._sync_to_db([new_policy])
        self._policies[policy_id] = new_policy
        self._refresh_bundle_version()
        return new_policy

    def get_policy_history(self, policy_id: str) -> List[PolicyDefinition]:
        with session_scope(self.session_factory) as db:
            rows = db.execute(
                select(PolicyVersion)
                .where(PolicyVersion.policy_id == policy_id)
                .order_by(PolicyVersion.id.asc())
            ).scalars().all()
            return [PolicyDefinition.model_validate_json(r.definition_json) for r in rows]
