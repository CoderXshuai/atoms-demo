# 工程规则

使用 React、TypeScript、Vite、FastAPI、Pydantic、SQLAlchemy 和 Alembic。所有数据库操作使用项目连接，凭据仅从环境读取。后端业务权限由服务端强制执行。金额以整数分保存。异步操作包含错误反馈。页面控件使用明确标签与稳定的 data-test。相对路径 /api/ 访问后端。禁止把密钥、测试账户和业务记录提交到项目。
