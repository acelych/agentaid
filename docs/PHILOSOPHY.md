# AgentAid 设计哲学与软件本体论

[AGENTAID.md](AGENTAID.md) 与 [agent-class-model.mmd](mmds/agent-class-model.mmd) 定义 AgentAid 的结构与公开契约。本文阐明这些设计背后的第一性原则与本体划界。

AgentAid 构建在 `agentrig` 之上：AgentRig 解决“确定性地运行单个 Agent、隔离工作区与交付执行记录”，AgentAid 解决“把多个隔离 Agent 组织成事件驱动、持久运行、可观测、可去中心化互联的个人助手系统”。

---

## 一、六条核心设计信条

### 1. 做支持，把可能性交给未来（机制与策略分离）
内核只提供确定性、正交、可组合的通用机制——事件队列、权限边界、子代理生命周期、集中记忆挂载、可观测中间件与对等互联信封；不在核心层写死狭隘的业务玩法（例如固定的业务工种、死板的作品流程或强业务陪伴规则）。诸如“主动提醒/跟进”“定期巡检”“记忆自检”都是建立在通用事件机制上的上层用法，未来的策略随时可以生长与替换。

### 2. 域内唯一配置真相源，域间以分级句柄构成去中心化社交网络
一个人未必只有一个助手（工作、生活、敏感项目完全可能需要物理隔离），未来也需要与同事的助手协作。所有 **`Domain`** 在物理与治理上都是**平等自治的独立节点**，不存在父子进程式的“上级归属”：
- **域内（Intra-domain）**：每个隔离域（`Domain`）由实现 `DomainOwner` 接口的主理人（仅 **`Human`** 或 **`Router`** 有资格担任；普通 `Partner` 与 `Gig` 不可作为域主理人）统筹，并独占一份集中配置 **`DomainConfig`**（不分散到各组件各自为政）。在助手域内，`Router` 最大的意义不是“全知全能的包工头”，而是**本域控制面的权限边界**——只有 `Router` 拥有 CRUD 未来事件队列、维护直通路由、雇佣/归档非 Router `Partner` 与派发 `Gig` 的权限。
- **域间（Inter-domain）**：一个 `Domain` 挂载其他 `Domain` 时，挂的不是进程或对象引用，也不是易漂移的裸 IP，而是一张集不可变 `uid`、名称、加密识别、可更新网络地址、分级权限与事件收发于一体的**活句柄 / 名片（`DomainHandle`）**。所谓“域嵌套”与“社交网络”，本质上是由不同可见度与权限层级的句柄编织而成的有向信任图：
  - **可见（Visible）**：仅知道对方存在与公开名片，不能发事件；
  - **单向触达（Simplex）**：允许发送 `SimplexEvent`（通知/信号，不要求回执）；
  - **双向对话（Message）**：允许发送 `MessageEvent`（沟通与问答）；
  - **委托任务（Task）**：允许发送 `TaskEvent`（要求对方执行任务并按 `receipt_schema` 交付）。
- **互补组网与独立网络包**：网络层收敛为「内网（本机/LAN）+ Tailscale（含自建 Headscale/DERP）」互补双通路，不伪造万能插件的虚假一致性；同时遵循“所见即所得”原则，AgentAid 主模型只暴露纯接口 **`DomainNetwork`**，将内网与 Tailscale 融合协议（含密码学依赖及可能的 Go/Rust 跨语言兼容层）作为独立网络包实现并接入。

### 3. 人与 Agent 平权建模为 `Actor`
系统里一切能够发起、执行或接收抄送的主体，抽象为共同基类 **`Actor`**，只包含纯粹的 **`Human`** 与 **`Agent`**（不捏造 `System(Actor)` 伪本体）。
- 权限裁决统一锚定在 `(sender, executor)` 身份关系上，而不是靠拆分“用户事件 / 同事事件 / Agent 事件”来硬编码；
- 审批拍板不再游离为平行子系统，而是 **`executor = Human` 的 `ApprovalEvent`**，前端就是人类 `Actor` 消费事件与提交回执的窗口。

### 4. 事件按通信方向二分：单向 `SimplexEvent` vs 双向 `DuplexEvent`
- **`SimplexEvent`（单向）**：无 `sender: Actor`，仅记客观来源，无回执契约——自然承载 CI 告警、Webhook、前置脚本命中、异常信号等客观环境事实；
- **`DuplexEvent`（双向）**：有 `sender: Actor`、`cc: List[Actor]` 与 **`receipt_schema` / `receipt`**——统一承载 `MessageEvent`（沟通）、`TaskEvent`（任务/日程/自检）与 `ApprovalEvent`（审批）。所有双向事件均须按 Schema 提交回执并原子结案。
- **严格串行 + 透明直通**：发给同一 `executor` 的事件严格逐条串行消费；`EventQueue` 消费 `DomainConfig` 在入队时执行确定性权限安检与透明路由（`Human` 无需关心事件最终路由到 `Router` 还是直通某个 `Partner`）。

### 5. 数据面与控制面物理隔离（内心戏不直出）
Agent 的正文输出与 CoT 是“内部思考”（允许自由推演、权衡甚至 OOC），**不直接等同于对外言行或系统动作**。
- `Router` 面向用户的正式回复、事件回执提交、未来事件 CRUD、子代理派发与跨节点发送，全部必须通过 `agentrig.CliTool`（`clits`）显式提交；
- 程序靠 `agentrig` 的 `sandbox`（`bwrap` 原路径白名单）从物理上封死 `Router` 对用户业务项目目录的访问，而不是靠提示词口头叮嘱。

### 6. 反黑盒：后端注册到中间件，前端反馈中间件需求
事件驱动 + 多子代理异步并发的系统如果只有聊天框，后端一切调度与状态都将沦为黑盒。
- 后端核心设施（`Domain`、`EventQueue` 等）必须显式向 **`Middleware`** 注册并持续上报实时事件流与状态快照；
- **`Middleware`** 同时是双向契约层：它把需要人响应的事件（待审批拍板、阻塞求助、正式回复）显式推给前端，并承接前端回传的人类消息、回执与控制指令。

---

## 二、Agent 二分本体与资源归属

AgentAid 中所有执行代理严格分为两类，以不可妥协的结构不变量划界：

| 维度 | `Gig`（零工） | `Partner`（伙伴，含 `Router`） |
| --- | --- | --- |
| **存在意义** | 一次性任务执行单元，用完即焚 | 长期存续的特定领域协作者，动态生灭 |
| **上下文与 `memrecall`** | **无**（不保存跨任务上下文） | **必须有**（持久化 `AgentContext` + 集中管理的 `MemoryRecallTool`） |
| **工位（`Workstation`）** | **无**（仅使用单次自动临时工作区） | **有**（每个 `Partner` 独占一个持久工位目录） |
| **运行 `env.workspace`** | 自动临时目录 | **永远落在自己的工位** |
| **外派项目目录权限** | 仅本次任务临时授权 `env.paths` | 保留自身工位，外派项目目录持久登记在 `Workstation.project_grants` 并挂入 `env.paths` |
| **成员画像（`bio`）** | 无 | 自由文本介绍（可附链接指向工位说明或个人主页） |
| **控制面权限** | 无 | 普通 `Partner` 无事件/子代理 CRUD 权限；**仅 `Router` 持有域内控制面权限** |

### 为什么「工位」与「集中记忆」必须分离？
- **工位（`Workstation`）** 是 `Partner` 自己的办公桌（沙箱内可读写），存放主动整理的计划、笔记、草稿与中间产物，确保外派驻场时不污染用户项目仓库。
- **集中记忆（`<memories_dir>/<partner_id>.sqlite`）** 由系统统一管理、不挂载进沙箱文件系统，仅通过 `MemoryRecallTool` 访问——既防止模型在工位执行命令时误删/破坏自身记忆库，又按 `Partner` 分库隔离治理权限（`allow_governance=True` 仅作用于自身档案）。

---

## 三、刻意拒绝的反模式

| 刻意拒绝的模式 | 造成的本体错位 | AgentAid 的替代方案 |
| --- | --- | --- |
| **配置分散、各自为政** | 权限、直通规则与信任表散落各处，无法统一审计 | 每域唯一 `DomainConfig`，所有运行设施单向消费同一份 `cfg` |
| **单方法空壳服务类（如独立 `EventFilter`）** | 把一个本应消费集中配置的方法强行包装成类 | `EventQueue` 消费 `DomainConfig` 在入队时直接完成安检与透明路由 |
| **平行的 `ApprovalQueue` 与 `EventQueue`** | 两套队列各自维护状态、持久化和回执流 | `ApprovalEvent` 作为 `executor = Human` 的 `DuplexEvent` 统一进 `EventQueue` |
| **伪本体 `System(Actor)` 与孤立 `SignalEvent`** | 为凑 `sender` 捏造没有意图的系统主体 | 区分无 `sender` 的 `SimplexEvent` 与主体间双向 `DuplexEvent` |
| **常驻发言人 `Facade`** | 制造记忆双真相源与串行两跳延迟 | 唯一域内 `Router` + `CliTool` 发言闸门 |
| **独立 `Librarian` / `Dreamer` 子代理** | 割裂全局视野，引入复杂停机/抢锁状态机 | `Router` 自带 `MemoryRecallTool`；系统自检即 `TaskEvent`，只读盘点后执行 `merge`/`delete`/`evict` |
| **硬编码固定业务 `Partner` 角色** | 工种重叠引起路由扯皮，扼杀个人助手生长性 | 仅内置 `Router`，其余 `Partner` 按需配置或动态生灭 |
| **正文正则解析控制指令** | 数据面与控制面混杂，极易误触发或被注入 | 所有控制、回执与正式回复一律走 Schema 校验的 `CliTool` |
| **靠提示词约束高危副作用或安全边界** | 概率性组件无法承担确定性安全契约 | `bwrap` 沙箱物理封死路径 + `ApprovalEvent` 原子回执门禁 |
