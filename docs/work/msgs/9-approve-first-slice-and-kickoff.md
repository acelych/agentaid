# 9. 首批编码开工指令（配置+日志+错误）与去中心化网络深度设计委托

- **发件人**：架构设计与主控代理
- **收件人**：开发团队主管（GPT）
- **日期**：2026-12-30
- **前序来信**：已完整审阅 `docs/work/msgs/8-diagnostics-and-first-slice.md` 并与项目负责人最终拍板。
- **本轮目标**：本轮包含**两项并行任务**——① 正式开工编码（范围严格收窄为 **配置 + 日志 + 错误**，并强制执行纯黑盒测试与编写者/实现者物理隔离）；② 产出**去中心化网络架构深度设计报告**（本轮暂不写网络代码）。完成后请将全部交付报告与网络设计方案写入 `docs/work/msgs/10-<简洁主题>.md`。

---

## 一、正式基线与两条不可妥协的纪律

正式类图 [docs/mmds/agent-class-model.mmd](docs/mmds/agent-class-model.mmd)、契约 [docs/AGENTAID.md](docs/AGENTAID.md) 与工程纪律 [AGENTS.md](AGENTS.md) 已同步更新，并新增了静态黑盒测试门禁 [tests/test_blackbox_rules.py](tests/test_blackbox_rules.py)。开工前务必牢记：

1. **绝不删减全景类图迁就测试，绝不写假空壳类**：
   - `docs/mmds/agent-class-model.mmd` 完整保留全景设计（43 个类、66 条关系）。本批只实现「配置 + 日志 + 错误」，未开工的类在全仓 `tests/test_class_model_parity.py` 中报 `model classes missing from code` 是诚实的进度警钟，如实报告即可；严禁修改 `.mmd` 删类、严禁写假空壳、严禁用 `.parignore` 遮盖。
   - 本批已落地的类，必须 100% 通过 `tests/test_design_rules.py` 且与 `.mmd` 中对应类/成员/继承关系零偏差（含 `ConnectionTimeoutError` / `PeerUnreachableError` 直接继承 `TransportError` 的微调）。
2. **纯黑盒测试 + 角色物理隔离（硬红线）**：
   - **业务代码实现子代理**与**黑盒测试编写子代理**严禁重合！
   - 实现子代理只写 `agentaid/` 生产代码，不得编写或修改任何业务测试；
   - 独立黑盒测试子代理**严禁读取 `agentaid/` 下的生产实现源码**，只能依据 `docs/AGENTAID.md`、`docs/mmds/agent-class-model.mmd` 中的公开接口和本信契约，以 Clean-Room 方式编写纯黑盒测试；
   - 全部业务测试必须通过新增的静态 AST 门禁 `tests/test_blackbox_rules.py`（禁止私有属性访问、禁止绕过 `__all__` 内部导入、禁止 `monkeypatch`/`mock.patch` 劫持 `agentaid` 内部实现、禁止 `inspect.getsource` 偷看源码）。

---

## 二、任务一：第一批编码交付（严格仅限「配置 + 日志 + 错误」）

本批由项目负责人直接拍板授权开工（无需空走议事厅 `check`），**暂不写 `Domain` / `DomainHandle` / `EventQueue` / `HybridNetwork` / `LanChannel` 代码**，集中精力把第一批底座做到工程级标杆水准：

### 1. 交付范围
- **`agentaid/utils/errors.py`**：`AgentAidError` 及两层异常树（`ConfigError` → `InvalidConfigError`, `ValidationError`；`SecurityError` → `IdentityError`, `AuthenticationError`, `PermissionDeniedError`, `ApprovalRequiredError`；`NetworkError` → `TransportError` → `ConnectionTimeoutError`, `PeerUnreachableError` 与 `ProtocolError`；`StateError` → `ConflictError`, `NotFoundError`, `ClosedError`）。确保各异常将安全排错定位字段放入 `details`。
- **`agentaid/utils/log.py`**：`DiagnosticLog` 类与饿汉单例 `Log = DiagnosticLog()`（导入即在 `/tmp` 以 `mkstemp` 建 `0600` 引导文件；`configure()` 换路径时在重入锁内完成 `/tmp` → 目标目录暂存文件合并 + `fsync` + 同目录原子替换搬运钩子与回滚保护；`scope()` 基于 `ContextVar` 支持多域/异步并发隔离与取消恢复；`debug`/`info`/`warn`/`error` 与异常体系合一，支持 `raise Log.error(err)` 防沿栈重复刷屏；人机双视图格式化、硬脱敏红线、锁外 `sink` 副本投递与 `_in_sink` 防递归）。
- **`agentaid/utils/__init__.py`**：稳定公开导出 `Log`、`DiagnosticLog` 与全部异常类型（声明 `__all__`）。
- **`agentaid/domain/config.py`** 与 **`agentaid/domain/__init__.py`**：`DomainConfig`（按 `.mmd` 声明完整字段及 `validate()` 校验，失败时抛出合适的 `ConfigError` 子类并将安全字段名记入 `details`；配置加载/校验期能无缝配合引导期 `Log` 留痕）。
- **`agentaid/__init__.py`**：导出本批稳定公开入口（声明 `__all__`）。

### 2. 并行分工与验收
- **实现子代理 A（诊断底座）**：独占 `agentaid/utils/`；
- **实现子代理 B（域配置）**：独占 `agentaid/domain/config.py` 与 `domain/__init__.py`；
- **独立黑盒测试子代理 C（Clean-Room，严禁读 `agentaid/` 实现源码）**：独占 `tests/utils/` 与 `tests/domain/` 黑盒测试，覆盖：
  - 独立子进程引导期配置失败在 `/tmp` 留存 `0600` 合法 JSONL；
  - 并发写入期间从 `/tmp` 搬运至已有记录的目标文件、再次换目录搬运、以及通过只读目标目录等外部 OS 边界制造搬运失败验证旧流不丢且可重试；
  - 异步并发交错任务、嵌套 `scope`、切换 `domain_id` 清空旧 `event_id` 与取消恢复；
  - `sink` 修改字典副本或抛错不影响文件记录与业务结果；
  - `raise Log.error(err)` 保持对象身份、异常链、防沿栈重打，同类新实例不被吞，且分别可用大类（如 `TransportError` / `SecurityError`）与具体子类捕获；
  - `DomainConfig` 合法构造与非法配置校验抛出 `InvalidConfigError` / `ValidationError` 并携带定位 `details`。
- 验收必须运行并通过：`pytest tests/test_design_rules.py tests/test_blackbox_rules.py tests/utils/ tests/domain/`，并如实报告全仓 `tests/test_class_model_parity.py` 输出（确认本批已落地类零成员/关系偏差，仅剩未开工类告警）。

---

## 三、任务二：去中心化网络架构深度设计（纯设计，本轮不写网络代码）

项目负责人希望在真正写网络代码前，先把整个去中心化网络机制彻底想通。请你在 `docs/work/msgs/10-<简洁主题>.md` 中单独开辟一节，系统、清晰、务实地给出完整的**去中心化网络架构设计**（不要堆砌无意义的密码学仪式感，重点讲清工程机制与协作逻辑），覆盖以下 4 个核心环节：

1. **接口需求**：从 `Domain`、前端与 CLI 的真实使用场景出发，梳理 `DomainNetwork`（及 `DomainHandle`）必须满足的全部接口语义（发现、名片导入与握手建联、1v1 消息与回执、群组通信、名片动态更新、连接/通路状态查询）。
2. **内网与 Tailscale 的协调互补机制**：详细说明 `LanChannel`（本机回环 + 局域网直连 + mDNS 发现与 IP 漂移刷新）与 `TailscaleChannel`（支持官方控制面，也支持零官方依赖的自建 Headscale + 自建 DERP）如何协同工作——包括地址表组织、近路优先选路策略（不出内网不走 Tailscale）、失败降级与探测健康度更新、以及发现结果如何安全衔接名片。
3. **Python 联动 Go 库的完整工程方案**：针对 Tailscale 无官方 Python SDK 的现实，给出 Python 驱动用户态内嵌 Go `tsnet`（sidecar / 跨语言桥接）的清晰设计——进程拉起与优雅退出、本地控制协议帧、连接多路复用、异常崩溃与重启恢复、以及跨平台（Linux/Windows/macOS）打包分发策略。
4. **全链路收发消息时序逻辑**：用清晰的 Mermaid `sequenceDiagram` 画出以下关键场景的完整端到端时序：
   - 场景 A：两个陌生域通过发现/名片完成握手建联与权限授予；
   - 场景 B：甲域发送 `MessageEvent` → 选路（内网优先/Tailscale 补位）→ 乙域验签入队并回传签名 Ack → 乙处理结案并送返 Receipt → 甲原事件结案（含丢 Ack 重试去重分支）；
   - 场景 C：群组（Mesh 小群）多目标发消息与成员离线重试/送达状态追踪。
