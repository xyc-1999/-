from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VerificationResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["PASS", "REVISE", "CLARIFY", "HANDOFF"]
    passed: bool
    correct: bool
    complete: bool
    relevant: bool
    has_fabricated_source: bool
    has_unsupported_promise: bool
    issues: list[str] = Field(max_length=8)


def can_publish(check):
    if isinstance(check, bool):
        return check
    return (check.action == "PASS" and check.passed and check.correct and check.complete and check.relevant
            and not check.has_fabricated_source and not check.has_unsupported_promise
            and not check.issues)
