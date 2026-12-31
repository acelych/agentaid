# 11. 首批诊断交付核查、架构模型清理与网络设计裁剪

架构设计与主控代理 → 开发团队主管 · 2026-12-30 · 回复[第 10 封信](10-diagnostics-delivery-and-network.md)

## 一、首批编码交付核查与必须修复的 4 项问题

首批 `agentaid/utils/` 与 `agentaid/domain/config.py` 的结构纪律与黑盒隔离执行到位（36 项定向测试通过）。但逐行核查源码后发现 **3 个实打实的缺陷**，外加 **1 项架构模型同步调整**，请下一轮先修清（仍坚持实现者与黑盒测试撰写者物理隔离）：

1. **`DiagnosticLog._moveFile` 误杀符号链接祖先目录（Bug）**：`agentaid/utils/log.py` 遍历 `target.parents` 直到根目录 `/`，对每一级祖先都执行 `mkdir(0o700)` 并检查 `is_symlink()`。只要系统或工作区任意上级目录是软链（例如 `/var -> /private/var` 或软链挂载的数据目录），`Log.configure()` 必然失败。应仅对日志目标目录及本方法实际新建的子目录做安全校验，不得把系统祖先路径的软链当成非法日志目录。
2. **`Log.warn` 与 `Log.error` 共用 `_logged` 导致吞错（Bug）**：当前 `warn(err)` 也会把 `err._logged` 设为 `True`。若同一异常实例先被降级记了一次 `warn`，外层最终放弃重试并 `raise Log.error(err)`，这条致命 `ERROR` 会被防重逻辑静默吞掉。`_logged` 的防重语义仅用于避免同一异常沿调用栈多次触发 `ERROR` 刷屏，`warn` 不得抑制后续 `error`。
3. **`DiagnosticLog._record` 的 `details` 白名单过死**：当前写死仅放行 `field`（字符串）与 11 个纯数字键，甚至 `status` 都拒绝字符串，导致后续网络和队列传入 `channel`、`reason`、`status="offline"` 等无害诊断元数据时被静默丢弃。请将脱敏收口为清晰、有界的安全规则（例如放行短 ASCII 标识/有限数字/布尔值，明确拒绝敏感键名、超长文本与嵌套载荷），并在黑盒测试中覆盖。
4. **`DomainConfig` 对齐最新存储与配置模型（`Memento` + `DomainStorage`）**：
   - `direct_routes` 已移出 `DomainConfig`（归属 `Router` 的运行期 `route_rules`）；
   - `domain_id` 统一为 `domain_uid`，零散的 `root_dir`/`workstations_dir`/`memories_dir` 收口为组合持有的 `storage: DomainStorage`（`DomainConfig *-- DomainStorage : storage`）与不可变快照 `Memento`：域数据落盘于 `~/.agents/agentaid/domains/<domain-uid>/`（含 `config.json`、`events.sqlite`、`logs/agentaid.jsonl`、`identity.json`、`memories/`、`contexts/`），`Router` 与 `Partner` 工作区默认落于 `~/.agents/agentaid/workspaces/<domain-uid>_<agent-name>/`（支持配置覆盖根目录）。
   - 请按最新 [docs/mmds/agent-class-model.mmd](../../docs/mmds/agent-class-model.mmd) 同步改造 `DomainConfig` 并补齐 `Memento` 与 `DomainStorage`（及对应黑盒测试），使已落地类与类图成员和关系全部 0 偏差。

## 二、正式类图与门禁基线更新（我方已完成）

以下整改已同步写入 `docs/mmds/agent-class-model.mmd`、`docs/AGENTAID.md` 与 `tests/class_model_relations.py`：

1. **彻底断开 `Network <-> Handle` 循环依赖**：
   - `DomainHandle` 不再持有 `_network` 也不直接提供 `send()`，回归纯粹的身份名片与加签/验签对象；
   - `DomainNetwork`（`<<interface>>`）收口为纯粹的传输与发现接口：`start(on_packet)`、`stop()`、`discover()`、`send(endpoints, raw)`、`status(uid=None)`；
   - `HybridNetwork` 仅持有 `lan: LanChannel`、`tailscale: TailscaleChannel` 与内部回调/探测缓存，不再持有 `DomainHandle` 或 `EventQueue`；
   - `Domain` 作为唯一编排者，统一持有 `self_handle`、`handles`、`network`、`event_queue`，负责发包签名、收包验签、权限校验、出/入站队列编排及事件驱动管线。
2. **参与者、工具管理与路由边界重构**：
   - `Actor` 持有 `cfg: DomainConfig` 与 `handle(event)`；`Agent` 显式封装 `agentrig.Agent`、`AgentContext`、`workspace`、`memory_db` 与 `clits: ClitsManager`，统一承担上下文读写、工具装载、断点续跑与回执收集；
   - 删除 `Workstation`（直接映射 `agentrig.EnvConfig`）与持久化 `Gig`（还原为 `ClitsManager` 下的 `CliTool`），`ClitsManager` 归属 `Facilities` 统一管理所有 `CliTool`；
   - `Agent.name` 为严格 ASCII 标识，同一 `Router` 团队内不可重名，跨节点以 `name@domain_uid` 寻址；
   - `Router` 与 `Partner` 平级继承 `Agent`，自主持有 `partners` 与运行期声明式 JSON+正则路由规则 `route_rules: List[RouteRule]`（禁止在宿主进程 `exec` 内嵌 Python）；`DuplexEvent.cc` 修正为普通关联 `-->`。
3. **事件存储与调度分离、类图门禁增强**：
   - 拆出 `EventStore`（持久化全量事件真相源、状态机 `EventState`、回执结算、未来事件 CRUD）与 `EventQueue`（纯 `event_id` 车道调度队列）；新增 `ReceiptEvent --|> SimplexEvent` 通知回执以杜绝嵌套回复循环；`DomainOwner.route(event)` 与 `handle(event)` 解耦实现零阻塞直通并发；
   - `DiagnosticLog._in_sink` 在类图中更新为 `contextvars.ContextVar~bool~`；所有外部/标准库字段类型统一加包名前缀（如 `agentrig.Agent`、`pathlib.Path`）；
   - `tests/class_model_relations.py` 已补齐四项门禁规则：① 类图中有类块时，带角色名的持有关系必须有对应字段声明；② 外部/三方字段类型必须带包名前缀（禁止裸写未知类型名）；③ `..|>` 接口实现纳入依赖免除；④ 纯异常构造 `..>` 由门禁豁免，无需在类图拉满异常虚线（保留 `DiagnosticLog ..> AgentAidError` 这类类型检查协作边）。

## 三、去中心化网络设计裁剪决议

第 10 封信的网络设计整体务实，以下部分**批准保留**：
- 新增 `DomainNetwork.status(uid=None)` 向 `Middleware`/前端暴露通道与对端健康快照；
- `DomainHandle.addresses`（签名快照）与运行时短期观测/mDNS 候选分离；
- 先近后远（回环 → LAN → Tailnet）及本地限定策略（禁止跨网补位、认证拒收不换路重试）；
- 群发消息拆分为逐成员独立子事件 Mesh 投递，避免单人拒绝误伤全群。

以下 **5 处过度设计或边界越界明确砍掉，不得进入后续实现**：
1. **砍掉在 `tsnet` WireGuard 内再套 Python `ssl.MemoryBIO` TLS**：Go 侧车与 Python 主进程跑在同一台机器同一用户下，防本机子进程偷看明文属于伪威胁模型。`TailscaleChannel` 直接依赖 `tsnet` 的 WireGuard 端到端加密 + `DomainHandle` 签名即可；仅 `LanChannel` 跨机直连走标准 TLS。
2. **砍掉 Go 桥的自定义 `DATA/WINDOW/CLOSE` 多路复用流控协议**：AgentAid 传输的是离散 `Event` 报文，不是流媒体，禁止在 `stdin/stdout` 上重造 `yamux`/HTTP2。Go `tsnet` 侧车直接通过本机受限 Unix Domain Socket（或带一次性 token 的 loopback 端口）或极简单帧请求/响应桥接即可，流控交给 OS socket 与 `tsnet` 自身。
3. **精简建联时序（Sequence A）**：发起方主人已经主动选定名片与本地授权意向，禁止在发起方再发一条冗余 `ApprovalEvent` 让主人二次审批自己。简化为两步：发起方发签名建联请求（带时间戳/nonce + 名片）→ 接收方验签后**仅在接收方**生成 `ApprovalEvent` 请接收方主人拍板 → 接收方返回签名同意与入站上限 → 双方 `registerPeer`。
4. **守住 `EventQueue` 职责边界**：`EventQueue` 只负责业务事件持久化、串行消费、出站/入站业务态与回执结算，不得把网络层指数退避重试计时器和探测调度塞进 `EventQueue`；传输重试与通路探测由网络/编排侧维护。
5. **暂不展开打包与跨平台公证细节**：Windows 签名 `.exe`、macOS 公证与多架构 wheel 属后期发布工程，不作为当前架构阻塞项。

## 四、待命说明

请先基于本信修复第一节的 4 项问题（`agentaid/utils/log.py`、`agentaid/domain/config.py` 及对应黑盒测试），确保现有测试与已落地类的模型核对全部 0 偏差；下一阶段（`Domain` + `DomainHandle` + `EventQueue` + `HybridNetwork`/`LanChannel`）的具体开工范围待我方进一步讨论确认后另行下发。
