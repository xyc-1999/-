# 知问学堂本地部署

以下命令在 Windows PowerShell 的项目根目录执行。准备 Conda、Node.js 和安装了 Docker Engine、Compose 的 WSL Ubuntu-24.04。账号初始化脚本直接调用这个发行版。环境要求见[依赖说明](dependency-installation.md)。

## 1. 首次配置

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
conda env create -f environment.yml
conda activate edu_rag
```

已有环境时跳过创建。编辑本地 `.env`，分别填写 `MYSQL_PASSWORD`、`MYSQL_ROOT_PASSWORD`、`REDIS_PASSWORD`，并为 `SESSION_SECRET_KEY` 设置独立随机值。已有数据卷需要使用建库时的密码。默认使用模拟问答，接入真实教材前请按[配置说明](environment-configuration.md)切换模式。

## 2. 启动服务

```powershell
wsl -d Ubuntu-24.04 -u root -- service docker start
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml up -d
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml ps
```

等待 Milvus 就绪。它提供根项目需要的外部网络 `milvus`。即使问答使用模拟检索，完整部署中的 `kb-worker` 启动时也会连接 Milvus。

> **Windows WSL2 防休眠提示**：若没有前台 WSL 会话，WSL2 在闲置十几秒后可能自动挂起并停止 Docker，导致前端代理 `127.0.0.1:8901` 报 `ECONNREFUSED` / `500`。测试期间建议另开一个 PowerShell 窗口运行 `wsl -d Ubuntu-24.04 -u root -- sleep infinity` 保持 WSL2 在线，测试结束后关闭即可。

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose build api
wsl -d Ubuntu-24.04 -u root -- docker compose up -d --no-build
wsl -d Ubuntu-24.04 -u root -- docker compose ps
Invoke-RestMethod http://127.0.0.1:8901/api/v1/health/ready
```

API、worker、kb-worker、dispatcher 和 reconciler 共用一个镜像。首次启动会建表，真实检索还需等待教材进程初始化集合。就绪接口检查 MySQL、Redis 和启用的 Milvus 索引。返回 `ready` 后仍需实际提问验证模型。

## 3. 初始化账号并打开页面

首次部署在项目根目录运行 `python prototype/api/bootstrap_accounts.py`。按[账号说明](account-login.md)获取预置账号的初始密码。日常启动跳过该步骤。

```powershell
Set-Location prototype/web
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开[登录页](http://127.0.0.1:5173/#/login)。依赖已安装且锁文件未变时可跳过安装。按[前端指南](../prototype/web/README.md)验证师生答疑。

更新[系统提示词](agent-prompts.md)或调整分流后，需要重建后端镜像并更新 worker。管理端统计接口由 api 提供，超时处理由 reconciler 负责。

## 4. 日常维护

在项目根目录执行。修改 Python 代码后重新构建镜像，修改环境变量后重新执行上面的应用启动命令。查看服务状态与日志可用以下命令。

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose ps
wsl -d Ubuntu-24.04 -u root -- docker compose logs --tail=50 api worker kb-worker dispatcher reconciler
```

前端按 Ctrl+C 停止。依次停止应用和 Milvus，保留数据卷。

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose stop
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml stop
```
