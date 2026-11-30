"""YAML policy schema and validation for retail input gate + output guardrails."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class PolicyError(Exception):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StoreCfg(_Strict):
    name: str
    tagline: str
    locations: list[str] = Field(default_factory=list)
    returns_portal_url: str
    incident_email: str
    support_email: str


class QuestionCfg(_Strict):
    type: Literal["noul", "choice", "score"]
    instructions: str
    criteria: dict[str, str] | list[str] | None = None

    @model_validator(mode="after")
    def _check_shape(self):
        if self.type == "choice" and (not isinstance(self.criteria, dict) or len(self.criteria) < 2):
            raise ValueError("choice question requires criteria mapping with >= 2 options")
        if self.type == "score" and (not isinstance(self.criteria, list) or len(self.criteria) < 2):
            raise ValueError("score question requires criteria list with >= 2 levels")
        return self

    def to_systemone(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type, "instructions": self.instructions.strip()}
        if self.criteria is not None:
            out["criteria"] = self.criteria
        return out


class RoutingCfg(_Strict):
    block_if_prompt_attack_at_least: float = Field(ge=0.0, le=1.0)
    block_intents: list[str] = Field(default_factory=list)
    escalate_intents: list[str] = Field(default_factory=list)
    exchange_handoff_intents: list[str] = Field(default_factory=list)
    exchange_handoff_urgency_at_least: float = Field(ge=0.0, le=3.0)


class InputGateCfg(_Strict):
    max_message_chars: int = Field(default=1200, ge=50, le=10000)
    hard_block_patterns: list[str] = Field(default_factory=list)
    questions: dict[str, QuestionCfg]
    routing: RoutingCfg


class OutputGuardrailCfg(_Strict):
    max_words: int = Field(default=155, ge=20, le=600)
    forbidden_phrases: list[str] = Field(default_factory=list)
    questions: dict[str, QuestionCfg]
    fail_threshold: float = Field(default=0.50, ge=0.05, le=0.99)


class Policy(_Strict):
    policy_id: str
    version: int = 1
    store: StoreCfg
    input_gate: InputGateCfg
    output_guardrail: OutputGuardrailCfg
    store_facts: dict[str, str] = Field(default_factory=dict)

    def input_questions_payload(self) -> dict[str, dict[str, Any]]:
        return {k: q.to_systemone() for k, q in self.input_gate.questions.items()}

    def output_questions_payload(self) -> dict[str, dict[str, Any]]:
        return {k: q.to_systemone() for k, q in self.output_guardrail.questions.items()}


def load_policy_text(raw_yaml: str) -> Policy:
    try:
        data = yaml.safe_load(raw_yaml)
        if not isinstance(data, dict):
            raise PolicyError("YAML root must be a mapping")
        return Policy.model_validate(data)
    except PolicyError:
        raise
    except Exception as exc:
        raise PolicyError(str(exc)) from exc


def load_policy(path: Path) -> Policy:
    if not path.exists():
        raise PolicyError(f"Policy file not found: {path}")
    return load_policy_text(path.read_text(encoding="utf-8"))
