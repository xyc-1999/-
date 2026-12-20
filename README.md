# 知问学堂 · 中小学智能问答系统

学生课后遇到难题时，往往既想知道解题思路，也想找到课本里的依据。教师接手时，则需要知道学生问过什么、卡在哪一步。**知问学堂（edu_rag）** 把 AI 答疑、教材引用和教师回复放在同一段对话里，学生可以沿着原问题继续追问。

[快速部署](docs/backend-deployment.md) · [技术架构](docs/intelligent-qa-technical-design.md) · [教材导入](docs/knowledge-base.md) · [账号管理](docs/account-management.md)

## 一次答疑如何进行

学生选择数学，提问「数学归纳法的定义是什么？」

1. 系统在可用的数学教材里查找相关片段。资料充分时，AI 核对答案和引用，学生可以查看教材来源。同一本教材的相邻页码会合并，展开可读到筛选后的[教材摘句](docs/knowledge-base.md)。
2. 如果没有找到合适片段，这类独立的概念题可以走通用知识复核。通过后，页面会标明答案类型。
3. 如果学生问的是「请解释这本教材第 32 页的例题」，系统需要对应资料。题意不清时会请学生补充，无法核实或资料冲突时可转交教师。教师领取后在原对话回复。

模型服务异常时，学生可以重试或主动转接教师。了解[提示词与人工转接边界](docs/agent-prompts.md)。

## 三个工作台

| 使用者 | 可以做什么 |
| --- | --- |
| 学生 | 按学科提问、查看历史和引用、停止或重试生成、提交反馈、请求教师答疑 |
| 教师 | 按任教学科查看待接问题、领取任务、阅读上下文、回复并标记解决 |
| 管理员 | 管理账号与学科、审核教师注册、上传和发布教材、查看服务状态与 Agent 执行记录 |

## 在本地体验

项目使用 Vue 3 和 JavaScript 构建页面，FastAPI 提供接口，LangGraph 编排答疑。MySQL 保存业务数据，Redis Streams 传递任务，Milvus 用于教材向量检索。

1. 按[部署指南](docs/backend-deployment.md)准备环境、启动服务并初始化账号。默认模拟模式可体验问答和教师接管，无需模型密钥。
2. 打开[登录页](http://127.0.0.1:5173/#/login)，按[首次登录说明](docs/account-login.md)修改初始密码。系统根据账号角色进入工作台。
3. 要使用自己的教材，先按[环境配置](docs/environment-configuration.md)启用硅基流动和 Milvus，再由管理员[预览分片并审核发布](docs/knowledge-base.md)。仅上传文件不会让它出现在回答里。

## 开发入口

| 目标 | 入口 |
| --- | --- |
| 了解需求与实现 | [产品需求](智能问答系统.md) · [技术文档](docs/intelligent-qa-technical-design.md) · [演进计划](docs/architecture-roadmap.md) |
| 修改页面 | [前端联调](prototype/web/README.md) · [页面源码](prototype/web/src/pages/) |
| 调试后端 | [依赖安装](docs/dependency-installation.md) · [接口索引](docs/backend-api-declarations.md) · [测试指南](docs/backend-development-report.md) |
| 排查回答与转接 | [Agent 执行记录](docs/agent-policy-implementation.md) · [分流案例](docs/agent-decision-upgrade.md) · [路由与防幻觉优化](docs/agent-routing-and-hallucination-optimization.md) |
