# Atoms Demo 运行与验收手册

[工作台](https://atoms-demo-rho.vercel.app) · [v2.0 设计基线](architecture/v2.md)

工作台通过匿名会话区分项目。浏览器清除 Cookie 后不能再用原会话访问项目。建议测试使用合成数据。导出的工程包含源码、规则及迁移，不包含业务记录、模型密钥、数据库密码或工作台会话。

## 体验码

本机在 `backend/.env` 设置 `DEMO_ACCESS_KEY`，重启后端生效。Vercel 在对应环境的服务端配置同名变量并重新部署。请使用独立随机码（可用 `python -c "import secrets; print(secrets.token_urlsafe(24))"` 生成）。切勿复用模型密钥、Worker 密钥，或放进前端构建变量。未配置时任务接口返回 503。

打开工作台无需体验码。右上角显示当前体验码与状态，点击可修改。缺码或无效时，运行任务会提示输入，通过 `POST /api/session` 验证后继续。体验码保存在当前浏览器的 localStorage，重新打开时自动验证。共享设备使用完毕后请清除站点数据。创建项目、运行示例、追加操作、恢复、重试与继续执行的请求都需携带 `Authorization: Bearer <体验码>`。缺少或无效时返回 401。浏览、预览和停止任务沿用访客会话。固定码可以转发，换码后旧码无法再提交任务，已入队任务继续执行。

## 一次完整试用

1. 打开首页，描述你的应用。例如「做一个中文个人阅读清单，支持添加图书、切换已读、删除和刷新后保留进度」。工作台会规划、编写和验收。若要复现下面的商品订单验收，也可描述商品、库存、管理员和买家的需求，或直接点击「运行商品订单示例」验证不依赖模型的执行路径。
2. 首次生成时可以在右侧查看代码草稿。构建通过后显示可运行的候选，正式版通过 QA 后才会标为已验收。以下步骤以订单项目为例。在 V1 注册。首个账号成为管理员。在商品与库存中录入价格 39.95 元和库存 12，退出后注册买家。
3. 选择两件商品并提交，预期金额 79.90 元，库存 10。取消后库存应恢复为 12，销售额应扣除该订单。重新登录管理员可复核订单状态。
4. 使用「点选修改」选中登录标题，设置文字颜色并发送。保留正式预览直到 V2 通过。恢复 V1 时平台创建 V3，恢复后的代码继续访问当前业务数据。
5. 通过「代码」查阅源文件和版本差异，通过「验收」查看提交、耗时、派工与失败证据。下载源码后按包内 README 使用独立数据库启动。

## 本机

本机工作台使用 Windows Python 3.12、uv、Git、Node.js 22.12+ 和 Edge。运行生成项目另需可用的 WSL Ubuntu，内有 Python 3.12、Node.js 22 以及非特权用户命名空间支持。启动脚本在项目目录安装 Windows PostgreSQL，使用 127.0.0.1 的 55483 端口。Linux 隔离执行使用独立的 PostgreSQL。首次准备依赖需要访问 npm、PyPI 和 Ubuntu 软件源。

在仓库根目录执行以下 PowerShell 命令。

```powershell
.\ops\start.ps1 -Install -Local
```

打开 [本机工作台](http://127.0.0.1:5173/)。FastAPI 监听本机 8050。日常使用下列命令。

```powershell
.\ops\start.ps1 -Local
.\ops\stop.ps1 -Local
.\backend\.venv\Scripts\python.exe .\ops\local_pg.py --stop
```

- 参照 `backend/.env.example` 在忽略跟踪的 `backend/.env` 中配置 `OPENAI_API_BASE`、`OPENAI_API_KEY`、`OPENAI_MODEL` 和 `ROUTER_MODEL`。模型服务需支持 Responses API 和结构化输出。不要把本机地址或密钥复制到云上。
- 首次运行 `ops/platform_pg.py` 时，如果存在旧 SQLite 本地库且新平台库为空，会按依赖顺序复制记录，逐表核对数量，原文件保留。数据库、凭据、日志和本机产物位于 `backend/.atoms`。不要公开、上传或手工拼接此目录。临时测试可显式传入 SQLite 地址。
- 运行依赖位于 WSL 的 `/var/tmp/atoms-v2-$UID`，由 `ops/prepare_linux.py` 准备。每次启动项目代码使用新的 bubblewrap 命名空间、临时工作目录、只读依赖和独立网络。用户项目不能读取 Windows 盘、本机服务配置或工作台数据库。重装 WSL 或变更基础锁文件后重新运行准备脚本。

## Vercel

[正式工作台](https://atoms-demo-rho.vercel.app/) 已启用服务端官方模型。关闭本机 Worker 后，新对话完整经过开发、独立验收、自动返修和发布。复测步骤、运行证据与限制见[云端交付记录](verification/cloud.md)。

### 正式站配置与发布

1. 在目标 Vercel 项目核对团队、发布身份和 Git 作者。仓库的 `ops/deploy.ps1` 会在 Hobby 环境检查当前提交作者邮箱是否匹配项目所有者。它只从已提交的 HEAD 取构建清单。发布前核对访问控制代码、服务端配置、前端和迁移均在将要发布的提交内。
2. PostgreSQL 连接写入服务端 `DATABASE_URL`，配置私有 Blob、Vercel Sandbox 访问和随机的 `WORKER_SECRET`。保留该凭据供队列签名与内部维护使用，关闭本机代理不需要删除它。正式站的体验码与模型凭据分开配置。
3. 在 Production 的服务端敏感变量中设置独立的 `OPENAI_API_KEY`。使用官方地址时不设置本机的 `OPENAI_API_BASE`。按[模型分配与预算](architecture/models.md)设置 `OPENAI_MODEL`、`ROUTER_MODEL`、`ATOMS_LEADER_MODEL`、`ATOMS_LIGHT_LEADER_MODEL`、`ATOMS_ENGINEER_MODEL` 和 `ATOMS_QA_MODEL`。角色模型不可用时，本轮记录该型号并回到基础模型。欠费、超时或格式错误不触发降级。在服务端环境中轮换密钥后重新部署，不要把密钥写进前端构建变量、命令行参数、仓库或项目规则。
4. 发布后确认工作台域名已指向目标构建。如需应用平台迁移，在受信任的维护环境配置与正式站匹配的 `WORKER_SECRET` 及准确的 HTTPS `WORKER_URL`，从仓库根目录执行下面的命令。`--init` 仅向目标服务请求迁移，完成后退出。

```powershell
.\ops\deploy.ps1
Push-Location backend
try {
    .\.venv\Scripts\python.exe -m app.worker --init
} finally {
    Pop-Location
}
.\ops\stop.ps1 -CloudWorker
```

### 如何确认云端已接管

- Vite 提供工作台。Vercel 的 `api/index.py` 运行 Python FastAPI，`api/jobs.py` 校验队列消息并推进后台步骤。Neon 保存平台状态，私有 Blob 保存 Git Bundle、源码、预览和业务库快照。生成的 React、FastAPI 及其测试在 Vercel Sandbox 执行。
- 读取 `GET /api/session`，确认 `hosted` 与 `official` 均为真。后者表明运行配置已启用模型。另需用全新自然语言任务验证真实调用、队列推进及发布。可在 Vercel 日志核对后台请求的服务域名和状态码，无需记录请求体、响应内容或认证头。
- `atoms-stages` 消费者按数据库状态领取步骤。云端模型可用时，本机代理的认领接口返回空。跨部署排查时先核对任务对应的部署、最近事件与租约。不要手动改库把旧部署的任务转给新部署。
- 本机代理仅用于未配置云端模型的环境。此时模型任务可通过 `atoms-ready` 唤醒经授权的本机代理，关闭代理后需模型的任务会等待。只有选择这种方式才需要本机的模型配置、Sandbox 访问凭据和 `.\ops\start.ps1 -CloudWorker`。本机工作台的 `-Local` 与代理的 `-CloudWorker` 分开控制。

## 执行与恢复

- 在 `backend/app/main.py` 建立 Operation、Ticket 和 Run。独立请求排队。用户修订目标时复用 Ticket 并撤销旧 Run。仅补充复现步骤或回答未冻结的澄清问题时继续原 Run。`journal.py` 用数据库事务检查项目指针、基础版本、租约、序号、候选和套件。
- `pipeline.py` 控制状态转移，`coding.py` 定义结构化工具。Engineer 可检索、按文件或补丁修改、引用模块、解析 npm/pip 依赖和触发检查。只有依赖解析阶段允许访问软件源，npm 禁止安装脚本，Python 限定二进制包。新增依赖和锁文件一起进入 Git。
- QA 与 Engineer 并行准备测试，封存后补全场景，按候选执行 Playwright、HTTP 与数据库观测。明确提出视觉验收时，额外检查目标附近的小范围截图。只修改可确定的 JSX 文本和样式，动态表达式受保护。多实例节点提交前要求确认生效范围。
- 工程自检、定位补证和环境重试独立于两轮 QA 返修。回归须缩小失败范围。重新规划保留业务标准与已用预算。最终失败保留稳定版。测试用例、预期、结果和 Git 提交关联在同一个 Run 上。要求人工确认视觉效果时，功能断言全部通过后才出现局部截图和确认入口。确认只对该候选生效。
- 用户偏好保存到平台库，`AGENTS.md` 作为项目文件进入 Git。恢复时校验目标提交与压缩包，再检查与最新业务数据的兼容性。工作副本、草稿、正式实例和 QA 数据各自隔离，历史预览使用独立的临时数据。
- 旧的 Still 计时器和历史单集合工程保留原有格式。新建全栈工程使用 `studio/base` 底座和 `studio/references` 参考模块。展示的示例名称与生成路径相区分。

## 接口与版本证据

- 当前项目通过 `GET /api/projects/{id}` 读取历史。每个版本的 `run_id` 指向验收报告。恢复版本的 `sourceEvidence` 可追溯至原验收。下载 `GET /api/projects/{id}/versions/{number}?download=true` 获得独立工程。运行明细与截图受原会话保护，单独保存在工作台。
- 通过 `GET /api/runs/{id}` 查看阶段、派工与剩余返修次数。`/events?after=` 用最后收到的序号补取事件。`/draft?source=true` 可以在首次构建前读取工作副本，`/draft` 只返回已生成预览的候选。
- 向 `POST /api/projects/{id}/operations` 传入 `requestId`、`baseVersionId`、`text` 及可选的 `selection`。接口返回 `operationId`、`ticketId` 和 `runId`。页面也使用等价的下划线字段。版本冲突返回 409。恢复可单独调用 `POST /api/projects/{id}/restore`，传入 `versionId`、`requestId` 及当前 `baseVersionId`。
- `POST /api/runs/{id}/input` 支持补充文字或指定候选的确认。`/retry` 新建关联的执行，`/cancel` 停止指定执行。写请求携带 `X-Atoms-Client: workbench` 和有效会话，使用同一个 `requestId` 重放同一操作。不要跨用户复用会话。

## 测试与资源边界

```powershell
Push-Location backend
$env:ATOMS_LINUX_TESTS='1'
uv run --frozen pytest -q
uv run --frozen ruff check app tests migrations checks
uv run --frozen alembic check
Pop-Location
Push-Location frontend
npm.cmd run lint
npm.cmd run build
$env:ATOMS_STORE='1'
npm.cmd run test:e2e -- commerce.spec.ts workbench.spec.ts
$env:ATOMS_DIALOG='1'
npm.cmd run test:e2e -- dialogue.spec.ts
Pop-Location
```

- 公网复测时通过 `TEST_URL` 指定工作台源地址。全新会话测试会创建项目，消耗沙箱、队列和数据库额度。不要将测试会话放进测试源码或日志。
- 体验码当前没有累计、每小时或全站每日任务次数上限。单 Run 的模型轮次、返修限制和服务商配额仍然有效。运行需要创建或修改项目的浏览器测试前，在测试进程设置 `DEMO_ACCESS_KEY`，仅对可信工作台地址运行。
- 测试规模的项目库按写入生成压缩快照，单份限制为 2.2 MB。发布和写入按项目加锁。冷启动需要恢复软件依赖和项目数据库。Git 历史、源码与预览合并压缩的传输上限是 2.76 MB。超过限制时保留上一稳定版。
- 登录示例采用首次创建管理员的方式，令牌仅存于预览页面内存中。部署导出工程后要先创建管理员再开放用户访问。
