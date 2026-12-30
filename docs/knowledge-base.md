# 教材知识库使用说明

使用管理员账号登录，打开管理工作台的「教材知识库」。选择学科，输入书名、年级、教材版本，上传有权使用的文件。支持 UTF-8 TXT、Markdown 和带文字层的 PDF，单文件上限 20 MB。PDF 用本地 MinerU 解析。正文分片和检索词会提交给硅基流动嵌入接口，问答时会向模型发送相关片段。

等状态变为「待审核」，点「预览」，对照原书核对章节、页码、公式和跨页例题。确认后点「审核发布」。学生选择同一学科即可提问。未发布的教材不会被引用。可独立求解的问题允许通用复核，指定资料缺失时先追问，达到上限仍缺资料再转教师。检索异常处理见[提示词说明](agent-prompts.md)。已发送的历史引用保留当时的来源快照。

## 学生和教师如何核对教材

[来源组件](../prototype/web/src/components/CitationList.vue)按教材标识和显示名称分组，在同一章节内合并相邻或重叠的页码。章节与书名相同时只显示一次。例如，第 1 页、第 2 页和第 1 至 2 页三条引用合并为“这段回答参考了《数学归纳法》（高二，北师大版本）的第 1 至 2 页。”

展开“查看教材摘句”可读到每本教材最多四条去重后的句子。页面清理常见排版标签，按标点和长度筛选，跳过疑似公式、残缺标签等内容。没有合适的句子时，页面提示对照教材查看。该筛选只作用于页面展示，不改动原始分片、向量索引或历史快照，无需重新导入。核对公式和表格时请以原书为准。

「上传新版」会创建独立任务。新版审核前原版本仍然有效，发布时在 MySQL 切换指针。下架后停止检索，预览曾发布的版本可恢复。完全相同的文件在同一学科、年级、版次和索引下已入队或可用时会被拒绝。管理页保留失败任务及下架记录，联测样章不作为正式教材使用。

## 本地启动

先按[部署与配置指南](deployment-and-config.md)启动 Milvus 和应用服务。

启用真实教材检索时设置 MODEL_PROVIDER=openai_compatible、RETRIEVAL_PROVIDER=milvus、EMBEDDING_PROVIDER=openai_compatible。使用 .env 的硅基流动配置。Milvus 地址在容器内由 Compose 覆盖。首次启动 KB Worker 创建数据库和集合。集合描述保存构建配置哈希，切换嵌入模型、维度或分片规则时需要新集合，重新入库和审核。当前尚无跨集合自动迁移工具。

## 接口与存储

所有路径相对 /api/v1/admin/knowledge，管理员身份，写请求携带 X-CSRF-Token。

- POST /documents 使用 multipart/form-data，字段为 file、subject_id、title、grade、edition。可选 document_id 表示上传新版。返回 202，job_id 同时是不可变版本标识。
- GET /documents?offset=0 每批 30 条。GET /jobs/{id}?offset=0 每批 10 个分片。
- POST /documents/{id}/publish 和 /unpublish 传入查询参数 job_id。POST /documents/{id}/rollback 还需当前 revision。

MySQL 保存原文件、任务、分片及版本发布记录。Redis stream:kb 仅携带任务 ID 和代次。Worker 对解析结果计算稳定片段 ID，批量生成向量，强一致读回核对，再进入待审核。检索按已发布版本、学科和嵌入空间过滤，回查正文哈希。回答提交前再次检查发布代次与学科。当前不缓存答案。

## 验证记录

本机用自建样章验证了 PDF 跨页解析、Markdown 公式、TXT 页面上传、真实向量检索、发布前后问答、下架、空文件更新失败与恢复旧版本。MySQL 驱动直接写二进制失败，改为 UNHEX 写入并校验原文件哈希。PDF 文本层对象用 closing 显式释放。Milvus 自定义主键返回 chunk_id，按该字段回查。

在隔离的空测试库执行 prototype/api/tests/smoke_knowledge.py 会调用真实模型、创建样章和教师任务，并在测试结束后下架发布的样章。原型演示的固定问答测试依赖 mock 数据。正式教材的复杂公式和排版质量仍须人工核对。


## 教材更新后的检索验证

MinerU 解析后清理表格标签、保留行和上下标，按定义、定理、学习任务等边界分片。旧版不自动重算。需要应用新版清洗时上传新版本，预览并审核公式和页码后再发布。两轮检索最多保留五条去重结果。管理员可在管理工作台的 Agent 执行记录检查 retrieve 和 assess_evidence，详见[运行记录与排查说明](agent-routing-and-troubleshooting.md#2-管理端执行记录与故障排查)。
