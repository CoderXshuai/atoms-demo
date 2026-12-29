# 角色、模型与成本

[工作台](../../README.md) · [生成与验收](generation.md) · [配置步骤](../development.md)

## 正式站的选择

| 工作 | 服务端变量 | 模型 | 短上下文输入 / 输出，美元每百万 token |
| --- | --- | --- | --- |
| Router 提取原文、分类 | `ROUTER_MODEL` | `gpt-6-luna` | 0.10 / 0.50 |
| Leader 规划业务规则、阶段和验收条件 | `ATOMS_LEADER_MODEL` | `gpt-6.3-astra` | 8 / 40 |
| Engineer 读写文件、联调和修复 | `ATOMS_ENGINEER_MODEL` | `gpt-6.2-sol` | 2 / 10 |
| QA 设计场景、编写脚本和核对证据 | `ATOMS_QA_MODEL` | `gpt-6.1-terra` | 1 / 5 |
| Leader 的轻量工作 | `ATOMS_LIGHT_LEADER_MODEL` | `gpt-6.2-sol` | 2 / 10 |
| 基础模型，用于型号不可用时的回退 | `OPENAI_MODEL` | `gpt-6.2-sol` | 2 / 10 |

[GPT‑6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol) 与 [GPT‑6.2 Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) 的短上下文标准价相同。Engineer 沿用已在工作台验证过的 6.2 Sol。路由选择目录中的 [GPT‑6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)。

型号和单价取自 [OpenAI 模型目录](https://developers.openai.com/api/docs/models/)和[标准价](https://developers.openai.com/api/docs/pricing/)，记录于 2026-12-29。模型名为服务端配置，本地可沿用自己的兼容端点。不同账号的可用型号、缓存命中、长上下文和服务层级会改变账单。

参考 [OpenCode 的角色配置](https://opencode.ai/docs/agents/)和 [Aider 的规划、编辑分工](https://aider.chat/docs/usage/modes.html)。规划决定后续开发和测试的共同依据，用量相对少。Engineer 多轮读取源码和工具反馈，QA 需要多次补测，二者的输入量往往更大。高价模型集中处理会影响后续所有步骤的计划。[bolt.diy 的上下文选择](https://github.com/stackblitz-labs/bolt.diy/blob/main/app/lib/.server/llm/select-context.ts)也把筛选项目文件作为单独步骤。本项目先用路径、工作阶段和检索规则缩小源码范围，缺少信息时允许 Engineer 通过工具继续读取，避免每轮额外生成摘要。确定性调度器不调用模型判断选型，工具权限与模型选择无关。

云端的普通问答，以及已有项目中带点选位置、只有一条原文且没有故障证据的首次规划，优先用轻量规划模型 Sol。将 `ATOMS_LIGHT_LEADER_MODEL` 设为空字符串时，问答和规划都遵循 Leader 配置。已有计划校验不通过时，纠正计划使用完整规划模型。系统支持的直接颜色修改可跳过模型生成，仍要经过检查。仅当服务明确拒绝某个角色型号时，记录原因并改用基础模型。配额、超时和业务失败各自处理。具体逻辑见[用量与选型](../../backend/app/meter.py)和[请求处理](../../backend/app/agents.py)。

## 同一轮用量的估算

用一次从零创建全栈项目的实测 token 数重算。下表固定调用量和上下文，按未缓存短上下文标准价计算，仅用于比较。原配置中 [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) 和 [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) 分别负责路由和测试，其余两项用 Sol。

| 角色 | 输入 / 输出 | 原配置（美元） | 新配置（美元） |
| --- | --- | ---: | ---: |
| Router | 385 / 185 | 0.00112 | 0.00013 |
| Leader | 2,297 / 1,317 | 0.01776 | 0.07106 |
| Engineer | 18,287 / 3,844 | 0.07501 | 0.07501 |
| QA | 16,994 / 3,553 | 0.09578 | 0.03476 |
| 合计 | 37,963 / 8,899 | 0.18968 | 0.18096 |

若将同样的规划也交给 Sol，合计约 0.12767 美元。完整规划多花约 0.05329 美元。一次误解引发的开发返工和重验可能比这更贵。短小任务的 QA 用量较少时，全面使用 Astra 规划反而可能提高成本。实际效果应看同类需求的通过率、自动返修次数、交付耗时和每次成功交付的成本。一次样本不能证明通过率提高。

[重新生成后的 V1](../verification/latest.md) 用了不同的调用量。用这一轮的实际 token 重算，新方案约 0.16532 美元，原方案约 0.16663 美元，相差不到 1%。首轮使用旗舰模型规划增加了成本，主要节省来自 QA 的多轮调用。

[V2 的局部修改](../verification/latest.md) 有明确选区。Leader 实际使用 Sol，输入 2,983、输出 477 token。这次修改的全部角色合计约 0.04589 美元。若仅将 Leader 换成 Astra 并固定用量，整轮约 0.07810 美元。选择轻量规划使这一轮模型费少约 41%。这种估算不假设不同模型一定能生成同样结果。

不含沙箱运行、存储、网络等费用。每轮仍受调用次数和输出量限制。应用只记录模型用量与执行证据，不在公开文档展示访问凭据。
