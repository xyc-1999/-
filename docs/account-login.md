# 知问学堂账号登录

访问 http://127.0.0.1:5173/#/login 。学生账号为 student 和 student2，教师为 teacher 和 teacher2，管理员为 admin。Windows 初始密码表保存在当前用户目录的 .edu_rag/initial-accounts.json，每个账号有独立密码。首次登录输入初始密码，设置至少 10 个字符的新密码，重新登录。所有账号改密后可删除初始表。该文件不记录后续密码。

原 users.id、师生关系和历史记录保持不变。新增 username、password_hash、status、must_change_password、last_login_at、created_at、updated_at。MySQL 使用 Argon2id 哈希，account_sessions 仅存会话令牌摘要、用户 ID、CSRF 和过期时间。旧 identities 表保留，不授权。账号状态 disabled 时拒绝访问。Redis 对每个账号的失败登录实施五分钟八次限制。

POST /api/v1/auth/sign-in 接受 username、password。GET /api/v1/me 返回身份及 csrf_token。改密及退出需要 X-CSRF-Token。POST /api/v1/auth/change-password 接受 current_password、new_password，成功后注销所有会话。POST /api/v1/auth/sign-out 注销当前会话。业务接口按数据库角色、资源所有权和教师学科校验。

Windows 新部署先启动 MySQL 和 Redis，并按项目文档构建后端镜像。在项目根目录使用 edu_rag 环境运行 python prototype/api/bootstrap_accounts.py，只初始化空密码的预置账号。日常启动无需再运行。临时初始密码文件仅供本机管理员分发。若其他安装已生成过同名文件，请先单独保管该文件，避免跨安装复用。

已用独立测试账号验证三种角色首次改密、重新登录、刷新、访问权限和退出。旧联调脚本改用 QA_PASSWORD_STUDENT、QA_PASSWORD_STUDENT2、QA_PASSWORD_TEACHER、QA_PASSWORD_TEACHER2、QA_PASSWORD_ADMIN 等环境变量，使用完成首次改密的对应测试账号。
