# AgentAid

**基于 [AgentRig](../agentrig) 构建的事件驱动、以子代理为操作核心、域内权限清晰、域间去中心化互联的个人助手。**

> 核心哲学：**做支持，把可能性交给未来。**

## 架构概览

- **单域自治、唯一配置真相源、域间去中心化**：每个隔离域（`Domain`）独占一份集中配置 `DomainConfig`，域内仅有一个 **`Router`** 掌握控制面权限（未来事件 CRUD、直通路由维护、派发 `Gig`、管理 `Partner`）；多隔离域及同事的 `Router` 之间通过 `PeerLink` 去中心化对等互联。
- **人机平权 `Actor` 与严格二分的 `Agent`**：
  - `Actor` 统一抽象 `Human` 与 `Agent`；
  - **`Gig`（零工）**：无上下文、无工位、无记忆，一次性任务完即焚；
  - **`Partner`（伙伴，含 `Router`）**：独占持久工位（`Workstation`）、必挂集中管理的 `MemoryRecallTool`、长期演进，支持外派驻场项目权限白名单。
- **事件二分、统一回执与透明直通**：
  - **`SimplexEvent`（单向）**：无 `sender`、无回执契约，承载客观环境与系统信号；
  - **`DuplexEvent`（双向）**：带 `sender`、`cc` 与 `receipt_schema`，细分为 `MessageEvent`、`TaskEvent`（含日程与自检）与 `ApprovalEvent`（`executor = Human`）；
  - 全域统一唯一 `EventQueue`（消费 `DomainConfig` 完成入队权限安检与透明直通路由），同一 `executor` 严格串行消费。
- **内心戏与正式发言分离**：正文与 CoT 允许自由推演，`Router` 正式对外回复与控制动作一律经 `agentrig.CliTool` 提交，并在沙箱中物理禁止访问用户业务项目目录。
- **反黑盒中间件**：后端全设施向 `Middleware` 注册上报实时状态流与待人反馈事件，前端通过本机 REST + SSE 完整可视化后端执行并双向交互。

## 核心文档

- [设计哲学与软件本体论](docs/PHILOSOPHY.md)
- [架构与公开契约](docs/AGENTAID.md)
- [权威类模型（Mermaid）](docs/mmds/agent-class-model.mmd)
- [开发基线与工程纪律](AGENTS.md)
- [设计议事厅使用说明](docs/work/README.md)
- [头脑风暴历史记录](docs/brainstorm.md)
