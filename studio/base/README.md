# 全栈工程

安装 Node.js 22.12+、uv、Python 3.12 和 PostgreSQL 16+。为项目单独创建一个数据库并将其连接字符串设为 DATABASE_URL。不要使用工作台平台库。

在 backend 目录执行 `uv sync --frozen`、`uv run alembic upgrade head`、`uv run pytest -q` 和 `uv run uvicorn app.main:app --port 8080`。接口文档位于 http://127.0.0.1:8080/api/docs 。

在 frontend 目录执行 `npm ci`、`npm run build` 和 `npm run dev`，使用终端打印的地址。开发代理会将 /api 转到本机 8080。独立部署时由同域网关将 /api 转发给 FastAPI。新建迁移前在开发库执行 `uv run alembic revision --autogenerate -m change`，复核后单独应用。备份业务数据，不要在生产数据库运行测试。
