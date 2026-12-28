# Atoms 工作台运行手册

[架构设计](README.md) · [线上试用](https://atoms-demo-rho.vercel.app)

## 运行方式

| 入口 | 状态与文件 | 执行方式 |
|---|---|---|
| 本机工作台 | 本地 SQLite 和 backend/.atoms | FastAPI 内的单写入队列，默认只监听本机 |
| 公网工作台 | Neon PostgreSQL 与 Vercel 私有 Blob | Vercel 上的 FastAPI 入库并发出队列通知。本机 Worker 通过 HTTPS 主动领取任务 |
| 导出工程 | 完整源码、项目规则、前端锁文件、Python 服务、SQL 迁移 | 独立运行，使用工程自己的 SQLite 文件 |

本机和公网项目相互隔离。会话用 HttpOnly Cookie 识别，清除 Cookie 后原匿名项目无法从其他浏览器找回。请及时导出代码。公网不保存本机模型凭据，不开放本机入站端口。模型、沙箱构建与 QA 需要 Worker 在线。查看已交付的版本、读写正式记录和导出不需要 Worker。

## 本机启动

使用 Windows PowerShell、Git、Node.js 22.12 或更新版本、uv、Python 3.12 和 Edge。首次启动在仓库根目录执行以下命令。脚本会按锁文件安装依赖、执行本地迁移并启动两个本机服务。

```powershell
.\ops\start.ps1 -Install -Local
```

打开 [本机工作台](http://127.0.0.1:5173/)。内置的 Still 计时器可验证真实构建、浏览器交互、Git 封存和下载，不请求模型。后续启动不需要重复安装。

```powershell
.\ops\start.ps1 -Local
.\ops\stop.ps1 -Local
```

按 backend/.env.example 配置 backend/.env。模型须支持 Responses API 及结构化输出。OPENAI_API_BASE 指向实际服务，OPENAI_API_KEY、OPENAI_MODEL、ROUTER_MODEL 只在本机配置。可设置 BROWSER_CHANNEL 选择浏览器。若使用本地 SQLite，DATABASE_URL 留空。

## 云服务和 Worker

1. 用 ops/node_modules/.bin/vercel.cmd 登录并在仓库根目录 link 到目标项目。执行 vercel env pull .env.local 拉取开发 OIDC，保留 .vercel/project.json。也可使用服务端 VERCEL_TOKEN、VERCEL_PROJECT_ID 和 VERCEL_TEAM_ID。命令行登录过期时需要重新授权。
2. 在生产环境添加加密的 DATABASE_URL，使用 Neon 的池化 PostgreSQL 连接，要求 TLS。为该项目连接私有 Blob 存储。配置仅本机和生产环境持有的独立随机 WORKER_SECRET。该凭据只用于 Worker RPC，切勿加入前端或源码。
3. 使用 `ops/deploy.ps1` 发布控制面。脚本从 Git 跟踪的路径中选取前端、API 和迁移文件，在独立目录中构建。本地数据、模型配置、测试日志和 Git 身份不参与上传。部署使用 Vercel CLI，未安装 GitHub 集成。
4. 在本机 backend/.env 将 WORKER_URL 设为可信的 HTTPS 正式域名。不要把 Worker 指向其他人控制的站点。首次发布或增加迁移时，在 backend 目录执行 `.\.venv\Scripts\python.exe -m app.worker --init`。该操作通过受保护的服务端接口执行 Alembic 迁移。
5. 在仓库根目录启动 Worker。关掉浏览器后进程仍可处理任务。计算机休眠、断网或重启后，请恢复模型服务和 Worker。脚本没有注册系统自启动。

```powershell
.\ops\start.ps1 -CloudWorker
.\ops\stop.ps1 -CloudWorker
```

可同时传入 -Local 和 -CloudWorker。进程号与日志只保存在 backend/.atoms。数据库是任务状态的唯一依据。队列仅携带唤醒信号，默认每 10 秒查询一次，空闲时每 20 分钟补查一次。重启 Worker 将立即补查。已领取任务的租约为 480 秒，每次进度更新时续约。失去租约的结果不能发布。生产默认限制每个会话每小时 12 次、全站滚动 24 小时 20 次，涵盖规划和示例。这是滥用保护阈值，实际可运行次数仍受服务商限额约束。

## 交付链路

- 请求编号用于去重，Run 记录当前 Ticket、用户输入、基线和运行结果。已有任务时可显式排队或修订当前目标。修订会作废旧执行并关联原 Ticket。取消在下一次工作检查时生效，已经发出的模型请求可能持续到返回或超时。
- Router 只做意图分类。Leader 规划功能和验收标准。ER 与 QA 分别读取代码和测试契约，QA 独立设计场景后结合实现补测。故障路径先对稳定版副本执行复现。
- ER 执行受约束的源码、样式和模型更新。编译或类型检查失败时在同一派工内最多自修两次。正式验收冻结用例，QA 失败另有两次返修机会。完全相同的失败结果触发提前停止。环境重试单独处理。
- 构建和正式 QA 分别在独立 Linux 沙箱执行。安装固定锁文件后关闭外网。Playwright 使用和工作台相同的隔离 iframe 权限，执行点击、输入、刷新、文字、颜色和水平溢出检查。每个场景都使用独立的临时数据。测试不读取正式记录。
- 草稿只使用临时数据。发布前核对租约、项目基线、冻结用例和源码清单摘要。Git Bundle、源码 ZIP 和预览归入版本。AGENTS.md 随 Git 提交，待生效编辑仅在提交过程中传递。恢复新增版本，保留业务记录，阻止不兼容的数据结构切换。
- 点选通过编译期 TypeScript AST 记录 JSX 行列。颜色工具产生限定范围的源码修改，QA 在两个视口检查计算后的颜色。更复杂的自然语言修改走完整开发流程。

## 当前支持的工程范围

支持多文件 React、TypeScript、CSS，按业务生成数据字段和交互。工作台内的 Python 接口使用 Neon 或本地 SQLite 保存单个记录集合，最多 500 条，采用乐观并发控制。导出项目自带 Python 标准库服务，默认只绑定本机 8080 端口，运行方式见包内 README。业务数据和密钥不随源码导出。

测试版使用固定的受信任服务模板和锁定依赖，模型可修改应用组件、样式与数据模型。没有向访客开放任意命令、自由安装第三方包、生成任意服务端脚本、真实支付或多用户登录。涉及复杂关联表、外部服务和精确像素级视觉评估的结果需独立验证。编辑器按需加载，首次打开代码视图会下载 Monaco。

## 验证

```powershell
Set-Location backend
uv run --frozen pytest -q
uv run --frozen ruff check app tests migrations
uv run --frozen alembic check
Set-Location ..\frontend
npm.cmd run lint
npm.cmd run build
npm.cmd run test:e2e
```

浏览器测试要求本机工作台运行。使用 TEST_URL 指定线上地址。设置 ATOMS_TEST_STYLE=1 可启用真实云端颜色修改和恢复测试。生成式样例测试只读取独立测试会话，分别使用 ATOMS_SMOKE_PROJECT / ATOMS_SMOKE_SESSION 和 ATOMS_QUOTE_PROJECT / ATOMS_QUOTE_SESSION，未提供时跳过。禁止在日志中输出会话值。

测试覆盖首次通过、自检失败、自检修复、两轮 QA 返修、无进展停止、过期租约、重复认领、会话隔离、事件续读、版本恢复与业务数据冲突。摄影报价器示例验证普通和会员计价、加急与重置。清单示例分别在添加、修改和删除后重新打开页面核验数据。
