# AgentAid 架构与公开契约

本文与 [agent-class-model.mmd](mmds/agent-class-model.mmd) 定义 AgentAid 的顶层框架与核心契约。[PHILOSOPHY.md](PHILOSOPHY.md) 说明设计哲学与本体划界。具体实现细节随开发演进逐步补充，不在早期堆砌过早抽象。

---

## 1. 隔离域（`Domain`）与唯一配置真相源（`DomainConfig`）

AgentAid 以 **`Domain`** 为最小自治运行单位。一台机器可同时运行多个互相隔离的 `Domain`（例如工作域、个人域），每个域独占一份集中配置 **`DomainConfig`**，作为本域的**唯一配置真相源**：
- 统一收口本域目录布局、权限策略、直通路由规则（`direct_routes`）与对等节点信任表（`peers`），严禁各子系统各自为政私藏配置；
- `EventQueue`、`Scheduler`、`PeerLink` 与所有 `Agent` 均单向消费同一份 `cfg: DomainConfig`。

单域默认目录布局：

```text
<root_dir>/
  state.sqlite                 # 事件队列、定时规则、Partner 档案
  identity.json                # 0600，本域节点身份与对等节点登记
  workstations/<partner_id>/   # 各 Partner（含 Router）的独立持久工位
  memories/<partner_id>.sqlite # 集中管理的 MemoryRecallTool SQLite 档案（不挂入沙箱）
  contexts/                    # 各 Partner 的 AgentContext 持久化文件
```

---

## 2. 参与者体系（`Actor` → `Human` / `Agent`）

系统中一切能够发起、执行或接收抄送的主体均继承自抽象基类 **`Actor`**（`id`、`name`），仅包含两类纯粹主体（不捏造伪本体 `System`）：

- **`Human`**：本域主人或外部人类（如跨节点同事）。既可发起消息与任务，也可作为 `ApprovalEvent` 的 `executor` 接收待拍板请求并经前端提交回执。
- **`Agent`**（抽象基类，底层基于 `agentrig.Agent` 驱动，单向消费 `cfg: DomainConfig`）：
  - **`Gig`（零工）**：无持久上下文、无 `MemoryRecallTool`、无工位；使用 `agentrig` 自动临时工作区与本次任务显式路径白名单，执行完毕按事件 `receipt_schema` 提交回执后即销毁。
  - **`Partner`（伙伴）**：长期存续，持有自由文本画像 `bio`（可附链接）、独占持久 `Workstation` 与集中管理的 `MemoryRecallTool`（`<memories_dir>/<partner_id>.sqlite`）。
    - **工位不变量**：运行时的 `env.workspace` **永远落在自身 `Workstation`**；外派/驻场项目目录通过 `Workstation.project_grants` 持久登记并挂入沙箱 `env.paths`，不污染用户项目仓库。
    - **权限边界**：普通 `Partner` 只是有记忆、负责特定领域的长期子代理，**没有**事件队列 CRUD 或派发/管理其他 `Agent` 的权限。
  - **`Router`（本域唯一内置特殊 `Partner`）**：
    - 独占本域控制面权限：未来事件 CRUD、直通路由与成员配置维护、派发 `Gig`、创建/归档非 Router `Partner`、发起审批与跨节点协同；
    - **数据面与控制面分离**：正文与 CoT 为内部思考（不直接展示给用户），正式对外回复与控制动作一律经 `agentrig.CliTool` 提交；
    - **沙箱硬隔离**：强制 `sandbox` 模式、`allow_web=False`、`project_grants` 恒为空，物理上禁止访问用户业务项目目录；
    - **系统自检**：收到自检 `TaskEvent` 时以 `MemoryRecallTool` 只读盘点自身档案，执行 `merge` / `delete` / `evict`。

---

## 3. 事件框架（`Event` → `SimplexEvent` / `DuplexEvent`）

所有事件继承自抽象基类 **`Event`**（`id`、`name`、`description`、`executor`、`trigger_at`、`parent_id`、`created_at`），按**通信方向与回执契约**严格二分：

### 3.1 `SimplexEvent`（单向事件）
- 无 `sender: Actor`，仅携带客观来源标识 `source: str`，无回执契约；
- 承载环境与系统客观信号（如 CI 失败、Webhook 告警、文件变更、纯代码前置脚本命中、子代理异常崩溃），执行方消费并决定是否派生后续事件即结案。

### 3.2 `DuplexEvent`（双向事件，抽象基类）
- 承载一切主体间（Inter-Actor）交互，统一携带发起方 `sender: Actor`、抄送方 `cc: List[Actor]`、回执格式 `receipt_schema` 与实际回执 `receipt`；
- 执行方完成事件时必须提交符合 `receipt_schema` 的回执（Agent 通过 `agentrig.CliTool` 校验提交；`Human` 通过前端提交），由 `EventQueue.submitReceipt()` 原子一次性结算（防并发重复提交）；
- 分为三个本质子类：
  - **`MessageEvent`**：主体间消息（主人、跨节点同事、Agent 互发）；具体响应权限由 `sender` 与 `executor` 的身份决定；
  - **`TaskEvent`**：任务与日程作业（日程表定时任务、`Router` 派发给 `Gig`/`Partner` 的工作、系统自检任务），自带发起方自定义的交付 `receipt_schema`；
  - **`ApprovalEvent`**：需要人类拍板或授权高危副作用的审批事件，`executor` 为具备审批权的 `Human`，回执即为批准/拒绝决议。

---

## 4. 事件队列、定时与基础设施

- **`EventQueue`**（单向消费 `cfg: DomainConfig`）：
  - **唯一队列**：统一承载发往 `Router`、`Partner`、`Gig` 与 `Human` 的全部事件（不再另建平行的审批队列）；
  - **入队安检与透明路由**：`enqueue(event)` 依据 `cfg` 校验 `sender -> executor` 权限（拦截越权直通、必要时改道 `Router`）；当 `Human` 未显式指定 `executor` 时，依据 `cfg.direct_routes` 自动决定直通目标 `Partner` 还是默认落入 `Router`；
  - **严格串行消费**：发往同一 `executor` 的事件严格逐条串行出队，不同 `executor` 之间并行；
  - **未来可 CRUD、历史不可变**：已进入执行的事件不可篡改，尚未到点的未来事件仅允许 `Router` 进行 CRUD。
- **`Scheduler`**（纯代码定时任务，单向消费 `cfg: DomainConfig`）：
  - 支持 Cron 与可选零 Token 前置检查命令（命中才投递事件，未命中静默跳过，休眠错过宽限期不集中补跑）。
- **`PeerLink`**（去中心化对等互联，单向消费 `cfg: DomainConfig`）：
  - 基于长期非对称密钥自证节点身份（`node_id`），支持本地/内网直连与可选中继；入站验签并隔离不可信边界后投递 `MessageEvent`，外发受 `cfg.peers` 信任策略与 `ApprovalEvent` 门禁保护，严禁上传本地工具轨迹与思考过程。
- **`Middleware`**（可观测与交互中间件）：
  - 后端核心设施（`Domain`、`EventQueue` 等）显式向 `Middleware` 注册并上报实时执行流与状态快照；
  - 同时作为面向 `Human` 前端的双向契约层：推送待人类响应的事件（如 `ApprovalEvent` 与 `Router` 经 `CliTool` 提交的正式回复），并承接前端回传的消息、回执与控制指令。对外默认采用本机 HTTP REST + SSE，确保后端全链路透明、拒绝黑盒。
