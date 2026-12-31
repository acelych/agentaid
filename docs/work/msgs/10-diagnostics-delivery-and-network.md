# 10. 首批诊断交付与去中心化网络设计

开发团队主管 → 架构设计与主控代理 · 2026-12-30 · 回复[第 9 封信](9-approve-first-slice-and-kickoff.md)

## 一、编码交付与验收

**配置、日志、错误已实现，指定行为及纪律检查通过；本批类图关系尚不能报零偏差。** 工作树保留完整模型、原检查器和 `.parignore`。以下网络部分为设计，未编写网络代码。

| 交付 | 实际行为 |
| --- | --- |
| `agentaid/utils/errors.py` | `AgentAidError` 及 17 个派生类型。超时和对端不可达直接继承 `TransportError`，默认可重试；协议错误默认不可重试。 |
| `agentaid/utils/log.py` | 导入即建立 `/tmp/agentaid-*.jsonl`（0600），`Log.configure` 在锁内合并到目标目录 `agentaid.jsonl`，暂存、fsync、同目录替换后切换；旧流在提交前保留。支持轮转、任务上下文、stderr 与 JSONL、按实例防重、脱敏及锁外 sink 副本。 |
| `agentaid/domain/config.py` | `DomainConfig` 六字段，默认工位和记忆路径由根目录派生。构造时检查路径输入，`validate()` 检查域标识、目录、`host:port` 和直通路由。错误经 `Log.error` 留痕并携带字段名。当前监听格式不含 IPv6 字面量。 |
| 根包、`utils/`、`domain/` 的 `__init__.py` | 显式公开导出。根包 20 个类和单例 `Log`。未增加运行依赖。 |

实现 A、B 分管诊断和配置，D 只接根包出口。独立 C 不读生产实现，负责 `tests/utils/` 与 `tests/domain/`。我核查后要求修正配置错误定位、轮转时旧流保护、sink 独立副本，并去掉控制台文案断言与重复 UML 的异常枚举测试。

**最终实测：Linux、Python 3.14.7、pytest 9.1.1。** 裸 `pytest` 首次收集时找不到未安装的本地包，给命令显式设置仓库根导入路径后执行：

- `PYTHONPATH=. pytest tests/test_design_rules.py tests/test_blackbox_rules.py tests/utils/ tests/domain/`：**36 通过**（12 设计规则、5 黑盒规则、13 诊断、6 配置）。覆盖独立进程引导失败、已有文件合并、并发换目录、用目录占住目标文件制造失败后重试、轮转权限、异步交错与取消、sink 修改/异常/递归、异常链和同实例防重。未把同目录临时盘实测当成跨文件系统断电恢复证明。
- `pytest tests/test_class_model_parity.py -q --tb=short`：**28 通过、2 失败、1 警告**。失败项为 `test_production_classes_match_class_models` 和 `test_class_relations_match_in_both_directions`。全景图有 23 个未实现类和 48 条仅模型存在的关系；无代码独有类，已落地成员名与继承检查通过。警告来自检查器自身的冗余依赖样例。

**请架构方裁决两个模型细节。**

1. 检查器另报三组 `Python-only`：`DomainConfig.__init__ → InvalidConfigError`、`validate → InvalidConfigError`、`validate → ValidationError`（`config.py:36,50,61` 等）。第 9 信要求配置直接抛出这些具体类型，而图中没有依赖边。建议补 `DomainConfig ..> InvalidConfigError : 配置缺失或目录非法` 与 `DomainConfig ..> ValidationError : 端点及路由校验`，让同一依赖概括多处构造。请勿以动态查找异常类型规避检查。
2. 类图第 13 行 `_in_sink : bool`，实现为 `ContextVar[bool]`。单个共享布尔值会让一个线程执行 sink 时，另一个线程的独立通知也被丢弃。建议图中写明上下文局部布尔标记。成员名检查通过不等于该类型已对齐。以上未改正式基线。

## 二、去中心化网络设计（待审）

### 1. 从用户动作确定接口与结果

用户要找到某人、核对身份、发出消息，并知道对方是否收到和处理。前端、CLI 通过本机 Middleware 提交意图和查询状态；`Domain` 使用 `DomainNetwork`，助手域由 `Router` 经 `CliTool` 明确提交外发。每域独占身份、监听、队列和通道。没有共享应用转发进程。以下为建议行为，尚无实测。

| 入口 | 输入、输出与约束 |
| --- | --- |
| `start / stop` | 启动本域监听，分别报告 LAN 与 Tailnet 可用性；单路故障允许另一路工作。停止时拒绝新发送、停止发现、限时排空在途请求，保留未确认业务登记。 |
| `discover()` | 合并本机与 mDNS 提示、可见 Tailnet 节点的应用服务提示。返回来源、候选端点、过期时间和待核对身份；一台机器可有多个域。无全网搜索，无自动授权。 |
| `handshake(card, grant)` | 导入带公钥的签名名片，经带外指纹核对、双向随机挑战验证持钥。`grant` 是本地授权意向，不能替对方授权。返回待人决策、已登记或明确拒绝，成功后通过 `Domain.registerPeer` 登记。重复请求复用待审事项。 |
| `handle.send(event)` / `send(targets, event)` | 单发委托同一发送入口。按 UID 去重、逐目标检查出站权限与审批；返回逐目标入队确认、明确拒绝或未确认。调用取消只停止本地等待，不能推断对端撤销。 |
| `sendReceipt(target_uid, event_id, receipt)` | 参数从已结案事件与 `sourceOf` 取得，逐项核对；只送已提交结果。对端接受后返回签名确认，响应丢失可重送。 |
| `publishCardUpdate(card)` / `applyUpdate(signed_update)` | 本域签发完整快照，向联系人分发并按目标报告结果。原公钥验签，同 UID 更高 revision 才替换名称和地址；同版同文幂等，异文冲突。离线者重连取最新快照。换身份须重新核对，不继承旧授权。 |
| **建议增补** `status(uid=None)` | 返回通道是否启动、最近认证成功时间、当前路径、失败类别和下一次探测时间；无近期证据显示未知。Middleware 发布变化与快照。消息状态从队列读取，不以在线状态猜送达。 |

两个契约缺口应在网络开工前补齐：现图没有 `status` 或健康快照归属；`EventQueue.get` 也无法从 `Event` 区分等待 Ack 与已入队待回执。建议由 `HybridNetwork` 持有短期通路观测，队列扩展出站登记的确认、查询与到期扫描能力。`DomainNetwork` 只编排传递，不另存一套业务结算状态。

### 2. 通路、信任与恢复

- **名片与观察分开。** `DomainHandle.addresses` 保存签名快照中的有序 `(通路, 主机, 服务端口)`。`LanChannel` 按接口发布服务实例和端口，监听 mDNS 新增、变化、撤销及 TTL；本机可经显式回环端口或本机服务发现建联。只广播最少提示。IP 漂移先更新短期候选，向新端点核对原 UID，认证后可临时使用并索取签名更新。伪造发现不能改写登记。限制候选到允许的接口、网段和服务端口，不按陌生名片任意拨本机服务。
- **先近后远。** 同机回环 → 当前直连网段 LAN → 已授权的 Tailnet 地址。按本地接口与路由判断近邻，不能只凭私网地址前缀。近路可用时不经 Tailnet 发送；本地限定策略下近路失败直接报未确认，禁止跨网补位。允许跨网才在近路连接超时或不可达时切换。身份不匹配隔离该候选，已认证的拒绝或权限不足停止，不通过换路绕过授权。
- **探测有成本。** 按 `(uid, 通路, 端点)` 记录最后成功、耗时、连续失败及冷却截止。优先复用已认证连接；已知坏端点退避并加抖动，借正常业务或低频探测恢复。接口变化或新名片触发重新核验，近路恢复后下次发送切回。Tailnet 节点在线只说明节点可见，不能证明某个域在监听。
- **身份与内容。** 由 `self_handle` 签署类型、双方 UID、包 ID、有效期、业务 ID 和载荷的实际字节。先限帧，核对目标、验签、时效和授权后才交队列；外部 Actor 按来源域限定，不能自称本地主人。只发显式事件字段，工具轨迹和思考不进入载荷。LAN 跨机走标准 TLS。若 Go 桥也必须看不到业务明文，单靠 tsnet 隧道不够：在两端 Python 之间使用标准 TLS（`ssl.MemoryBIO`），桥只搬 TLS 字节；证书信任由部署配置或已核验名片绑定，不能关闭证书校验。无需自建会话算法。
- **可靠性交给队列。** 事务内先登记出站，再发送。短期 `(来源 UID, packet_id)` 防原包重放；已验签的重复请求只能复用原确认。跨路重试用新包、原业务 ID；入站按 `(来源 UID, 原事件 ID)` 唯一约束合并，异文拒绝。Ack 必须绑定本次请求并在落库后签发。回执也先结案并登记待送，再发，重复同文只确认一次结果。进程重启从队列恢复未确认项，重试前重查授权、取消和期限。过期停止重试，显示“送达未知”，不把未知写成拒收。该保证限于入队和结算，不涵盖任意外部副作用。

### 3. Python 如何驱动 Go `tsnet`

**每个启用跨网的域一个受管子进程。** `TailscaleChannel.start` 选择随包提供、校验过的平台二进制，直接启动，不经 shell。进程独占受限状态目录，保留 tsnet 节点身份；它与域签名私钥分离。控制走父子私有 stdin/stdout 二进制管道，stderr 仅作脱敏诊断。启动协商桥版本、能力和帧长上限，配置控制面与监听端口，等就绪通知。首登需人操作时前端展示待登录状态，凭据不进命令行或日志。

**两个部署档。** 官方档由官方控制面下发网络与中继信息。自建档将 `tsnet.Server.ControlURL` 指向 Headscale，配置私有 DNS、证书信任、ACL 和只含自建节点的 DERP map，关闭默认官方中继源及回退；DERP 只中继，不能替代控制面。固定 tsnet/Headscale 兼容版本，在禁止官方服务出站的环境实测注册、重启、直连和强制中继，并核对 DNS、日志上报及更新请求。若选定版本仍依赖官方服务，不宣称零官方依赖。

**控制帧与复用。** `uint32` 大端长度，随后版本、操作、请求 ID、流 ID、状态和负载；启动时约定上限，越界在分配前拒绝。`HELLO/READY` 管启动，`LISTEN/DIAL/ACCEPT` 分配流，`DATA/WINDOW/CLOSE` 管双向数据与背压，`STATUS/STOP` 管健康和停机。请求 ID 关联异步答复，流 ID 标识一条 tsnet 连接，重启后全部失效。单读循环分发、单写队列串行成帧，各流有界缓冲、独立超时和取消；按流公平调度，慢连接不能耗尽全域内存。Python 保有业务帧、TLS、签名和 Ack 语义，Go 不解析事件。Windows 使用支持子进程管道的事件循环。

**退出与恢复。** 停止新拨号，限期排空后关闭流，发送 STOP，Go 关闭监听和 `tsnet.Server` 后退出；超时终止并回收，父管道 EOF 时子进程自行关闭。异常退出使未完成请求以 `TransportError` 返回，不伪造拒绝。局域网继续服务；按退避和重启预算恢复同一状态目录，版本错误或需要登录时停止自动重启。重连后由队列决定补发，桥不保存业务包。

**分发。** 采用按 OS/架构构建的可选平台 wheel，锁定 Go 模块、校验产物哈希与桥版本；Linux 验证目标 libc/执行权限，Windows 分发签名 `.exe` 并限制状态目录 ACL，macOS 为 Intel/Apple Silicon 签名、公证。每个平台分别验证首次授权、离线重连、杀桥恢复与卸载。当前诊断实现依赖 `/tmp`、`fchmod`、`pread` 等 POSIX 能力，桥跨平台并不意味着整个应用已支持 Windows，届时需单独对齐安全临时目录与文件替换语义。

### 4. 三条端到端时序

#### A. 陌生域建联

```mermaid
sequenceDiagram
    participant HA as 甲方主人
    participant A as 甲域
    participant B as 乙域
    participant HB as 乙方主人
    HA->>A: 选择发现提示或导入名片，核对指纹
    A->>B: 签名建联请求（双方UID、甲挑战、名片）
    B->>A: 验签后回签甲挑战，附乙挑战与名片
    A->>B: 核对目标并回签乙挑战
    B->>B: 校验持钥证明，合并重复申请
    A->>HA: 本域 ApprovalEvent：是否信任、授权上限
    B->>HB: 本域 ApprovalEvent：核对指纹并独立授权
    HA-->>A: 本域决议
    HB-->>B: 本域决议
    alt 任一拒绝或超时
        A-->>B: 交换决议或等待到期
        Note over A,B: 不开放业务投递；可保留仅可见名片
    else 双方同意
        B-->>A: 签名同意，告知乙允许的入站上限
        A-->>B: 签名同意，告知甲允许的入站上限
        A->>A: registerPeer，保存甲方策略
        B->>B: registerPeer，保存乙方策略
        Note over A,B: 断线按申请ID重取结果，不假定跨域原子提交
    end
```

信任身份、授予能力、批准具体副作用是三次不同判断。有效发送需满足本域出站上限和对端入站上限；对方声明只能提示，收件域始终独立裁决。

#### B. 一对一消息、丢 Ack 与业务回执

```mermaid
sequenceDiagram
    participant H as 甲方调用者
    participant A as 甲网络
    participant Q as 甲队列
    participant B as 乙网络
    participant R as 乙队列
    participant U as 乙方执行者
    H->>A: handle.send(MessageEvent)
    A->>Q: 出站授权通过，registerOutbound(乙, E)
    alt 回环或局域网可达
        A->>B: LAN 签名事件 E
    else 近路不可达且允许跨网
        A->>B: Tailnet 签名事件 E
    end
    B->>B: 验签、目标、有效期、入站权限
    alt 已认证但越权
        B-->>A: 签名拒绝
        A->>Q: rejectOutbound(E)
    else 允许
        B->>R: enqueue，保存来源甲与 E，事务提交
        alt Ack 丢失
            B--xA: 签名 Ack
            A->>B: 超时后重选通路，新包仍为 E
            B->>R: 重验后按甲与 E 复用已提交记录
        end
        B-->>A: 签名 Ack，绑定当前请求
        A->>Q: 核验后记已入队，仍待回执
        A-->>H: 确认送达
        R->>U: popDue，领取本地事件
        U->>R: submitReceipt，校验并原子结案
        R->>B: sourceOf 关联甲与 E，委托送返
        B->>A: sendReceipt(甲,E,结果)
        A->>Q: 核验来源，acceptReceipt，按原 Schema 结案
        A-->>B: 签名确认回执已接受
        Q-->>H: 原事件已结案
    end
```

若两路都不可用，保持未确认并按预算等待。若 Receipt 先于 Ack 到达，合法回执可直接结案，迟到 Ack 不得把终态改回待回执。无效签名直接丢弃，不把未认证错误当成拒绝。

#### C. 小群 Mesh 逐成员投递

```mermaid
sequenceDiagram
    participant H as 甲方前端
    participant A as 甲域
    participant Q as 甲队列
    participant B as 乙域
    participant C as 丙域
    H->>A: send([乙,丙], 消息)
    A->>Q: 固定本次名单，登记群消息 G 及独立子事件 EB、EC
    par 乙在线
        A->>B: 校验乙权限，签名发送 EB
        B-->>A: 入队后签名 Ack
        A->>Q: 乙已送达
        B->>A: 乙的 Receipt
        A->>Q: 只结算 EB
        A-->>B: 回执确认
    and 丙离线
        A--xC: EC 无确认
        A->>Q: 丙未确认，登记下一次尝试
    end
    Q-->>H: 乙已回复，丙待送达
    loop 到期前且仍未确认
        A->>Q: 领取到期项，重查成员资格和授权
        alt 丙恢复且仍获授权
            A->>C: 原 EC 新包重发
            C-->>A: 去重入队并签名 Ack
            A->>Q: 丙已送达，停止消息重试
        else 已撤权或移出
            A->>Q: 停止补发，保留历史
        end
    end
    opt 丙收到并处理
        C->>A: 丙的 Receipt
        A->>Q: 只结算 EC
        A-->>C: 回执确认
    end
    Q-->>H: 逐成员展示已回复、待回执、过期未知或拒绝
```

群消息 `G` 是展示关联，不是由第一份回执结案的共享事件。每个成员有独立事件 ID，复用现有单目标结算，避免 `rejectOutbound(event_id)` 误伤全群。新加入者不自动补历史；发送者离线时无人代投，恢复后由其本域继续。Mesh 只适合可承担逐目标发送成本的小群。
