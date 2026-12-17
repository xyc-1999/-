"""仅为可明确识别的课堂问题提供候选，发布仍由复核节点决定。"""
import re
from fractions import Fraction

from .policy import linear_equation, MATERIAL, PRIVATE
from .state import AgentDecision


def local_candidate(question):
    eq = linear_equation(question)
    if eq:
        match = re.fullmatch(r"([+-]?\d{1,8})([a-z])([+-]\d{1,8})?=([+-]?\d{1,8})", eq)
        if match and int(match[1]):
            a, x, b, c = int(match[1]), match[2], int(match[3] or 0), int(match[4])
            value = Fraction(c-b, a)
            return (f"**结论** {x} = {value}\n\n**讲解** 两边减去常数项（{b}），得到 {a}{x} = {c-b}，再同时除以 {a}。"
                    f"\n\n**验算** {a} × ({value}) + ({b}) = {c}。")
    q = question.strip().rstrip("？?。")
    if re.fullmatch(r"(?:怎样|如何|怎么)区分比喻和拟人", q):
        return "**结论** 比喻用相似的事物作比较，拟人让事物具有人的行为或情感。\n\n**示例** “月亮像小船”是比喻。“月亮对我微笑”是拟人。"
    if q == "一般过去时怎么用":
        return "**结论** 描述过去发生的动作或状态。\n\n**示例** I walked home yesterday.（昨天我走路回家。）这里 walk 用过去式 walked。"
    if re.fullmatch(r"配平(?:化学方程式)?[：:]?Fe\+O[2₂](?:→|->|=)Fe[3₃]O[4₄]", re.sub(r"\s+", "", q)):
        return "**结论** 3Fe + 2O₂ → Fe₃O₄\n\n**验算** 两侧各有 3 个铁原子和 4 个氧原子。"
    return None


def classify_known(ctx):
    q = ctx.question.strip().rstrip("？?。")
    if ctx.clarification_count or MATERIAL.search(q) or PRIVATE.search(q):
        return None
    if re.fullmatch(r"(?:计算|请计算)?\s*\d{1,8}\s*[-+×÷*/]\s*\d{1,8}", q):
        return AgentDecision(intent="course", relation="new", question_type="calculation",
                             knowledge_dependency="independent", query=q)
    if q in ("请配平化学方程式", "配平化学方程式", "请翻译", "请改错", "请赏析"):
        kind = {"请翻译": "translation", "请改错": "grammar"}.get(q, "incomplete")
        return AgentDecision(intent="clarify", question_type=kind)
    return None
