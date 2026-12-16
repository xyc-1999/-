"""手动运行。只向硅基流动发送固定样例，使用内存记录发布与转接。"""
import asyncio
import sys
from pathlib import Path
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'prototype/api'))
from app.agents.graph import CourseAgent
from app.agents.state import DialogueContext
from app.providers.retrieval import MockRetrieval, SAMPLE, QUESTION


from app.providers.llm_model import SiliconFlowModel


class Recorder:
    def __init__(self):
        self.events = []

    async def publish(self, ctx, result, count):
        self.events.append('published')

    async def create_teacher_handoff(self, ctx, reason, attempts, evidence):
        self.events.append((reason, attempts))
        return 'test-only', 'pending'


async def run(retrieval=None, reason='no_matching_knowledge'):
    env = dotenv_values(root / '.env')
    cases = [
        (QUESTION, "textbook"),
        ("i am teacher怎么翻译", "general"),
        ("老师，什么是导数？", "general"),
        ("请根据课本第32页讲解例题", "clarify"),
        ("帮我转接数学老师", "handed_off"),
        ("怎样区分比喻和拟人？", "general"),
    ]
    errors = []
    for i, (q, expected) in enumerate(cases):
        recorder = Recorder()
        agent = CourseAgent(SiliconFlowModel(env), retrieval or MockRetrieval(), recorder)
        ctx = DialogueContext('probe', 1, str(i), q, ('math','english'),
                              asyncio.get_running_loop().time()+75, 'local')
        result = await agent.run(ctx)
        actual = result.answer_kind or result.status
        print("case", i, expected, actual, flush=True)
        if actual != expected or (i == 0 and result.evidence != (SAMPLE,)) or (
            i == 1 and not any(word in result.message for word in ("老师","教师"))
        ):
            errors.append(i)
    assert not errors, errors


if __name__ == '__main__':
    asyncio.run(run())
