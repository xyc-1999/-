"""每个 Worker 任务创建一个模型实例，共享有限重试预算。"""
import asyncio
from time import monotonic

from ..agents.tools import InvalidProviderResponse, ProviderTimeout, ProviderUnavailable, RateLimited


class RequestFailure(ProviderUnavailable):
    def __init__(self, code, transient):
        self.code = code
        self.transient = transient


class RetryBudget:
    def __init__(self, env):
        self.left = max(0, min(2, int(env.get("MODEL_MAX_RETRIES", 2))))
        self.base = max(0, float(env.get("MODEL_RETRY_BASE_SECONDS", 1)))
        self.trace = None
        self.deadline = float("inf")
        self.last_usage = None

    async def call(self, name, request):
        invalid = False
        while True:
            start = monotonic()
            self.last_usage = None
            try:
                value = await request()
            except ProviderUnavailable as error:
                retry = isinstance(error, (RateLimited, ProviderTimeout)) or getattr(error, "transient", False)
                if isinstance(error, InvalidProviderResponse):
                    retry = not invalid
                    invalid = True
                delay = self.base * (2 if self.left == 1 else 1)
                retry = retry and self.left > 0 and asyncio.get_running_loop().time()+delay < self.deadline
                if self.trace:
                    self.trace.add(name, start, "retry" if retry else "failed",
                                   getattr(error, "code", type(error).__name__),
                                   **(self.last_usage or {}))
                if not retry:
                    raise
                self.left -= 1
                await asyncio.sleep(delay)
            else:
                if self.trace:
                    self.trace.add(name, start, "ok", **(self.last_usage or {}))
                return value
