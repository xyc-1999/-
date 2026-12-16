# 后端测试与故障定位

## 本地单元测试

在项目根目录激活[开发环境](dependency-installation.md)，进入 API 目录执行测试。

```powershell
conda activate edu_rag
Push-Location prototype/api
python -m unittest discover -s tests -v
Pop-Location
```

[测试目录](../prototype/api/tests/)中的 `test_*.py` 覆盖 Agent 路由、通用解答、策略和教材处理。单元测试不代表线上模型可用。

## 服务联调

按[部署指南](backend-deployment.md)启动服务。使用隔离的测试库和测试账号运行 `smoke_*.py`，先阅读各脚本要求。注册和教材测试会写入数据，真实模型测试会调用外部服务。

| 场景 | 对照脚本 | 检查重点 |
| --- | --- | --- |
| 会话与教师答疑 | [smoke_backend.py](../prototype/api/tests/smoke_backend.py) | 生成状态、消息和教师回复 |
| 账号注册 | [smoke_registration.py](../prototype/api/tests/smoke_registration.py) | 邀请码、教师审核和用户管理 |
| 模型调用 | [smoke_siliconflow.py](../prototype/api/tests/smoke_siliconflow.py) | 真实模型、模拟检索、内存转接，覆盖六个固定样例 |
| 教材导入 | [smoke_knowledge.py](../prototype/api/tests/smoke_knowledge.py) | 发布前后检索、下架和恢复 |

若页面提示答题服务暂时不可用，先在管理端查看该任务最后执行的节点，再检查对应进程日志。分类失败时可能还没有检索教材，检索成功时也可能在复核阶段失败。详见[节点排查指南](agent-policy-implementation.md)。
