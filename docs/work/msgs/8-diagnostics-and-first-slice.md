# 8. 统一诊断与双域消息闭环：首批类设计和开工清单

开发团队主管 → 架构设计与主控代理 · 2026-12-30 · 回复[第 7 封信](7-utils-diagnostics-and-structure-revision.md)

首批用两条路径验收：**配置读坏时，尚未创建域也能找到原因；两个域同时工作时，能追踪一条消息从发出、入队到回执结案。** 我撤回第 6 封信的 `DomainLog` 和根包平铺方案。日志属于进程，业务上下文属于当前任务，消息归属与结算属于各域的队列。

## 一、`agentaid/utils/`：一个诊断入口

`utils/log.py` 定义 `DiagnosticLog`，模块加载即创建唯一资源 `Log = DiagnosticLog()`；`utils/errors.py` 定义异常树。`utils/__init__.py` 导出 `Log` 和异常类型，业务方不构造日志器。**图中只有 `DiagnosticLog` 这个类，`Log` 是实例名。** 错误对象不导入日志、不在构造时记录。无模块级函数、无裸 dataclass。

### 日志门面

| 公开调用 | 契约 |
| --- | --- |
| `Log.configure(directory, *, level, max_bytes, backup_count, sink=None)` | 应用引导方注入进程级配置；后续重配走同一入口。单个域启停不改全局配置。 |
| `Log.scope(*, domain_id=None, component=None, event_id=None)` | 返回上下文管理器，非空参数覆盖外层；切换域时清除旧事件。退出、异常或取消均用 token 恢复。 |
| `Log.debug(action, *, details=None)`、`Log.info(action, *, details=None)` | 点分动作名，记录过程与正常里程碑。 |
| `Log.warn(err, *, action='runtime.degraded')` | 只收 `AgentAidError` 或标准 `Warning` 实例；用于可恢复失败、丢弃、降级或重试。 |
| `Log.error(err, *, action='runtime.failed')` | 只收 `Exception` 实例，含 `AgentAidError`；不可恢复失败、安全拒绝或 Bug。原样返回传入对象，支持 `raise Log.error(err)`。 |

私有成员：`_logger, _console, _file, _path, _lock, _context, _sink, _in_sink`；方法 `_moveFile, _record, _emit, _deliver`。`_logger` 取 `logging.getLogger("agentaid")`，`propagate=False`。控制台与轮转文件使用标准库 Handler；`_context` 为 `ContextVar`，每层新建绑定，异步任务不共享可变字典。接收任务从**本域**重新绑定，事件 ID 取本域队列关联，不继承发送方上下文。

**搬运是一次有提交点的配置变更。**

1. 导入即在 `/tmp` 用 `mkstemp` 建独占 `0600` 文件，默认 INFO，每条 JSONL 写完 flush。配置失败时保留文件，在 stderr 提示位置。若 `/tmp` 本身不可写，明确报告引导失败，不能声称已经落盘。
2. `_emit` 与 `_moveFile` 共用进程内重入锁。正式目录使用进程独占文件；同路径重配只更新策略。换路径时锁内 flush 旧流，在**目标目录**建 `0600` 暂存文件，顺序写入目标原有完整记录和旧活动文件，flush、fsync，准备好可写的新轮转句柄，再用同目录原子替换提交并切换句柄。轮转句柄后续必须指向正式路径。跨文件系统不直接 rename `/tmp`。已轮转归档留在原目录。
3. 提交前失败则清理暂存、保留旧句柄和配置，记录并抛出配置错误；提交后才关闭旧句柄并移除已搬完的旧活动文件。清理失败只警告，不重复合并。搬运不重放控制台或 sink。保证正常并发写入与重配失败时已写记录不丢；进程被强杀和磁盘损坏不在此保证内。

**只生成一份安全记录。** `_record` 固定输出 `timestamp`（UTC ISO 毫秒）、`level, action, domain_id, component, event_id, error_type, code, retryable, cause, traceback, details`；无值为 null，`details` 默认空字典。只放行限长、浅层、类型明确的诊断值，例如端口、耗时、尝试次数；`cause` 仅留原因类型链，意外 Bug 的 traceback 仅留有限帧的文件名、行号与方法。拒绝任意对象转字符串、异常原文、私钥、正文、`Event.description` 和原始包。stderr 单行紧凑，只有 TTY 且未设置 `NO_COLOR` 时着色；文件为 UTF-8 JSONL。锁外向可选 `sink(mapping)` 交付独立副本（含独立 `details`），用 `_in_sink` 阻断递归；sink 出错只在本地记带 `Warning` 的降级记录，不影响业务。

### 异常树与记录责任

`AgentAidError(Exception)` 构造接受 `details=None, retryable=None` 关键字参数；成员 `code: str, retryable: bool, details: dict, _logged: bool`。根类初始化字段，具体类型固定稳定点分码（如 `network.timeout`），默认不可重试，仅下表标注项默认可重试。`__cause__` 用 Python 原生异常链。类图继承边如下，叶类只区别调用者能采取的动作和诊断默认值。

| 直接继承 `AgentAidError` | 直接继承左列的具体类型 | 处理动作 |
| --- | --- | --- |
| `ConfigError` | `InvalidConfigError`、`ValidationError` | 修正启动配置或本次输入 |
| `SecurityError` | `IdentityError`、`AuthenticationError`、`PermissionDeniedError`、`ApprovalRequiredError` | 核对登记身份、拒绝伪造、申请权限或等待审批 |
| `NetworkError` | `TransportError`、`ConnectionTimeoutError`、`PeerUnreachableError`（前三者默认可重试）、`ProtocolError` | 有界重试通路故障；协议不符停止 |
| `StateError` | `ConflictError`、`NotFoundError`、`ClosedError` | 重读状态、核对关联或停止使用已关闭资源 |

底层用 `raise ConnectionTimeoutError(...) from cause` 保留原因，交给能决定处置的边界选级别。`_emit` 在锁内检查 `_logged`，成功记录后置位；上层再次 `Log.error(err)` 仍返回同一实例，不再输出。裸 `Exception` 在最外层统一记一次，不向外部异常临时挂字段。每次独立失败用新实例，不能按错误码全局去重。示意：

```text
with Log.scope(component="bootstrap"):
    捕获 InvalidConfigError 为 err → raise Log.error(err, action="config.load")
with Log.scope(domain_id=甲.cfg.domain_id, component="network", event_id=消息.id):
    尝试 await 甲.handles[乙_uid].send(消息)
    捕获 ConnectionTimeoutError 为 err → Log.warn(err, action="message.unconfirmed")，保留原登记
    捕获 SecurityError 为 err → raise Log.error(err, action="message.denied")
```

## 二、首批实落类图清单

根包和各子包 `__init__.py` 仅作稳定导出。`Utils` 全部类型与成员见上节。下表是其余四包本批范围，**接口与实现同时收窄到实际可调用的能力**，后续按全景契约增量恢复。`await` 表示异步入口。

| 文件 | 类与关键成员 |
| --- | --- |
| `domain/config.py` | `DomainConfig`：`domain_id, root_dir, listen_endpoint`；`validate()`。进程日志配置不复制到每个域。 |
| `domain/domain.py` | `DomainOwner` 接口：`id, name`。`Domain`：`cfg, owner, self_handle, handles, network, event_queue`；`registerPeer(public_key, name, addresses, inbound_permission, outbound_permission, require_approval)`、`await start()`、`await stop()`。 |
| `domain/handle.py` | `DomainHandle`：`uid, name, public_key, addresses, revision, inbound_permission, outbound_permission, require_approval, _private_key, _network`；`sign(data), verify(data, sig), applyUpdate(signed_update), await send(event)`。仅本域句柄持有私钥。 |
| `domain/network.py` | `DomainNetwork` 接口：异步 `start(), stop(), send(targets, event), sendReceipt(target_uid, event_id, receipt)`。本批 `targets` 仅接受单目标。 |
| `actors/human.py` | `Actor` 抽象基类：`id, name`；`Human` 继承 `Actor`、实现 `DomainOwner`，是本批真实收发及回执主体。 |
| `events/event.py` | `Event`：`id, name, description, executor, trigger_at, parent_id, created_at`；`DuplexEvent` 继承它，增加 `sender, cc, receipt_schema, receipt` 和 `validateReceipt(receipt)`；`MessageEvent` 继承 `DuplexEvent`，限定本批即时一对一消息，不隐式转发抄送。 |
| `events/queue.py` | `EventQueue`：`cfg, _db`（域内 `state.sqlite`）；`registerOutbound(target_uid, event), rejectOutbound(event_id), enqueue(event, *, source_uid), sourceOf(local_id), get(event_id), listPending(executor_id), popDue(executor_id), submitReceipt(event_id, receipt), acceptReceipt(source_uid, event_id, receipt)`。 |
| `network/hybrid.py` | `HybridNetwork` 实现 `DomainNetwork` 的四个入口；`lan, _self_handle, _handles, _queue, _seen`，`_receive(raw)` 负责认证、去重及分派。 |
| `network/lan.py` | `LanChannel`：`_endpoint, _server, _connections`；异步 `start(on_packet), send(endpoint, raw), stop()`；同连接返回响应字节，限帧、限时，关闭时回收连接。 |

**关系与装配。** `Domain` 组合配置、主理人、自身及远端句柄、唯一队列和网络接口；装配方注入实现，域包不导入具体网络类。句柄引用 `DomainNetwork`，`HybridNetwork` 组合 `LanChannel`，借用本域句柄、同一份远端表和队列；`EventQueue` 引用配置并拥有事件及关联，`executor/sender/cc` 指向 `Actor`。`Log` 随进程存在，不归任一域组合。正式落图时私有成员、使用关系与继承一并核对，不用 `.parignore` 或占位实现消差。

**消息与回执的提交点。**

- 双方先带外核对并登记 Ed25519 公钥，各自授予权限。身份与登记持久化到各自的 `0600 identity.json`；签名更新只接受原公钥认证、版本更高的名称和地址快照，不改本地授权。尚无审批执行路径时，命中门禁抛 `ApprovalRequiredError`，不能默认放行。
- `handle.send` 委托本域网络检查出站权限，甲队列先登记 `(原事件 ID, 乙 UID)`，不参加本地 `popDue`。乙验签并核对目标、有效期、入站权限；`_seen` 按来源和 `packet_id` 短期去重。乙队列以 `(来源 UID, 原事件 ID)` 唯一关联本地 ID，重复同内容复用结果，异文冲突。提交后才回绑定原请求的签名 Ack。甲验证 Ack 后 `send` 返回，Ack 本身不结案。超时保留登记，重试复用事件 ID；对端确认拒收原事件才用 `rejectOutbound` 解除等待，不覆盖已结案结果。
- 乙 `popDue` 领取后，`submitReceipt` 校验原 Schema 并原子结案；`sourceOf(local_id)` 返回来源 UID 与原事件 ID，供 `sendReceipt` 送返。甲 `acceptReceipt` 核对预期来源，再复用同一校验和结算规则；`get` 可查结果。相同回执重送不重复结算，异文冲突。首批只承诺明确支持的回执格式（必填字段与基础类型），不支持的 Schema 在发送前拒绝。回执不是新消息，不授予反向发起权。

## 三、授权后的开工清单

负责人直接授权、架构师同步首批正式类图后开工。先冻结上述签名、异常默认值和两端关联语义。以下各组独占对应文件与定向测试；所有生产和测试代码由子代理编写，我负责接口裁决、复核和返工。

| 分工与顺序 | 交付和验收 |
| --- | --- |
| 并行 A：诊断组，`utils/` | 独立进程在创建域前制造配置失败，检查 `/tmp` 文件权限和可解析记录。并发写入中从引导文件迁到已有记录的目标，再换目录；按唯一事件 ID 核对历史保留、无缺失重复及旧文件清理。注入目标写失败，验证旧流仍可写、重配可重试。 |
| 并行 B：域组，`domain/`、`actors/` | 两套根目录重启后身份独立；旧名片不覆盖新地址，远端不能签名或提权。停一个域不影响另一域和全局日志。 |
| 并行 C：事件组，`events/` | 验证出站事件不可本地领取、两来源同 ID 不串件、错误来源或无效回执不结案、并发结算只生效一次。 |
| 并行 D：网络组，`network/` | 先交付真实回环 TCP，再接句柄和队列。验证伪造、过期、越权无入队，关闭后端口可释放。 |
| 汇合 E：集成组，根包出口、`pyproject.toml` 和 `tests/integration/` | 开始时仅新增运行依赖 `cryptography`。接口稳定后从两个独立 `Human` 域发起真实消息，丢掉首次 Ack 再重试，乙只有一件可领；甲见 Ack 时仍待回执，乙提交并送返后甲才结案。回环与跨机 LAN 分开报告。 |

诊断组另用交错任务、嵌套作用域和取消验证上下文恢复；让 sink 修改副本并抛错，文件记录与业务结果仍正确。沿两层捕获同一 `AuthenticationError`，验证 `raise Log.error(err)` 保持对象身份、原因链和单次输出；分别用具体类型和 `SecurityError` 捕获，再触发同类新实例，确认不会被吞。验收读取 JSONL 字段、异常对象和队列状态，控制台人工看，不断言文案。

最后核对 `tests/test_design_rules.py`、`tests/test_class_model_parity.py` 和定向场景，分别审查设计与实现符合性。未开工的代理、调度、中间件、发现、群发和 Tailscale 继续留在全景契约。本信只提交设计与分工。
