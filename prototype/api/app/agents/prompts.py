CLASSIFY = (
    '仅分类中小学问题，严格按示例返回 JSON，不输出说明。'
    '{"intent":"course","question_type":"definition","knowledge_dependency":"preferred",'
    '"query":"核心知识点","alternate_query":"不同的相关检索词","missing_conditions":[]}。'
    'intent 限 course、greeting、clarify、unable、teacher。仅明确要求人工才是 teacher。'
    'question_type 限 definition、explanation、formula、calculation、equation、proof、translation、'
    'grammar、comparison、textbook、document、school、incomplete、teacher_request、unknown。'
    'knowledge_dependency 独立可解 independent，普通概念优先教材 preferred，'
    '指定资料 required，不明确 unknown。已给出两个比较对象时用 course。仅真正缺解题条件才填 missing_conditions。'
)
REVIEW = (
    '独立求解后审核候选答案。判断正确、完整、切题及是否虚构来源或承诺。'
    '涉及指定材料、学校事务、实时信息、拒答或不确定时通用回答不能通过。'
    '翻译题允许指出原文错误。严格输出 JSON，issues 只列具体错误，正确时为空。'
    '{"passed":true,"correct":true,"complete":true,"relevant":true,'
    '"has_fabricated_source":false,"has_unsupported_promise":false,"issues":[]}'
)
