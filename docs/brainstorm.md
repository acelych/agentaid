# AgentAid 头脑风暴记录

> 状态：讨论沉淀草稿（非正式契约）。后续达成共识的架构与契约将通过 [设计议事厅](work/README.md) 正式立项，并同步落入 `docs/PHILOSOPHY.md`、公开契约文档与 [docs/mmds/agent-class-model.mmd](mmds/agent-class-model.mmd)。

---

## 一、项目定位与研发方法

- **定位**：**AgentAid** 是基于 `agentrig` 构建的、**事件驱动、以子代理为操作核心**的个人助手。
- **工程方法**：沿用 AgentRig 的 **模型驱动开发（MDD）** 全流程：
  - 软件本体论与设计哲学先行，先划清对象边界、所有权与生命周期，再落类图与代码；
  - [docs/mmds/agent-class-model.mmd](mmds/agent-class-model.mmd) 为唯一结构真相源，经 `tests/test_design_rules.py` 与 `tests/test_class_model_parity.py` 双向硬校验；
  - 重大设计决策经 [设计议事厅](work/README.md) 提案、人工审批、`check` 持证实施、双线独立审查（宏观设计审美 vs 书面契约符合性）与 `complete` 结案。

---

## 二、底座能力与边界：站在 AgentRig 肩膀上

### 1. AgentRig 已经提供的确定性能力
- **核心哲学（App-led）**：程序掌确定性控制流，模型掌语义判断；严格区分五种本体范畴（静态蓝图、受限运行实存、行动主体与共生设施、独立记录、无状态边界媒介）。
- **执行与并发**：`Agent.arun(ctx, prompt)` 后台异步启动并立即返回 `AgentResult`，支持 `getEventIter()` 实时事件流、`getClitsIter(name)` 工具提交流、`cancel()` 协作取消、`join()` 等待收尾、统一 `Status` 终态体系与 `token_usage` 观测。
- **隔离与多后端**：支持 `native`、`opencode`、`codex` 三套 Harness；`sandbox` 模式基于 `bwrap` 原路径白名单、fail-closed；支持按实例独占临时工作区与缓存回收。
- **上下文与无损回忆**：`AgentContext` 与 `Agent` 解耦，支持原子持久化、版本校验与 `fork()`；官方示例 `MemoryRecallTool`（`memrecall`）提供了「Working FIFO + Recall FIFO + 外置 `.jsonl` 无损归档 + BM25 按需召回 + `hookOutRun` 溢出续跑」范式。
- **双向交互通道（`CliTool`）**：跨 Harness 的本地 Unix Socket CLI 工具通道，支持 JSON Schema + Python `validator` 校验、`hookQuery` / `hookReply` 实时业务拒收/入队，以及 `hookOutConfigure` / `hookOutValidate` / `hookOutRun` 生命周期钩子。

### 2. AgentRig 刻意留白（即 AgentAid 的建设范围）
AgentRig 不内置：
1. 事件循环、调度器与收件箱；
2. 多 Agent / 子代理编排、任务状态机与依赖管理；
3. 外部用户通道（CLI / TUI / IM / Webhook / 定时触发）；
4. 个人长期记忆演进、偏好与持续运行的守护生命周期。

---

## 三、外部参考范式：DeepSeek Super Agent

调研了 DeepSeek Harness 团队的 **Super Agent**（`dsh-superagent-prototype` / *Exploring Super-agent Design*），其核心思想与 AgentAid 高度契合：

- **核心痛点**：模型能力提升后，瓶颈不再是模型智力，而是**人的注意力带宽**（人同时最多盯 3～5 个交互会话窗口，被迫沦为手动项目经理）。
- **四大目标特征**：
  - **连续（Continuous）**：跨渠道保持统一助手体验与上下文连贯；
  - **高效（Efficient）**：后台异步并行推进多项复杂任务；
  - **主动（Proactive）**：基于事件监听主动发现问题并介入，只在需要人类决策、遇到阻断或交付成果时打扰；
  - **持久（Persistent）**：7×24 长期运行，崩溃与重启可恢复。
- **五个关键架构原语**：
  1. **Router（轻盈协调者）**：常驻、刻意保持轻量与快速，只做事件准入、路由分发与全局视图维护，不亲自干重活。
  2. **Worker（隔离执行单元 / 子代理）**：每个任务（Ticket）绑定独立隔离会话与工作目录，异步并行执行重活，上下文互不污染，可建立父子或上下游任务依赖。
  3. **Trigger + 快慢路径过滤**：外部信号统一抽象为事件，先由确定性规则过滤噪音（快路径），再交模型语义判断是否立项（慢路径）。
  4. **Thread 直通（Thread Subscription）**：首条事件经 Router 立项并派发给 Worker 后，后续属于同一 Thread（同一话题/PR/任务追问）的事件直接路由给该 Worker，不重复惊动 Router。
  5. **存算分离（Outbox + 持久化状态）与 Watchdog**：入站事件账本、Ticket 状态、持久化 Outbox 与执行环境解耦；Watchdog 定期做进程健康与语义进度检查（识别卡死或原地打转）。

---

## 四、核心架构思辨与收敛过程

### 1. 核心难题：谁该拿 `memrecall`？
围绕“轻量化”与“全局视野”的张力展开了讨论：
- 如果 **Router 拿 `memrecall`**，Router 会不会变得很重？
- 如果 **单独开一个 Librarian 子代理**专门管记忆，Router 对事情全貌不清楚，还配当 Router 吗？

### 2. 第一步拆解：破除“分页 = 变重”的错觉 + 三层信息边界
- **`memrecall` 不是重活工具，而是常驻 Router 的“虚拟内存分页器（Swap）”**：
  - 没有 `memrecall`，7×24 运行的 Router 上下文会无限膨胀（变慢、变贵、溢出），或被迫做有损压缩丢失细节；
  - 配上 `memrecall` 并把 `working_ratio` / `recall_ratio` 设小，平时 Router 永远只背着极小、恒定的近期窗口；90% 常规路由根本不触发检索；需要回顾旧事时调用本地检索只需几毫秒、零额外 LLM 调用，远胜跨代理去问 Librarian。
- **三层信息边界（保证 Router 既轻又有全貌）**：
  1. **当下全貌（确定性热状态）**：当前活跃的 Tickets / Workers / Threads、待触发定时事件、用户核心偏好——由内核在每轮唤醒 Router 时确定性投影进上下文，体积小、100% 准确、不靠回忆；
  2. **历史全貌（Router 自己的情景账本）**：只沉淀“事件摘要 + 决策 + 派发了什么 Ticket + 最终结案结论”，超出小窗口后进入 Router 的记忆存储，按需回忆；
  3. **执行细账与海量资料（Worker 隔离区）**：Worker 干活时的代码 diff、命令日志、试错过程全部留在 Worker 自己的上下文里，绝不倒灌污染 Router；长周期 Worker 可各自独立挂载自己的 `memrecall`；跨大量旧 Worker 日志或个人文档库的深度考古，才属于派发调研型 Worker 的重活。

### 3. 第二步演进：从「睡觉 + Dreamer 子代理」收敛到「系统自检即事件 + Router 自管记忆 + 事件队列 CRUD」
- **中间方案（已收敛简化）**：曾考虑引入“睡觉（Sleep）”模式——Router 真正停机，由独立的 `Dreamer` 子代理获得记忆独占写权，负责清点哪些记忆重要（巩固）与哪些可忘掉（遗忘）。
- **最终收敛思路（更简洁、本体更统一）**：
  1. **不需要独立的 Dreamer 子代理，也不需要复杂的停机/唤醒状态机**。
  2. **「睡觉」更全面地说是「系统自检」，其执行很快，本身就是事件队列里的一条事件**。
  3. **Router 是自身记忆的唯一所有者**：收到系统自检事件时，Router **自己一边回忆、一边判断**哪些记忆重要、哪些不重要；对不重要的记忆有明确的操作选择：
     - **删除（delete）**
     - **降低权重（demote / lower weight）**
     - **集中压缩（compact / merge）**
     - 同时可顺带巡检当前活跃任务与待跟进事项。
  4. **Router 可以 CRUD 事件队列（自我调度闭环）**：
     - Router 通过确定性工具（`CliTool`）对事件队列中的未来/待触发事件执行增删改查；
     - 定时提醒、周期巡检、延迟跟进（例如“30 分钟后检查某 Worker 进度”，自然覆盖部分 Watchdog 巡检职责）、安排下一次系统自检等，全部统一为**事件队列里的事件**，无需另造平行子系统。
     - （建议约束：允许 Router CRUD 未来/待触发事件，但已发生的历史事件账本保持不可变，仅追加记录事实。）

---

## 五、当前初步凝聚的四域骨架

```text
外部通道 / 定时器 / Worker 回执
            │  (统一封装为 Event)
            ▼
  ┌───────────────────┐    CRUD 未来事件
  │   EventQueue      │◄──────────────────┐
  │  (持久化 + 定时调度) │                   │
  └─────────┬─────────┘                   │
            │ 到点分发                     │
            ▼                             │
  ┌───────────────────┐   CliTool 通道    │
  │   Router (主脑)    ├──────────────────┤
  │  · 轻窗口 + 记忆工具 │  · 记忆维护(查/删/降权/压缩)
  │  · 语义路由与决策   │  · 派发/消息/取消 Worker
  │  · 自检事件整理记忆 │  · 写入 Outbox 回复用户
  └─────────┬─────────┘
            │ 派发 & 生命周期管理（内核托管）
            ▼
  ┌───────────────────┐
  │  Workers (子代理)  │  每个对应独立 agentrig.Agent
  │  · 独立上下文/沙箱  │  异步 arun，结果/求助作为 Event 回流
  └───────────────────┘
```

1. **EventQueue（事件与调度内核）**：统一承接外部信号、Worker 回执、定时/延迟/周期事件（含系统自检）；持久化不丢；暴露受控的未来事件 CRUD 给 Router。
2. **Router（唯一常驻主脑）**：常驻 `agentrig.Agent` + 持久化 `AgentContext` + 确定性 `CliTool` 集合（记忆查/删/降权/压缩、事件队列 CRUD、Worker 控制、Outbox 回复）。
3. **Workers（子代理执行核心）**：按需派发的独立 `agentrig.Agent` 实例，隔离上下文与工作区/沙箱，可按任务选择 Harness（`native` / `opencode` / `codex`），异步执行并将完成/失败/求助回流为事件。
4. **Channels & Outbox（通道与可靠投递）**：入站通道将外部输入转为 Event；出站 Outbox 持久化待发消息并可靠投递，实现存算分离。

---

## 六、待继续头脑风暴与拍板的开放问题

1. **Thread 直通 vs 全经 Router**：
   - 后续针对某个活跃 Worker 的用户追问，是采用 Super Agent 的 **Thread 直通**（直接送入该 Worker），还是 MVP 阶段先统一经 Router 转交以保持极简？
2. **Worker 的定义方式与拓扑**：
   - 子代理是按预定义 **Profile / 角色预设**（如编码、调研、通用，绑定不同模型/Harness/沙箱策略），还是允许 Router 动态拼装工作区、只读路径与 Harness？
   - 子代理之间是严格**星型拓扑**（所有协调经由内核/Router），还是允许 Worker 之间建立依赖或直接通信？
3. **主循环的唤醒节拍与打断策略**：
   - 多个事件短时间内同时到达时，内核是**批量合成**为 Router 的一轮输入，还是严格**逐事件串行**？
   - Router 正在运行一轮时用户发来新消息，是排队等待本轮结束，还是支持用户显式打断/取消？
4. **记忆工具的具体数据模型与存储**：
   - 在 `memrecall` 双 FIFO 思路基础上升级支持 `id`、`weight`、删除、降权、集中压缩：
     - 删除是物理删除，还是软删除/冷归档（移出活跃检索但保留审计）？
     - 底层持久化选纯标准库 JSONL 还是 SQLite？
     - 是否需要把“人类可读可编辑的长期记忆 Markdown（如用户偏好/核心事实）”与“情景记忆库”区分开？
5. **交互通道（Channel）的 MVP 形态**：
   - 第一版主力交互入口选什么？（如本地常驻 Daemon + CLI/TUI 客户端，同时预留 `Channel` 抽象后续接飞书 / Telegram / Webhook）
6. **信任与安全边界**：
   - 不同 Worker 的默认隔离策略（`sandbox` vs `host`、路径白名单）；
   - 高风险操作（删文件、发外部消息、执行危险命令）是否需要引入人工确认事件机制？
7. **MVP 最小闭环场景**：
   - 明确 1～2 个最先要端到端跑通的真实个人助手场景，作为第一阶段架构设计、类图建模与验收的试金石。
