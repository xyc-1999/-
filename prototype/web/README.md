# 知问学堂前端

[部署指南](../../docs/backend-deployment.md)包含后端、账号初始化和页面启动步骤。前端使用 Vue 3、JavaScript、Pinia、Element Plus 与 Vite。

## 页面与联调

[路由](src/router/index.js)使用哈希地址。未登录时访问 [#/login](http://127.0.0.1:5173/#/login)，可登录或进入注册流程。首次改密后重新登录。联调时用不同浏览器配置文件分别登录，避免共享会话。

1. 学生在[对话页](src/pages/StudentChat.vue)选择学科并提问。检查答案类型和历史，教材答案应能查看引用。发送后检查等待提示，正文出现后提示应消失。展开教材摘句，检查同章重叠页码是否合并，缺少可读摘句时应提示对照教材。
2. 学生主动请求转教师。用任教该学科的账号进入[教师工作台](src/pages/TeacherDesk.vue)，领取问题、回复并标记解决，核对学生原会话里的消息。
3. 管理员在[管理工作台](src/pages/AdminConsole.vue)核对学科、用户、教材和 Agent 记录。真实检索配置见[环境说明](../../docs/environment-configuration.md)。

任务失败后可从历史消息重试，或使用页面的转接教师入口。管理员可展开全部生成任务的转接和失败原因，见[统计口径](../../docs/agent-policy-implementation.md)。

## 开发检查

在 `prototype/web` 中运行 `npm.cmd ci` 安装依赖，`npm.cmd test` 执行[工作流测试](tests/workflow.test.js)和[失败重试测试](tests/agent.test.js)，`npm.cmd run build` 构建到 `dist/`。开发服务器使用 [Vite 代理](vite.config.js)，部署静态文件时需另行把 `/api` 转发给后端。

[请求客户端](src/api/client.js)负责调用接口。[事件订阅](src/composables/useEvents.js)接收 SSE，[会话逻辑](src/composables/useChat.js)负责更新消息与补取历史。

完整工作流测试依赖模拟教材环境及 QA_PASSWORD_STUDENT2、QA_PASSWORD_TEACHER、QA_PASSWORD_ADMIN 三个本地测试变量。只验证服务失败后的页面行为时，在开发服务器运行期间执行 node --test tests/agent.test.js，测试使用固定接口响应。
