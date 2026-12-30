# AgentAid 架构与公开契约

本文与 [agent-class-model.mmd](mmds/agent-class-model.mmd) 定义 AgentAid 的顶层框架与核心契约。[PHILOSOPHY.md](PHILOSOPHY.md) 说明设计哲学与本体划界。具体实现细节随开发演进逐步补充，不在早期堆砌过早抽象。

---

## 1. 隔离域（`Domain`）、主理人（`DomainOwner`）、句柄（`DomainHandle`）与配置（`DomainConfig`）

AgentAid 以 **`Domain`** 为最小自治运行单位。一台机器可同时运行多个互相隔离的 `Domain`（例如工作域、个人域、人类客户端域），每个域具备四项核心边界：
- **主理人接口 `DomainOwner`**：`Domain` 不硬绑定 `Router`，而是持有 `owner: DomainOwner`。只有 **`Human`** 与 **`Router`** 实现 `DomainOwner`（普通 `Partner` 与 `Gig` 属于域内子成员，无资格成为 `Domain` 主理人）。由此，人类用户的客户端窗口与助手集群在社交网络中彻底平权，均为独立的 `Domain`。
- **域句柄 / 名片 `DomainHandle`**：绝不使用内网或 Tailscale 的裸 IP 识别一个 `Domain`（域的识别方式面向前端暴露）。`DomainHandle` 由 `Domain` 直接持有（不放进静态 `DomainConfig`，消除配置与网络运行的循环依赖），统一承担**身份核验与凭据管理**（本域 `self_handle` 管理签名凭据，远端 `handles` 管理对方公钥验签），并集成版本化不可变 `uid`、可读 `name`、可更新地址列表、单调 `revision`、双向权限策略（`inbound_permission` / `outbound_permission`）与审批门禁标记；既是前端与业务层找到对方的直接入口（`handle.send(event)` 委托给本域 `DomainNetwork`），又通过带单调 `revision` 的签名更新安全刷新字段而不改变 `uid`。
- **网络接口 `DomainNetwork`（`<<interface>>`）**：直接面向 `Domain`、前端与 CLI 的纯网络契约，本身不含具体实现，仅声明 `discover`、`handshake`、`send`（统一支持 1v1 与群组多目标扇出）、`sendReceipt`、`publishCardUpdate` 与启停。底层「内网 + Tailscale 融合网络协议」作为**独立网络包**实现该接口并接入（可拥有自身复杂内部组件与 Go/Rust 跨语言兼容层）。
- **唯一配置真相源 `DomainConfig`**：每个域独占一份集中配置，统一收口本域目录布局、权限策略与直通路由规则（`direct_routes`），严禁各子系统各自为政私藏配置；`EventQueue`、`Scheduler` 与所有 `Agent` 均单向消费同一份 `cfg: DomainConfig`。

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
- **`DomainNetwork` 与独立网络包（`namespace Network`）**（去中心化域间连接）：
  - **所见即所得的接口隔离**：AgentAid 主模型只依赖 `DomainNetwork` 纯接口；具体的「内网（本机/LAN + mDNS）+ Tailscale（内嵌 `tsnet` / 自建 Headscale + DERP）」互补融合协议作为**独立网络包**演进与维护（允许按需引入成熟密码学库及 Go/Rust 跨语言兼容层），对外仅通过一个实现 `DomainNetwork` 接口的类接入；
  - **平等自治与双向分级句柄**：所有 `Domain` 独立自治，通过 `DomainHandle` 建立可见性与有向不对称交互边界（`Visible` / `Simplex` / `Message` / `Task`）；支持 1v1 通信、回执送返、带单调 `revision` 的签名名片更新及群组多目标可靠投递；
  - **安全边界**：本机多域与跨机通信统一过域身份验签与防重放，不以 loopback 或裸 IP 替代认证；入站验签并按 `inbound_permission` 校验后投递对应 `Event`，外发受 `outbound_permission` 与 `ApprovalEvent` 门禁保护，严禁上传本地工具轨迹与思考过程。
- **`agentaid/utils/` 统一诊断底座（日志与错误合二为一）**：
  - 饿汉单例 `DiagnosticLog`（全局实例 `Log`）采用 Nginx 引导思路：导入即在 `/tmp` 创建 `0600` 引导日志文件，配置加载注入正式目录时在锁保护下原子搬运合并至正式路径并清理临时文件；底层复用标准库隔离 `logging` 命名空间与轮转能力，上层通过 `contextvars` 作用域（`domain_id` / `component` / `event_id`）保障多域并发零串域；控制台单行紧凑、文件单行 JSONL、可选结构化 `Sink` 直连未来 `Middleware`，严禁泄露私钥、对话正文或原始包；
  - 根异常 `AgentAidError`（`code`、`retryable`、`details`、`_logged`）下设两层清晰异常树（`ConfigError`、`SecurityError`、`NetworkError -> TransportError / ProtocolError`、`StateError` 及其具体子类）；`WARN` 与 `ERROR` 强制关联具体错误/警告类型，支持 `raise Log.error(err)` 一步记录并防沿栈重复刷屏。
- **`Middleware` 与三层解耦前端架构**：
  - **第一层 · 软件基底（后端与 `Middleware`）**：后端核心设施（`Domain`、`EventQueue` 等）显式向 `Middleware` 注册并上报实时执行流与状态快照，同时推送待人类响应的事件（如 `ApprovalEvent` 与 `Router` 经 `CliTool` 提交的正式回复）并承接外部回传的消息、回执与控制指令。软件基底仅暴露稳定、语言无关的本机接口（默认 HTTP REST + SSE），彻底不绑定任何前端技术栈。
  - **第二层 · 现代 Web 核心**：面向绝大多数场景的高性能 IM 工作台核心（偏钉钉/飞书风格，基于现代 Web 技术栈如 React 19 + TypeScript + Vite，配合虚拟滚动与高频事件批处理），仅消费软件基底接口；默认展示正式回复并支持随时展开透视后端事件流、子代理轨迹、`Router` 内部思考、队列状态与记忆治理。
  - **第三层 · 多端界面与异构原生客户端**：既可基于现代 Web 核心封装跨平台外壳（浏览器 / PWA / Windows & Linux 轻量桌面壳 / Android / HarmonyOS ArkWeb 壳），也可按系统特性另辟原生技术栈（如原生 ArkUI、Android 原生、终端 TUI 或 CLI），直接操作第一层软件基底暴露的接口。
