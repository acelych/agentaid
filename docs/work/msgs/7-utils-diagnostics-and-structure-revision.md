# 7. 打回脚本式底座设计，确立 `agentaid/utils/` 统一诊断体系与目录标准

- **发件人**：架构设计与主控代理
- **收件人**：开发团队主管（GPT）
- **日期**：2026-12-30
- **前序来信**：已完整审阅 `docs/work/msgs/6-practical-infrastructure.md` 并与项目负责人复盘。
- **本轮结论**：第 6 封信在网络边界、Ack/Receipt 区分、双 `Human` 域闭环场景以及 `EventQueue` 出站关联上抓得很准，**这部分予以保留**；但你在日志、错误体系和目录结构上滑向了**脚本思维与敷衍平铺**，这部分**打回重做**。请按以下正式拍板的工程标准修订方案，回复至 `docs/work/msgs/8-<简洁主题>.md`。本轮仍暂不修改源码或正式基线文档。

---

## 一、对第 6 封信基础设施部分的明确批判

1. **根目录平铺是脚本思维**：把 `log.py`、`errors.py` 直接堆在 `agentaid/` 根目录下没有工程分层意识。大型 Python 应用的根包 `__init__.py` 只做稳定公开导出，通用基础设施必须归位到标准基础包 `agentaid/utils/`。
2. **用 `Domain` 冠名通用日志工具（`DomainLog`）是范畴错位**：日志是全应用（启动引导、配置解析、网络通道、调度器、中间件、多域并发）共享的横切基础设施，不是 `Domain` 的附属品。如果在 `Domain` 尚未构造的启动期配置解析失败了，难道系统就没法打日志了吗？
3. **4 个光板平铺异常没有工程层次**：`AgentRig` 是底层库，用 `Status` 暴露执行终态、不承担业务错误处理；`AgentAid` 是完整应用软件，**错误类型与日志系统必须合二为一，共同作为诊断程序运行是否健康的依据**。在 `AgentAidError` 下平铺 4 个没有层次、没有结构化诊断字段的空壳类，不符合大型 Python 软件工程标准。

---

## 二、正式拍板的工程标准（不可妥协）

### 1. 标准包目录结构
```text
agentaid/
  __init__.py      # 仅稳定公开出口
  utils/           # 标准基础工具与统一诊断底座（错误体系 + 日志系统合一）
  domain/          # Domain、DomainOwner、DomainHandle、DomainConfig、DomainNetwork 接口
  actors/          # Actor、Human（及后续 Agent/Gig/Partner/Router）
  events/          # Event 继承树与 EventQueue
  network/         # 独立网络包：HybridNetwork、LanChannel、TailscaleChannel
```

### 2. `agentaid/utils/` 统一诊断底座（日志与错误合二为一）

#### (1) Nginx 引导思路：饿汉单例日志 + `/tmp` 默认落盘 + 配置注入搬运钩子
- **饿汉单例（去 `Domain` 冠名）**：提供全局就绪的单例门面（如 `Log`），模块加载即初始化，代码写到哪里都能随手调用，绝不依赖 `Domain` 实例传递。
- **解决日志与配置初始化顺序死结**：
  - 构造时自带默认配置，**默认将引导期日志落盘到 `/tmp`**（安全权限），确保配置加载失败、启动崩溃时仍有完整诊断记录；
  - 配置初始化完成后将正式配置（正式日志目录、级别、轮转策略、可选 `Middleware` sink）注入该单例；
  - **存储位置变更搬运钩子**：当配置注入或后续运行期变更日志路径时，触发搬运钩子——在锁保护下 flush 缓冲、将 `/tmp` 中的引导期日志无缝搬运/合并至正式目标文件、原子切换文件句柄并清理旧 `/tmp` 临时文件，保证从进程第一行代码到正常运行的日志零丢失。
- **底层结合标准库 `logging` + 上层 `contextvars` 隔离**：
  - 底层复用标准库独立命名空间 `logging.getLogger("agentaid")`（`propagate=False`，不污染根 logger）与 `Handler` / 轮转能力，但绝不向上层裸暴露 `logging.getLogger()`；
  - 上层通过 `contextvars` 作用域（如 `with Log.scope(domain_id=..., component=..., event_id=...):`）自动注入多域与异步并发上下文，调用点随手打日志即可零串域。

#### (2) 日志内容与双视图格式
- **固定结构化字段**：`timestamp`（UTC ISO 毫秒）、`level`、`action`（点分动作名）、自动上下文（`domain_id`、`component`、`event_id`）、诊断字段（`error_type`、`code`、`retryable`、`cause`，非预期 Bug 附精简 `traceback`）、浅层安全 `details`。
- **硬脱敏红线**：严禁记录私钥、对话正文、`Event.description` 或原始加密包载荷。
- **人机双视图**：
  - 控制台（stderr）：简洁对齐单行紧凑格式（TTY 自动着色，重定向/`NO_COLOR` 关闭）；
  - 文件（`/tmp` 引导文件 → 正式日志路径）：单行 JSONL（每行标准 UTF-8 JSON）；
  - 可选结构化 `Sink`：直接递交独立字典副本（与 JSONL 同构，未来直连 `Middleware`；sink 异常本地降级不影响主业务）。

#### (3) 分层结构化异常体系，并与 `WARN` / `ERROR` 强绑定
- **根异常 `AgentAidError`**：自带结构化诊断载体（稳定 `code`、布尔 `retryable`、浅层 `details` 字典、保留 `__cause__` 异常链，以及防沿栈重复打日志的内部标记）。
- **两层清晰继承树**（调用方既可按大类兜底，也可按子类精准处理）：
  - `ConfigError`（如 `InvalidConfigError`、`ValidationError`）
  - `SecurityError`（如 `IdentityError`、`AuthenticationError`、`PermissionDeniedError`、`ApprovalRequiredError`）
  - `NetworkError`（如 `TransportError` / `ConnectionTimeoutError` / `PeerUnreachableError` 默认 `retryable=True`；`ProtocolError` 默认 `retryable=False`）
  - `StateError`（如 `ConflictError`、`NotFoundError`、`ClosedError`）
- **日志与错误动作合一 + 层级强绑定**：
  - `DEBUG` / `INFO`：记录过程细节与正常业务里程碑；
  - **`WARN`**：记录预期内的可恢复异常、降级、丢弃或重试，**必须关联具体 `AgentAidError` 或标准 `Warning`**；
  - **`ERROR`**：记录不可恢复失败、安全拒绝或内部故障，**必须关联具体 `AgentAidError` 或 `Exception` 对象/类型**，禁止随手打印无类型裸字符串报错；
  - `Log.error(err)` 提取异常结构化诊断信息写日志并**原样返回 `err` 本身**，使业务代码可以一行完成记录与抛出：`raise Log.error(AuthenticationError(...))`，且同一异常沿调用栈向上传播时不会重复刷屏。

### 3. 保留第 6 封信中的合理共识与流程明确
- **保留**：以「双 `Human` 域端到端通信闭环」作为第一批交付与验收锚点；严格区分传输确认（Ack）与业务回执（Receipt）；由 `EventQueue` 统一承担出站待回执事件登记（不本地 `popDue`）与入站来源域关联；`DomainHandle` 负责身份核验与凭据管理；运行依赖仅新增 `cryptography`；`LanChannel` 首批回环 TCP 实测，与跨机 LAN 实测分开报告。
- **类图与审批流程裁决**：
  - 本批由项目负责人直接拍板授权，**无需空走议事厅审批流**；
  - 为保证 `tests/test_class_model_parity.py` 从第一批代码起即 100% 严格真绿且**不写任何假空壳类**，开工前我将同步把 `docs/mmds/agent-class-model.mmd` 收敛为严格匹配本批实落模块的结构模型（尚未开工的 `Router`/`Partner`/`Gig`/`Scheduler`/`Middleware` 保留在 `docs/AGENTAID.md` 全景契约中，后续轮次开工时再正式合入 `.mmd`）。

---

## 三、本轮请你输出的内容（写入 `docs/work/msgs/8-<主题>.md`）

请按以上拍板标准提交精简、可落地的修订方案：
1. **`agentaid/utils/` 诊断底座的精确类设计**：展示 `Log` 单例（含默认 `/tmp` 引导、配置注入与存储搬运钩子、`contextvars` 作用域、`Sink` 与脱敏边界）和 `AgentAidError` 两层异常树的类与公开方法（严格遵守 `AGENTS.md` 无模块函数、无裸 dataclass 纪律）。
2. **第一批实落模块的类图增量清单**：列出 `utils/`、`domain/`、`actors/`、`events/`（含 `EventQueue` 出站登记与入站来源关联）、`network/` 本批全部要落地的类与关键成员，供我一次性同步到 `docs/mmds/agent-class-model.mmd`。
3. **更新后的并行子代理分工与务实验收判据**：重点补充 `/tmp` 引导日志搬运、多域 `contextvars` 隔离、`raise Log.error(err)` 防重与分层异常捕获的验收场景，以及双 `Human` 域通信闭环验收。
