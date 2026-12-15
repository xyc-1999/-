# edu_rag

> 首次启动：复制 .env.example 为 .env，分别设置 MYSQL_PASSWORD、MYSQL_ROOT_PASSWORD、REDIS_PASSWORD 和 SESSION_SECRET_KEY。使用真实模型时填写 SILICONFLOW_API_KEY。请勿提交 .env 或账号导出文件。

[首次登录、账号和密码说明](docs/account-login.md)


中小学课程智能问答系统，新项目开发目录：`D:\PythonProject\edu_rag`。

## 开发依据

- [产品需求文档](智能问答系统.md)
- [技术设计 v0.4](docs/intelligent-qa-technical-design.md)，含系统、Agent、队列和 Milvus 配图
- [Python 依赖与安装说明](docs/dependency-installation.md)
- [环境变量与硅基流动接入](docs/environment-configuration.md)

前端采用 Vue 3 + JavaScript；后端为 FastAPI + LangGraph；业务数据库使用 MySQL，任务队列使用 Redis Streams。模型支持 mock 和硅基流动 openai_compatible 两种模式。已接入 MinerU 与 Milvus。见[教材导入和审核步骤](docs/knowledge-base.md)。优先使用教材。依据不足时，可独立求解的学科题进入通用复核。指定资料缺失、来源冲突或复核最终失败时转教师。

[Agent 五阶段改动、运行配置与验收记录](docs/agent-policy-implementation.md)

## Python 环境（本地开发，使用已有容器时可跳过）

已创建的 Conda 环境名为 `edu_rag`，解释器是 `D:\conda\envs\edu_rag\python.exe`，Python 3.12。PyCharm 中选择此解释器。

```powershell
cd D:\PythonProject\edu_rag
conda activate edu_rag
python -m pip install -r requirements.txt
python -m pip check
```

其他机器首次建立环境时，在本项目根目录执行 `conda env create -f environment.yml`，Conda 会读取同一份 Python 依赖清单。

## 本机后端

按[后端部署步骤](docs/backend-deployment.md)启动 Docker Compose。Windows 访问端口为 8901，五个后端进程共用一个镜像，业务数据写入 MySQL，任务通过 Redis 派送。本机已启用真实模型和向量检索。

[部署、身份与复测说明](docs/backend-deployment.md) · [本机接口文档](http://127.0.0.1:8901/docs)

[后端开发与测试记录](docs/backend-development-report.md)

## 打开问答页面

先按上面的部署说明启动后端，确认[就绪检查](http://127.0.0.1:8901/api/v1/health/ready)返回 `ready`。前端在 Windows PowerShell 中单独启动。

```powershell
Set-Location D:\PythonProject\edu_rag\prototype\web
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

首次安装或锁文件变化时执行 `npm.cmd ci`。打开[知问学堂](http://127.0.0.1:5173/)后，首次访问默认使用演示学生身份。右上角可切换教师或管理员。要同时观察学生提问和教师回复，请用两个独立的浏览器配置文件，避免共享登录 Cookie。

[前端启动、角色联调与验收范围](prototype/web/README.md) · [安装依赖](docs/dependency-installation.md) · [API 声明阶段记录](docs/backend-api-declarations.md)

[用户注册、教师审核与批量导入](docs/account-management.md)

[第二阶段 Agent 分流、改动清单与验证记录](docs/agent-decision-upgrade.md)
