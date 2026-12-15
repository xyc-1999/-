"""手动运行。只向硅基流动发送固定样例，使用内存记录发布与转接。"""
import asyncio
import json
import sys
from pathlib import Path
from dotenv import dotenv_values
import httpx

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'prototype/api'))
from app.agents.graph import CourseAgent
from app.agents.state import DialogueContext, AgentDecision, AnswerDraft
from app.providers.retrieval import MockRetrieval, SAMPLE, QUESTION


class LiveProbe:
    def __init__(self, client):
        self.client = client

    async def ask(self, prompt):
        r = await self.client.post("chat/completions", json={
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0, "max_tokens": 400,
        })
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"]["content"])

    async def understand(self, context):
        result = await self.ask('将下面问题分类，仅输出 JSON。intent 只能是 course（课程问题）或 greeting（纯问候）。问题：' + context.question)
        return AgentDecision(intent=result["intent"], query=context.question)

    async def draft(self, context, evidence):
        result = await self.ask('根据资料回答问题，仅输出 JSON，answer 字段是答案字符串，source 字段是资料编号。问题：'
                                + context.question + ' 资料编号：' + evidence[0].chunk_id + ' 资料：' + evidence[0].text)
        return AnswerDraft(text=result['answer'], claims={result['answer']: [result['source']]})

    async def verify(self, draft, evidence):
        result = await self.ask('判断资料是否完全支持答案。输出 JSON，supported 是布尔值。资料：'
                                + evidence[0].text + ' 答案：' + draft.text)
        return result['supported'] is True

    async def cancel(self, generation_id):
        pass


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
    key = env.get('SILICONFLOW_API_KEY') or env['MODEL_API_KEY']
    async with httpx.AsyncClient(base_url='https://api.siliconflow.cn/v1/',
                                 headers={'Authorization': 'Bearer ' + key}, timeout=30) as client:
        recorder = Recorder()
        agent = CourseAgent(LiveProbe(client), retrieval or MockRetrieval(), recorder)
        for i, q in enumerate([QUESTION, '如何求三角形面积']):
            ctx = DialogueContext('probe', 1, str(i), q, ('math',),
                                  asyncio.get_running_loop().time() + 75, 'local')
            result = await agent.run(ctx)
            print('case', i, result.status, recorder.events, flush=True)
            if i == 0:
                assert result.evidence == (SAMPLE,) and '判别式' in result.message
            else:
                assert result.status == 'handed_off' and not result.evidence
        assert recorder.events == ['published', (reason, 2)]


if __name__ == '__main__':
    asyncio.run(run())
