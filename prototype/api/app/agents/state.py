"""本轮问题、证据和处理状态。"""
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True)
class DialogueContext:
    session_id: str
    revision: int
    generation_id: str
    question: str
    subject_scope: tuple[str, ...]  # API 已授权的有效学科交集
    deadline: float  # asyncio 事件循环单调时钟，包含已消耗的排队时间
    execution_token: str
    history: tuple[str, ...] = ()
    clarification_count: int = 0  # 同一未解决问题，由调用方恢复
    conversation: tuple[tuple[str, str], ...] = ()
    standalone_question: str = ""  # 结合上下文改写后的独立语义问题


@dataclass(frozen=True)
class Evidence:
    chunk_id: str
    version: str
    subject_id: str
    title: str
    chapter: str
    text: str
    page: int | None = None
    end_page: int | None = None
    document_id: str = ""
    publication_revision: int = 0
    grade: str = ""
    edition: str = ""


class AgentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["course", "greeting", "clarify", "unable", "teacher"]
    can_answer_independently: bool | None = None
    suggested_action: Literal["retrieve", "general_answer", "clarify", "handoff", "greeting"] | None = None
    reason: str = Field(default="", max_length=240)
    relation: Literal["new", "follow_up", "supplement", "unknown"] = "unknown"
    general: bool = False  # 兼容已有适配器
    question_type: Literal["definition", "explanation", "formula", "calculation", "equation",
                           "proof", "translation", "grammar", "comparison", "textbook", "document",
                           "school", "incomplete", "teacher_request", "unknown"] = "unknown"
    knowledge_dependency: Literal["independent", "preferred", "required", "unknown"] = "unknown"
    subject: str | None = None
    missing_conditions: list[str] = Field(default_factory=list, max_length=10)
    standalone_question: str = Field(default="", max_length=1000)
    query: str = ""
    alternate_query: str = ""


class GeneralDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=8000)


class AnswerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1)
    # 每个关键结论对应其引用片段 ID。
    claims: dict[str, list[str]] = Field(min_length=1)


@dataclass(frozen=True)
class PublicResult:
    status: Literal["completed", "handed_off", "handoff_failed", "failed"]
    message: str
    evidence: tuple[Evidence, ...] = ()
    handoff_id: str | None = None
    answer_kind: Literal["general", "textbook", "clarify", "greeting"] | None = None
    handoff_status: str | None = None


class AgentState(TypedDict, total=False):
    context: DialogueContext
    decision: AgentDecision
    attempts: int
    evidence: tuple[Evidence, ...]
    assessed_evidence: tuple[Evidence, ...]
    verdict: str
    strategy: Literal["textbook", "general", "clarify", "handoff"]
    rewrite: str
    issues: list[str]
    draft: AnswerDraft
    general_draft: GeneralDraft
    drafts: int
    review_action: str
    verified: bool
    reason: str
    result: PublicResult
    clarification_count: int
