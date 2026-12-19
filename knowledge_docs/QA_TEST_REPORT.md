# 学生/教师双视角问答测试记录

- 执行时间：2026-12-19 18:07:50
- 目标：http://127.0.0.1:8901/api/v1
- 结果：19/25 通过

| # | 用例 | 结果 | 证据 |
|---|---|---|---|
| 1 | 服务健康检查 /health/ready | PASS | {"status":"ready"} |
| 2 | 学生登录与身份 | PASS | {'id': 'student', 'role': 'student'} |
| 3 | 三科均已启用 | PASS | [{'id': 'chemistry', 'enabled': None}, {'id': 'chinese', 'enabled': None}, {'id': 'english', 'enabled': None}, {'id': 'math', 'enabled': None}] |
| 4 | 学生越权访问管理接口被拒 | PASS | HTTP 403 {"error":{"code":"FORBIDDEN","message":"FORBIDDEN","request_id":"6c5c7961240047f382a269aeee616307","retryable":false}} |
| 5 | [math] 创建会话 | PASS | id=2c72c56fa131af42c175504ecb7c3009 revision=1 subjects=['math'] |
| 6 | [math] 首问命中知识库并生成答案 | FAIL | status=handed_off mode=openai_compatible kind=None answer= |
| 7 | [math] 答案附带知识库引用 | FAIL | citations=0 样例=[] |
| 8 | [math] 多轮追问（上下文） | FAIL | status=HTTP_409 answer= |
| 9 | [chinese] 创建会话 | PASS | id=682b599a9f0a1d78047904c38997286b revision=1 subjects=['chinese'] |
| 10 | [chinese] 首问命中知识库并生成答案 | FAIL | status=failed mode=openai_compatible kind=None answer= |
| 11 | [chinese] 答案附带知识库引用 | FAIL | citations=0 样例=[] |
| 12 | [chinese] 多轮追问（上下文） | FAIL | status=completed answer=请补充指定教材的书名、版本和页码，或贴出相关原文。 |
| 13 | [english] 创建会话 | PASS | id=a60e1958c8ceb26470ea1b34e32693a5 revision=1 subjects=['english'] |
| 14 | [english] 首问命中知识库并生成答案 | PASS | status=completed mode=openai_compatible kind=textbook answer=**结论** 现在完成时强调过去动作对现在的影响，而一般过去时仅描述过去发生的动作。  **讲解**  1. 依据与讲解  **示例或验算** - 我已经完成了作业。（现在完成时，表示已完成，对现在有影响） - 我昨天完成了作业。（一般过去时，仅描述昨天的动作） |
| 15 | [english] 答案附带知识库引用 | PASS | citations=3 样例=[{'page': None, 'text': '【知识点】现在完成时：have/has + 过去分词（规则同过去式，不规则过去分词如 go-gone, see-seen, do-done, take-taken, be-been, write-written, come-come）。两种用法：一是过去动作对现在的影响（I have lost my key. 现在还没找到）；二是动作从过去持续到现在（与 for、since 连用，动词须延续性）。时间标志：already, yet, just, ever, never, recently, so far, in the past few years, since 2020, for two years。', 'grade': '七至九年级', 'title': '初中英语·时态、语态与句法', 'chapter |
| 16 | [english] 多轮追问（上下文） | PASS | status=completed answer=**结论** 请各造一个例句并说明时态判断依据。  **讲解**  1. 依据与讲解 2. 例句1：我已经完成了作业。（现在完成时，表示已完成，对现在有影响） 3. 例句2：昨天我完成了作业。（一般过去时，仅描述昨天的动作） |
| 17 | [边界] 超纲问题的处理 | PASS | status=completed kind=clarify handoff=None answer=请补充题干和已知条件。如需按教材讲解，请附上相关原文。 |
| 18 | [学生] 主动请求教师介入 | PASS | HTTP 200 {"id":"ace16a23871e55759ae5fac3c638b04a","status":"pending"} |
| 19 | 教师登录与身份 | PASS | {'id': 'teacher', 'role': 'teacher'} |
| 20 | [教师] 待接任务列表 | PASS | HTTP 200 count=4 ids=['802820737060c4b4e2db9455deda0cf4', 'ace16a23871e55759ae5fac3c638b04a', 'cedb01ab9e64cc01d728dcf46ab9f56d', 'e220bce8aa2a3015e654689e3f894769'] |
| 21 | [教师] 查看任务详情与对话上下文 | PASS | HTTP 200 messages=7 |
| 22 | [教师] 认领任务 | PASS | HTTP 200 {"session_id":"a60e1958c8ceb26470ea1b34e32693a5","revision":1,"handoff_id":"ace16a23871e55759ae5fac3c638b04a","handoff_status":"assigned"} |
| 23 | [教师] 回复学生 | PASS | HTTP 201 {"session_id":"a60e1958c8ceb26470ea1b34e32693a5","revision":1,"handoff_id":"ace16a23871e55759ae5fac3c638b04a","handoff_status":"in_progress","message_id":"6a8cf271873ccc2c4f70e626f023ee82","role":"tea |
| 24 | [教师] 标记解决 | PASS | HTTP 200 {"session_id":"a60e1958c8ceb26470ea1b34e32693a5","revision":1,"handoff_id":"ace16a23871e55759ae5fac3c638b04a","handoff_status":"resolved"} |
| 25 | [学生] 侧可见任务最终状态 | PASS | status=resolved |
