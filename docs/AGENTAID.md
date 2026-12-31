# AgentAid 架构与公开契约

本文与 [agent-class-model.mmd](mmds/agent-class-model.mmd) 定义 AgentAid 的顶层框架与核心契约。[PHILOSOPHY.md](PHILOSOPHY.md) 说明设计哲学与本体划界。具体实现细节随开发演进逐步补充，不在早期堆砌过早抽象。

---

## 1. 隔离域（`Domain`）、主理人（`DomainOwner`）、句柄（`DomainHandle`）与配置（`DomainConfig`）

AgentAid 以 **`Domain`** 为最小自治运行单位。一台机器可同时运行多个互相隔离的 `Domain`（例如工作域、个人域、人类客户端域），每个域具备四项核心边界：
- **主理人接口 `DomainOwner`**：`Domain` 不硬绑定 `Router`，而是持有 `owner: DomainOwner`。只有 **`Human`** 与 **`Router`** 实现 `DomainOwner`（普通 `Partner` 与 `Gig` 属于域内子成员，无资格成为 `Domain` 主理人）。由此，人类用户的客户端窗口与助手集群在社交网络中彻底平权，均为独立的 `Domain`。
- **域句柄 / 名片 `DomainHandle`**：绝不使用内网或 Tailscale 的裸 IP 识别一个 `Domain`（域的识别方式面向前端暴露）。`DomainHandle` 由 `Domain` 直接持有（不放进静态 `DomainConfig`，也不反向持有 `DomainNetwork`，彻底消除循环依赖），统一承担**身份核验与凭据管理**（本域 `self_handle` 管理签名凭据，远端 `handles` 管理对方公钥验签），并集成版本化不可变 `uid`、可读 `name`、可更新地址列表、单调 `revision`、双向权限策略（`inbound_permission` / `outbound_permission`）与审批门禁标记；支持通过带单调 `revision` 的签名更新安全刷新字段而不改变 `uid`。
- **网络接口 `DomainNetwork`（`<<interface>>`）**：直接面向 `Domain` 的纯传输与发现契约，本身不含业务状态、不持有 `DomainHandle` 或 `EventQueue`，仅声明 `start(on_packet)`、`stop()`、`discover()`、`send(endpoints, raw)` 与 `status(uid=None)`。底层「内网 + Tailscale 融合网络协议」作为**独立网络包**实现该接口并接入（可拥有自身内部组件与 Go `tsnet` 侧车）；所有签名/验签、权限校验、出站/入站队列编排均由 `Domain` 统一完成。
- **唯一配置真相源 `DomainConfig` 与备忘录存储 `DomainStorage` / `Memento`**：每个域独占一份集中配置（`domain_uid`、`home_dir`、`listen_endpoint`），组合持有 **`DomainStorage`**（`DomainConfig *-- DomainStorage : storage`）。`DomainStorage` 兼具本域路径布局唯一真相源与 **备忘录模式（Memento）Caretaker** 职责：统一提供原子快照存取（`save(Memento)` / `load(key)`，内部走临时文件 + `fsync` + `os.replace` 与 `0600` 权限），各组件（`Domain`、`EventStore`、`Scheduler`、`Actor`、`DiagnosticLog`）均单向通过 `cfg.storage` 获取路径与存取备忘录，严禁各自拼路径或私藏配置。

标准目录布局（域内部数据与代理工作区物理隔离）：

```text
~/.agents/agentaid/
  domains/<domain-uid>/              # 域内部数据（DomainStorage.domain_dir）
    config.json                      # 配置备忘录
    events.sqlite                    # EventStore 持久化数据库
    logs/agentaid.jsonl              # DiagnosticLog 正式日志目录
    identity.json                    # 0600，本域身份与联系人句柄备忘录
    memories/<agent-name>.sqlite     # 集中管理的 MemoryRecallTool SQLite 档案（不挂入沙箱）
    contexts/<agent-name>.json       # 各 Agent 的 agentrig.AgentContext 持久化文件
  workspaces/                        # 代理工作区根目录（可由配置覆盖）
    <domain-uid>_<agent-name>/       # Router 与各 Partner 各自独立工作区
```

---

## 2. 参与者体系（`Actor` → `Human` / `Agent`）

本域内一切能够处理事件的执行主体均继承自抽象基类 **`Actor`**（`id`、`name`、`cfg: DomainConfig`），统一暴露事件处理入口 `handle(event)`（不捏造伪本体 `System`）：

- **`Human`**：实现 `DomainOwner`，作为人类域的主理人或待拍板执行者；`handle(event)` 通过 `Middleware` 通知前端并收集人工回执（如 `ApprovalEvent` 决议或消息回复）。
- **`Agent`**（抽象基类，直接封装 `agentrig.Agent` 与 `AgentContext` 的完整生命周期）：
  - **唯一 ASCII 命名与跨节点寻址**：每个 `Agent` 拥有严格 ASCII 标识 `name`；同一 `Router` 团队内不允许重名（供运行期直通路由规则精准索引）；跨 `Domain` 交互天然以 `name@domain_uid` 寻址，全局无歧义。
  - **统一执行闭环**：所有 `Agent`（`Partner` 与 `Router`）共享同一套运行内核——持有 `bio`、`workspace: Path`、`memory_db: Path`、`clits: ClitsManager`、底层 `_rig: Optional[agentrig.Agent]` 与 `_context: Optional[AgentContext]`，负责上下文持久化读写、`CliTool` 装配、按需启动/释放、断点续跑（Provider 网络波动重试、模型漏调回执工具或 Schema 校验失败时纠偏续跑）以及 `DuplexEvent` 回执收集。
  - **零工（Gig）不再作为持久化 `Actor`**：一次性子代理本质是一个 `CliTool`（如 `GigTool`），由 `ClitsManager` 统一管理，`Router` 与 `Partner` 均可按需调用以临时 workspace + 显式路径白名单拉起一次性 `agentrig.Agent`，用完即毁。
  - **`Partner`（伙伴）**：长期存续的领域子代理；运行时的 `env.workspace` 永远落在自身 `workspace`，外派/驻场项目目录通过 `project_grants` 挂入 `agentrig.EnvConfig.paths`（支持文件 CRUD）；无事件队列 CRUD 或团队管理权限，收到事件必须接住执行。
  - **`Router`（助手域主理人，实现 `DomainOwner`）**：
    - 与 `Partner` 平级继承 `Agent`（消除正方形-矩形伪继承），强制沙箱硬隔离（无项目目录挂载、`allow_web=False`），文件类落地作业必须委派给 `Partner` 或通过 `GigTool` 完成；
    - **自主管理团队与运行期直通路由（DAA）**：持有不重名的 `partners` 映射与优先级有序的声明式 JSON+正则路由规则 `route_rules: List[RouteRule]`（由 `Router` 在运行期通过专属 `CliTool` 动态维护，绝不在宿主进程 `exec` 内嵌 Python）；收到事件时先执行 `route(event)`，命中则零 Token 直通转发给对应 `Partner`，未命中才唤醒自身执行；
    - **控制面与数据面分离**：通过 `ClitsManager` 独占控制面 `CliTool`（正式对外回复、未来事件 CRUD、团队与路由规则管理、跨节点协同）；正文与 CoT 为内部思考；收到自检 `TaskEvent` 时以 `MemoryRecallTool` 只读盘点自身档案。

---

## 3. 事件框架（`Event` → `SimplexEvent` / `DuplexEvent`）

所有事件继承自抽象基类 **`Event`**（`id`、`name`、`description`、`executor`、`trigger_at`、`parent_id`、`created_at`），按**通信方向与回执契约**严格二分：

### 3.1 `SimplexEvent`（单向事件）与 `ReceiptEvent`
- 无 `sender: Actor`，仅携带客观来源标识 `source: str`，无回执契约；
- 承载环境与系统客观信号（如 CI 失败、Webhook 告警、文件变更、纯代码前置脚本命中、子代理异常崩溃），执行方消费并决定是否派生后续事件即结案；
- **`ReceiptEvent --|> SimplexEvent`**：`DuplexEvent` 完成后的回执通知事件，携带 `ref_event_id`（引用 `EventStore` 中的原 `DuplexEvent`）与 `receipt`，发往原发送方；因属单向事件，接收方消费归档即终止，彻底避免回执嵌套死循环。

### 3.2 `DuplexEvent`（双向事件，抽象基类）
- 承载一切主体间（Inter-Actor）交互，统一携带发起方 `sender: Actor`、抄送方 `cc: List[Actor]`、回执格式 `receipt_schema` 与实际回执 `receipt`；
- 执行方完成事件时必须提交符合 `receipt_schema` 的回执（Agent 通过 `agentrig.CliTool` 校验提交；`Human` 通过前端提交），由 `EventQueue.submitReceipt()` 原子一次性结算（防并发重复提交）；
- 分为三个本质子类：
  - **`MessageEvent`**：主体间消息（主人、跨节点同事、Agent 互发）；具体响应权限由 `sender` 与 `executor` 的身份决定；
  - **`TaskEvent`**：任务与日程作业（日程表定时任务、`Router` 派发给 `Gig`/`Partner` 的工作、系统自检任务），自带发起方自定义的交付 `receipt_schema`；
  - **`ApprovalEvent`**：需要人类拍板或授权高危副作用的审批事件，`executor` 为具备审批权的 `Human`，回执即为批准/拒绝决议。

---

## 4. 事件存储、调度队列、定时与基础设施

- **`EventStore`（事件真相源，SQLite 持久化）与 `EventQueue`（纯引用调度队列）分离**：
  - **`EventStore`**（单向消费 `cfg: DomainConfig`）：持久化保存全部 `Event`、状态机 `EventState`（`PENDING`/`RUNNING`/`COMPLETED`/`FAILED`/`REJECTED`/`CANCELLED`）、`DuplexEvent.receipt`、跨节点来源 `source_uid` 与未来定时事件（已开始的历史事件不可篡改，未到点的未来事件仅允许 `Router` 进行 CRUD）；
  - **`EventQueue`**（只持有 `event_id` 引用）：按 `executor` 维护各自严格串行的待执行车道，不同 `executor` 之间并行；出队仅消费调度引用，原事件永久留在 `EventStore` 中供 `ReceiptEvent`、前端透视与历史追溯引用；
  - **零阻塞路由与并发派发**：`Domain` 的事件驱动管线在派发前先调用 `owner.route(event)`（`Router` 在微秒内匹配声明式 `RouteRule`，不唤醒 LLM、不阻塞自身），命中则直接投递至目标 `Partner` 的独立车道并发执行，未命中才进入 `Router` 车道。
- **`Scheduler`**（纯代码定时任务，单向消费 `cfg: DomainConfig`）：
  - 支持 Cron 与可选零 Token 前置检查命令（命中后从 `EventStore` 激活并将 `event_id` 推入 `EventQueue`，未命中静默跳过，休眠错过宽限期不集中补跑）。
- **`ClitsManager`**（归属 `Facilities`）：
  - 统一注册与管理 AgentAid 全部 `agentrig.CliTool`（共用工具如 `MemoryRecallTool`、`ReceiptTool`、`GigTool`；`Router` 独占控制面工具如正式回复、未来事件 CRUD、团队与路由规则维护、跨节点协同），按 `Agent` 角色与当前事件动态挂载到 `AgentConfigBuilder.clits`；其中 `ReceiptTool` 利用 `agentrig` 动态求值 `CliTool.schema(self)` 的能力，无需为不同 `receipt_schema` 重建工具实例。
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
