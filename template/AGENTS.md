# 项目规则

- 使用 React、TypeScript 和 CSS，保持 App 为默认导出组件。
- 使用有语义的标签和可访问名称，交互支持键盘，控件与结果节点标注稳定 data-test。
- 项目数据通过 src/records.ts 的 useRecords 和 model.json 管理，避免直接调用外部服务、浏览器存储和远程资源。
- 使用 npm ci 安装锁定的依赖，以 npm run build 和 python server.py --check 检查前后端。
