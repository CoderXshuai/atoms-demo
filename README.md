# Atoms Demo

[在线工作台](https://atoms-demo-rho.vercel.app/) · [本地运行与部署](docs/development.md) · [验证记录](docs/verification/latest.md)

用对话开发全栈应用。描述需求，试用生成的页面，点选元素继续修改。每个验收通过的版本都可以查看源码、核对证据、恢复或导出。

## 试一次

打开工作台，输入需求并选择自动开发。提交时需要体验码，无需注册。请在同一浏览器继续操作。

> 做一本植物观察册。填写植物名称和笔记，保存后在列表显示，刷新后保留。空名称不能保存。页面像一本自然杂志，手机单列阅读。

预览中新增一条记录，刷新确认它仍在。点选标题修改文字，打开「验收」查看回归结果，再从「历史」切换版本。恢复代码保留当前业务数据。

## 如何工作

- **规划**　Router 识别意图，Leader 将需求拆成实施阶段和可观察的验收条件。
- **开发**　Engineer 在隔离环境中读写源码、运行检查。没有合适参考时，从基础工程实现业务。QA 同时设计场景。
- **交付**　平台封存候选，QA 在独立环境验证页面、接口和数据。真实缺陷最多自动返修两次，未通过的候选保留为草稿。

## 代码与文档

| 入口 | 内容 |
| --- | --- |
| [frontend/src](frontend/src) | React 工作台、点选编辑、代码和验收报告 |
| [backend/app](backend/app) · [backend/checks](backend/checks) | FastAPI、任务调度、Agent 工具、浏览器及数据检查 |
| [studio](studio) · [template](template) | 全栈基础工程、业务参考和内置演示 |
| [api](api) · [ops](ops) | Vercel 入口、队列、本地启动与部署 |
| [架构设计](docs/architecture/v2.md) · [生成与验收](docs/architecture/generation.md) · [模型与预算](docs/architecture/models.md) | 角色边界、项目规范、上下文、修复规则 |
| [开发指南](docs/development.md) · [验证与限制](docs/verification/latest.md) | 环境配置、测试、复现步骤及适用范围 |

这是受配额约束的体验环境。请使用合成数据，避免提交密钥、账号密码或真实个人资料。
