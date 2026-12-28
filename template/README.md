# 应用启动说明

要求 Node.js 22.12+ 和 Python 3.11+。运行 `npm ci`、`npm run build`、`python server.py --check`，然后执行 `python server.py`，浏览器打开 http://127.0.0.1:8080 。

React 入口位于 src/main.tsx。Python 服务提供静态文件以及 GET 和 PUT /api/records。模型字段由 model.json 声明，首次访问自动应用 migrations/001.sql。默认数据库为 records.sqlite3。修改前备份此文件。每次写入需要上一版 rev，过期请求会返回 409。导出包只含源码，工作台中的业务记录不随源码导出。本地单用户运行，禁止直接作为公开服务暴露。
