"""Agent 的教材检索和教师转接工具。"""
from typing import Protocol

from ..providers.retrieval import RetrievalProvider
from .verifier import VerificationResult
from .state import AgentDecision, AnswerDraft, DialogueContext, Evidence, GeneralDraft, PublicResult


class ProviderUnavailable(Exception):
    pass


class ProviderTimeout(ProviderUnavailable):
    pass


class RateLimited(ProviderUnavailable):
    pass


class InvalidProviderResponse(ProviderUnavailable):
    pass


class ModelProvider(Protocol):
    async def understand(self, context: DialogueContext) -> AgentDecision: ...
    async def draft(self, context: DialogueContext, evidence: tuple[Evidence, ...], previous: str = "") -> AnswerDraft: ...
    async def verify(self, draft: AnswerDraft, evidence: tuple[Evidence, ...], *, context: DialogueContext) -> bool | VerificationResult: ...
    async def draft_general(self, context: DialogueContext, previous: str) -> GeneralDraft: ...
    async def verify_general(self, context: DialogueContext, draft: GeneralDraft) -> bool | VerificationResult: ...
    async def cancel(self, generation_id: str) -> None: ...


class DomainActions(Protocol):
    # 返回前须提交事务；校验 token、revision、权限、资料发布版本和取消状态。
    async def publish(self, context: DialogueContext, result: PublicResult, clarification_count: int) -> None: ...

    # 同一事务内创建或复用教师任务；传入检索次数和有效资料，不传草稿。
    async def create_teacher_handoff(self, context: DialogueContext, reason: str,
                                     attempts: int, evidence: tuple[Evidence, ...]) -> tuple[str, str]: ...

async def search_course_knowledge(
    retrieval: RetrievalProvider, query: str, scope: tuple[str, ...],
) -> tuple[Evidence, ...]:
    rows = await retrieval.search(query, scope)
    return tuple(
        evidence for evidence in rows
        if evidence.subject_id in scope
        and all((evidence.version, evidence.chapter, evidence.title,
                 evidence.chunk_id, evidence.text.strip()))
    )


async def create_teacher_handoff(
    actions: DomainActions, context: DialogueContext, reason: str,
    attempts: int, evidence: tuple[Evidence, ...],
) -> tuple[str, str]:
    return await actions.create_teacher_handoff(context, reason, attempts, evidence)
