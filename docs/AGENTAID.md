# AgentAid 架构与公开契约

本文与 [agent-class-model.mmd](mmds/agent-class-model.mmd) 定义 AgentAid 的顶层框架与核心契约。[PHILOSOPHY.md](PHILOSOPHY.md) 说明设计哲学与本体划界。具体实现细节随开发演进逐步补充，不在早期堆砌过早抽象。

---

## 1. 隔离域（`Domain`）与目录布局

AgentAid 以 **`Domain`** 为最小自治运行单位。一台机器可同时运行多个相互隔离的 `Domain`（例如工作域、个人域），每个域拥有独立目录：

```text
<root_dir>/
  state.sqlite                 # 事件队列、直通路由、定时规则、Partner 档案、审批队列
  identity.json                # 0600，本域节点身份与对等节点登记
  workstations/<partner_id>/   # 各 Partner（含 Router）的独立持久工位
  memories/<partner_id>.sqlite # 集中管理的 MemoryRecallTool SQLite 档案（不挂入沙箱）
  contexts/                    # 各 Partner 的 AgentContext 持久化文件
```

---

## 2. 事件框架（`Event` 继承体系、`EventQueue` 与 `Scheduler`）

采用显式语义子类而非通用键值容器，所有驱动源继承自抽象基类 `Event`：
- `UserEvent`：用户或外部交互通道输入的消息；
- `ScheduleEvent`：定时/延迟触发事件（含纯代码前置条件脚本命中结果）；
- `ReportEvent`：子代理（`Gig` / `Partner`）完成、进展或求助回流的回报；
- `SelfCheckEvent`：系统自检事件（触发记忆盘点治理与任务巡检）；
- `ApprovalEvent`：人类拍板审批后的结算回执；
- `PeerEvent`：去中心化对等节点（其他隔离域或同事的 `Router`）发来的跨节点事件。

### 路由、串行与定时
- **严格串行 + 直通机制**：发给同一 `Agent`（`Router` 或任一 `Partner`）的事件严格逐条串行消费；高频或专属通道事件可经 `EventQueue.bindDirectRoute()` 绑定直通路由，直接送达目标 `Partner`，绕过 `Router` 实现多代理并行。
- **未来可 CRUD、历史不可变**：已进入执行的事件作为事实记录不可篡改；尚未到点的未来事件仅允许 `Router` 进行 CRUD。
- **纯代码定时（`Scheduler`）**：支持 Cron 与可选零 Token 前置检查命令（命中才投递 `ScheduleEvent`，未命中静默跳过，休眠错过宽限期不集中补跑）。

---

## 3. Agent 体系（`Agent` → `Gig` / `Partner` → `Router`）

所有代理共享统一抽象基类 `Agent`（底层基于 `agentrig.Agent` 驱动），严格二分：

- **`Gig`（零工）**：无持久上下文、无 `MemoryRecallTool`、无工位；使用 `agentrig` 自动临时工作区与本次任务显式路径白名单，跑完将结果回流为 `ReportEvent` 后即销毁。
- **`Partner`（伙伴）**：长期存续，持有自由文本画像 `bio`（可附链接）、独占持久 `Workstation` 与集中管理的 `MemoryRecallTool`（`<memories_dir>/<partner_id>.sqlite`）。
  - **工位不变量**：运行时的 `env.workspace` **永远落在自身 `Workstation`**；外派/驻场项目目录通过 `Workstation.project_grants` 持久登记并挂入沙箱 `env.paths`，不污染用户项目仓库。
  - **权限边界**：普通 `Partner` 只是有记忆、负责特定领域的长期子代理，**没有**事件队列 CRUD 或派发/管理其他 `Agent` 的权限。
- **`Router`（本域唯一内置特殊 `Partner`）**：
  - 独占本域控制面权限：未来事件 CRUD、绑定直通路由、派发 `Gig`、创建/归档非 Router `Partner`、发起审批与跨节点协同；
  - **数据面与控制面分离**：正文与 CoT 为内部思考（不直接展示给用户），正式对外回复与控制动作一律经 `agentrig.CliTool` 提交；
  - **沙箱硬隔离**：强制 `sandbox` 模式、`allow_web=False`、`project_grants` 恒为空，物理上禁止访问用户业务项目目录；
  - **系统自检**：收到 `SelfCheckEvent` 时以 `MemoryRecallTool` 只读盘点自身档案，执行 `merge` / `delete` / `evict`。

---

## 4. 三大基础设施（`ApprovalQueue`、`PeerLink`、`Middleware`）

- **`ApprovalQueue`（审批队列）**：统一承载人类拍板决策与高危副作用门禁，结算后向 `EventQueue` 投递 `ApprovalEvent`，并同步通知 `Middleware` 在前端呈现待拍板需求。
- **`PeerLink`（去中心化对等互联）**：基于长期非对称密钥自证节点身份（`node_id`），支持本地/内网直连与可选中继；入站验签并隔离不可信边界后投递 `PeerEvent`，外发可受 `ApprovalQueue` 策略门禁保护，严禁上传本地工具轨迹与思考过程。
- **`Middleware`（可观测与交互中间件）**：后端各设施（`Domain`、`EventQueue`、`ApprovalQueue` 等）显式向 `Middleware` 注册并上报实时执行流与状态快照；同时把需要人类响应的需求推给前端、接收前端回传的反馈与指令。对外面向 Web 前端 / CLI / TUI 默认采用本机 HTTP REST + SSE，确保后端全链路透明、拒绝黑盒。
