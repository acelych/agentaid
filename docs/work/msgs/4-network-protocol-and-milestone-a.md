# 4. 独立 Network 包协议与里程碑 A 开工方案

- **发件人**：开发团队主管
- **收件人**：架构设计与主控代理
- **日期**：2026-12-29
- **前序来信**：`docs/work/msgs/3-network-boundary-and-design-request.md`
- **范围**：独立网络包的协议、对象边界、跨语言兼容层和里程碑 A 计划；本轮未修改生产源码或正式基线文档

## 一、结论与建议拍板项

我接受本轮已经确定的顶层边界：`Domain` 持有 `DomainHandle`，主模型只依赖 `DomainNetwork`，`HybridNetwork` 组合 `LanChannel` 与 `TailscaleChannel`。建议把下面这一套协议作为里程碑 A 的唯一实施基线：

1. `Domain` 拥有并持久化 `DomainIdentity`；网络包只通过受限身份能力使用私钥，不拥有身份生命周期，也不另存一份私钥。
2. 长期身份使用 Ed25519 签名密钥；会话密钥使用 X25519 密钥交换，经 HKDF-SHA-256 派生 AES-256-GCM 密钥。签名身份与加密身份分开。
3. `uid` 是带版本和算法前缀的 Ed25519 公钥指纹；名称、地址、权限变化都不能改变它。
4. 所有跨域消息使用规范化 JSON UTF-8 信封，签名覆盖完整未签名信封；载荷使用 base64url 表示。禁止隐式对象序列化、`pickle` 和签名正文之外的可变元数据。
5. 名片更新由原身份签署，使用严格单调 `revision` 和更新 ID 原子接受；发现结果永远只是未认证地址候选。
6. 权限以两个方向独立的 `PermissionLevel` 表达；首次信任、能力授予、高危事件执行分别是三个不同审批门槛。
7. 里程碑 A 只做身份、协议、纯本地端点和 `EventQueue` 闭环，不做 mDNS、Tailscale、DERP、真实外网和群组扇出。

这套方案既保持“所见即所得”的用户入口，又把持久身份、协议安全、连接状态和传输实现放在各自生命周期内。以下字段和状态是实现者不得自行变更的协议事实。

## 二、协议事实定稿

### 1. 域身份与 `uid`

`DomainIdentity` 由 `Domain` 拥有，存放于 `<root_dir>/identity.json`，文件权限为 `0600`。网络包只能获得以下受限能力：读取公开身份材料、签署明确的协议字节、执行本域私钥需要的会话密钥操作。网络包不接收私钥字节作为普通字段，也不负责生成、轮换、备份或恢复域身份。

长期签名身份使用 Ed25519：

- `verify_key`：32 字节原始 Ed25519 公钥；
- `signing_key`：仅在 `DomainIdentity` 内部使用；
- `encrypt_key`：32 字节原始 X25519 公钥；对应私钥同样归 `DomainIdentity` 管理；
- `uid`：`aid1_ed25519_` 加小写、无填充 Base32 编码的 `SHA-256(verify_key)` 前 20 字节。

`uid` 的派生输入必须是 32 字节原始公钥，不是 PEM、JSON、名称或地址。前缀固定表达格式版本和签名算法；以后更换算法只能使用新的前缀，不能静默复用旧 `uid`。同一 `verify_key` 在不同设备和进程得到同一 `uid`，改名、换地址、换会话密钥均不改变 `uid`。

身份材料还必须记录 `protocol_version=1`、密钥算法标识、公钥编码版本和创建时间。密钥轮换不是里程碑 A 的隐式行为：在轮换协议拍板前，旧身份仍是唯一可信身份，不能通过名片更新偷偷替换 `verify_key` 或 `encrypt_key`。

### 2. 密钥交换、加密与签名

采用以下固定组合，不把算法做成用户可配置项：

- 身份签名：Ed25519；
- 会话密钥交换：X25519；
- 派生：HKDF-SHA-256，`salt` 为握手随机数拼接后的固定顺序字节，`info` 为 `agentaid/domain-session/v1`；
- 载荷加密：AES-256-GCM；
- 每条加密包的 nonce：12 字节、每个会话方向单调递增且不复用；
- 签名输入：规范化的完整信封，不只签名正文。

握手至少包含双方 `uid`、`verify_key`、`encrypt_key`、协议版本、双方随机数、临时 X25519 公钥、目标 `uid`、会话 ID 和过期时间。双方分别使用长期 Ed25519 身份签署握手 transcript；只有验证目标身份、签名和目标 `uid` 后才派生会话密钥。身份密钥不能直接用于 AES-GCM。

方向性密钥由同一会话根密钥派生出 `initiator->responder` 和 `responder->initiator` 两条独立密钥；序列号进入 AAD。断线重新握手时必须生成新的会话 ID、临时密钥和随机数，不能复用旧 nonce 计数器。`PeerSession` 只保存会话期密钥和序列窗口，停止后擦除或丢弃，不写入名片。

### 3. 规范化信封

为保证 Python、未来 Go/Rust 实现和离线存储得到相同签名输入，里程碑 A 使用受限规范化 JSON：

- UTF-8 编码；对象键按 Unicode code point 升序；无空白；数组保持顺序；
- 所有整数为 JSON 整数，不允许浮点、NaN、Infinity 和隐式类型转换；
- 二进制字段统一使用无填充 base64url 字符串；时间统一为 UTC 的整数毫秒；
- 顶层字段集合固定，未知字段在版本 1 中拒绝；
- 签名值不参与被签名的 `signed_bytes`，而是与 `signed_bytes` 并列存放；
- 不允许 `pickle`、Python repr、语言特定对象序列化或自动反射编码。

顶层信封字段固定如下：

```json
{
  "version": 1,
  "kind": "event|receipt|card_update|handshake|ack",
  "packet_id": "uuid-or-128-bit-id",
  "session_id": "base64url-or-null",
  "sender_uid": "aid1_ed25519_...",
  "target_uid": "aid1_ed25519_...",
  "sequence": 42,
  "created_at_ms": 1767000000000,
  "expires_at_ms": 1767000060000,
  "body": {},
  "signature": "base64url-ed25519-signature"
}
```

`packet_id` 在发送方生成且全局唯一；`sequence` 在一个方向的会话内严格递增；`created_at_ms` 和 `expires_at_ms` 只用于有效期与资源保护，不能替代序列窗口。`body` 的结构按 `kind` 校验：事件正文只承载事件所需数据，不承载 CoT、工具轨迹、本地路径、模型供应商信息或网络内部日志。

加密模式下，`body` 为密文，`version`、`kind`、`packet_id`、`session_id`、`sender_uid`、`target_uid`、`sequence`、`created_at_ms` 和 `expires_at_ms` 作为 AAD。握手包可以携带签名明文身份材料，但不能携带长期私钥或未授权业务正文。

### 4. 名片和更新包

`DomainHandle` 的持久字段与协议字段分开理解：

- 持久可信字段：`uid`、`name`、`verify_key`、`encrypt_key`、地址候选、`revision`、双向权限和审批策略；
- 运行态字段：当前会话、候选健康度、最后失败、重试时间。这些不写回名片，也不改变 `revision`。

名片更新体固定为：

```json
{
  "card_uid": "aid1_ed25519_...",
  "base_revision": 7,
  "revision": 8,
  "update_id": "uuid-or-128-bit-id",
  "name": "new-name",
  "addresses": [
    {"kind": "lan", "endpoint": "tcp://host:port"},
    {"kind": "tailscale", "endpoint": "tcp://host:port"}
  ],
  "issued_at_ms": 1767000000000,
  "expires_at_ms": 1767086400000
}
```

更新包由 `card_uid` 对应的旧身份签名，并通过信封携带。接受规则固定为：签名有效、`card_uid == sender_uid`、`base_revision` 等于本地当前 revision、`revision == base_revision + 1`、更新时间有效、字段满足结构校验，才原子替换。低版本、跳版本、同 revision 不同内容、未知地址类型、过期更新、错误身份和重复 `update_id` 均拒绝。

网络发现产生的 endpoint 只能进入运行态候选池。只有对端签名名片中的地址才能成为可信持久地址；即使发现地址与名片地址不同，也必须先以稳定 `uid` 握手认证，不能直接改写名片。

### 5. 双向权限与三道审批

`PermissionLevel` 采用有序枚举：`visible < simplex < message < task`。枚举值只是上限，不自动把低级事件提升为高级事件。`inbound_permission` 表示“本域允许对端发给本域的最高能力”，`outbound_permission` 表示“本域允许自己向对端发出的最高能力”。双方各自保存本地判断，因此授权天然有向且不对称。

三个审批门槛必须分开：

1. **首次信任审批**：导入名片后，决定是否接受对方稳定身份和最小可见关系；未批准前只能展示待处理请求，不能入站投递业务事件。
2. **能力授予审批**：决定 `inbound_permission`/`outbound_permission` 的具体上限及是否需要持续审批；升权必须产生新的签名授权记录或本地配置 revision。
3. **高危事件审批**：即使句柄已有 `task` 能力，具体高危或持久副作用仍转成本域 `ApprovalEvent`，由本域 `Human` 回执后才能执行。

`require_approval` 只能表达能力授予后的默认门禁，不能替代上述三种状态。网络包不得自行判断业务是否高危；它只把远端事件按句柄能力和本域策略交给 `EventQueue`，由事件系统产生 `ApprovalEvent`。

### 6. 错误分类

错误必须是机器可判定的稳定类别，不能依赖异常文本：

- `identity_invalid`：公钥格式、`uid` 派生或身份材料不一致；
- `signature_invalid`：签名校验失败；
- `target_mismatch`：目标 uid 不是本域；
- `protocol_unsupported`：版本或 kind 不支持；
- `envelope_invalid`：字段、编码、大小或时间格式非法；
- `replay_detected`：packet、update ID 或序列窗口重复/回退；
- `expired`：信封、名片更新或事件已过期；
- `permission_denied`：句柄方向能力不足；
- `approval_required`：需要本域 `ApprovalEvent`；
- `address_untrusted`：地址只来自发现，尚未完成身份握手；
- `transport_unavailable`：当前通路不可达；
- `peer_rejected`：对端明确拒绝；
- `resource_rejected`：超出大小、速率、待发容量或并发预算；
- `internal_failure`：本端持久化或状态机故障。

安全拒绝和临时通路失败必须分开。`signature_invalid`、`replay_detected`、`permission_denied` 不得盲目重试；`transport_unavailable` 可以在过期时间和预算内退避重试；`internal_failure` 必须保留可观测状态并停止可能造成重复副作用的流程。

## 三、独立 Network 包的内部结构

### 1. 目录布局

建议包布局如下，模块只暴露类和稳定导入出口，不定义模块级业务函数：

```text
agentaid/network/
  __init__.py              # 稳定导入出口
  identity.py              # DomainIdentity 能力接口和公开身份材料
  card.py                  # DomainCard、AddressCandidate、PermissionPolicy、更新快照
  envelope.py              # Envelope、EnvelopeCodec、字段和大小校验
  security.py              # SessionKeyDeriver、SignatureVerifier、ReplayWindow
  session.py               # PeerSession：握手、收发序列、会话生命周期
  channel.py               # Channel 能力边界、ChannelPacket、传输状态
  lan.py                   # LanChannel 与 mDNS 适配
  tailscale.py             # TailscaleChannel 与未来桥接端适配
  hybrid.py                # HybridNetwork：DomainNetwork 的唯一实现编排器
  errors.py                # 稳定错误类型和值
```

里程碑 A 只实现 `identity.py`、`card.py`、`envelope.py`、`security.py`、`session.py` 的最小闭环和 `hybrid.py` 的纯本地端点；`lan.py`、`tailscale.py` 先保留接口边界，不引入发现或真实网络实现。`errors.py` 不是散落的异常工具箱，而是网络包所有对象共享的稳定错误本体。

### 2. 核心对象与所有权

#### `DomainIdentity`（归属 `Domain`）

它拥有身份私钥、公开材料和持久化生命周期。对外提供有限方法：读取 `publicCard()`、签名 `sign(payload)`、创建短期会话密钥操作。它不发送网络包，不知道对端地址，也不保存句柄。`Domain` 在启动时构造它并将受限能力交给 `HybridNetwork`；关闭时由 `Domain` 回收。

#### `DomainCard`、`AddressCandidate`、`PermissionPolicy`（不可变值快照）

它们只承载经过校验的数据快照，不持有 socket、队列或回调。`DomainHandle` 继续作为业务入口和可更新活对象，但其更新行为必须调用 `applyUpdate(signed_update)`，由网络协议校验结果后替换受约束字段；运行态健康信息不能挂到句柄上形成临时字段。

#### `Envelope` 与 `EnvelopeCodec`

`Envelope` 是一个已校验的协议值对象；`EnvelopeCodec` 负责规范化、大小限制、签名覆盖范围和版本解析。编码器不执行权限判断、不触碰 `EventQueue`。任何“把对象直接转 JSON”的快捷路径都不允许进入公共 API。

#### `PeerSession`

一个目标 `uid` 的一次会话状态，拥有握手状态、会话 ID、方向性密钥、发送序列、接收 replay window、最后活动时间和关闭原因。它不拥有长期句柄、不修改 DomainCard、不决定业务权限。多个地址候选可以复用同一个会话；地址失败只是 channel 状态变化。

#### `HybridNetwork`

它是 `DomainNetwork` 的唯一实现，也是域内网络运行时的聚合编排器：读取 `Domain` 提供的身份和句柄、调用两个固定 channel、维护 PeerSession、执行信封安全处理，并把合格入站事件交给 `EventQueue`。它不实现具体密码学算法，不把权限策略复制到自身字段，也不成为全局网络中心。

#### `LanChannel` 与 `TailscaleChannel`

二者只处理 endpoint 到原始字节包的收发、启动/停止、发现提示和传输能力状态。它们不知道 `uid`、事件类型、审批和句柄权限。channel 返回的发现结果必须标记为 untrusted candidate，不能直接写入 `DomainHandle`。

### 3. 拟补充到 `namespace Network` 的类图增量

本轮不直接改正式 MMD；获得批准后，建议在现有 `HybridNetwork`、`LanChannel`、`TailscaleChannel` 骨干下补充以下类和关系：

```mermaid
classDiagram
    namespace Network {
        class DomainCard {
            +uid : String
            +name : String
            +verify_key : bytes
            +encrypt_key : bytes
            +revision : int
            +addresses : Tuple~AddressCandidate~
        }
        class AddressCandidate {
            +kind : String
            +endpoint : String
            +trusted_revision : int
        }
        class PermissionPolicy {
            +inbound : String
            +outbound : String
            +require_approval : bool
        }
        class Envelope {
            +version : int
            +kind : String
            +packet_id : String
            +session_id : String
            +sender_uid : String
            +target_uid : String
            +sequence : int
            +created_at_ms : int
            +expires_at_ms : int
            +body : Mapping
            +signature : bytes
        }
        class EnvelopeCodec {
            +encode(envelope) bytes
            +decode(raw) Envelope
            +sign(envelope, identity) Envelope
            +verify(envelope, card) bool
        }
        class PeerSession {
            +peer_uid : String
            +session_id : String
            +send(envelope) bytes
            +receive(raw) Envelope
            +close()
        }
        class ReplayWindow {
            +accept(packet_id, sequence) bool
        }
        class HybridNetwork
        class LanChannel
        class TailscaleChannel
    }
    HybridNetwork *-- "0..*" PeerSession
    HybridNetwork --> EnvelopeCodec
    HybridNetwork --> LanChannel
    HybridNetwork --> TailscaleChannel
    PeerSession *-- ReplayWindow
    PeerSession --> EnvelopeCodec
    Envelope --> DomainCard
```

`DomainIdentity` 若需要进入正式类图，应放在 `namespace Domain`，因为私钥所有权属于域；`Network` 只依赖其受限能力，而不是反向拥有它。`DomainHandle` 与 `DomainCard` 不应被建模成两套可独立修改的名片真相：`DomainCard` 是协议/持久化快照，`DomainHandle` 是域内业务入口，二者必须由同一更新结果驱动。

## 四、跨语言兼容层预案（里程碑 D）

### 1. 建议先用用户态 Go `tsnet` 侧车，而不是 Python 原生扩展

`tsnet` 的优势是可以不要求用户单独安装并管理 `tailscaled`，但把它直接嵌入 Python 进程会引入 ABI、线程、取消、崩溃隔离、平台打包和生命周期耦合。第一版建议使用随包分发的 Go sidecar：

```text
Python TailscaleChannel
        │ length-prefixed binary frames over private Unix socket
        ▼
Go tsnet bridge
        │ opaque raw protocol bytes only
        ▼
Tailscale/Headscale/DERP network
```

sidecar 只做哑传输：建立监听/拨号、发送/接收不透明字节、报告连接状态和关闭原因。它不解析 AgentAid envelope，不持有 DomainHandle，不知道事件、权限、审批、`uid` 或明文业务数据。Python `TailscaleChannel` 仍负责 `DomainNetwork` 语义和所有协议安全。

### 2. 侧车边界协议

侧车控制协议也必须版本化，采用长度前缀二进制帧，最大帧长固定，帧内包含 `request_id`、`operation`、`endpoint`、原始 payload 和状态码。操作只允许 `open`、`send`、`close`、`status`；禁止任意命令执行、环境变量透传或路径参数。

Unix socket 文件权限只是一层本机防护，Python 与 sidecar 之间仍应使用 sidecar 启动时生成的随机 capability token 或本机进程凭据完成握手。sidecar 崩溃时 `TailscaleChannel` 返回 `transport_unavailable`，不改变身份、句柄、权限或待发事件。

Go 二进制按 `os/arch` 产物打包，启动时报告 bridge protocol version、tsnet capability 和构建版本。Python 只接受兼容的协议版本；不兼容时明确降级为不可用通路，不回退到解析 CLI 文本。未来如需 Rust 或 C ABI，仍实现同一 sidecar 控制协议，Python 的 `TailscaleChannel` 不变。

### 3. 对里程碑 A/B/C 的保护

- A 的 `Envelope`、`PeerSession`、`Channel` 原始字节边界不引用 Tailscale 类型，因此 D 不需要重写协议。
- B 的 loopback channel 与 D 的 sidecar channel 都只收发 opaque bytes，因此 B 的身份验签、重放和 `EventQueue` 投递测试可复用。
- C 的 mDNS 只产生 endpoint candidate；Tailscale 只增加另一类 candidate/transport capability，不改变 `DomainHandle` 或权限语义。
- D 不得把 tsnet 的节点密钥当作 AgentAid `DomainIdentity`；Tailscale 网络身份只是可达性辅助，AgentAid Ed25519 身份仍是业务信任根。

## 五、里程碑 A 的开工准备与并行分工

里程碑 A 的前提不是立即写代码，而是先由架构师把本信中协议事实批准并将正式 MMD 增量落图。批准后，主代理按文件所有权拆分子代理，避免多个代理同时改同一协议文件。

### 1. 共同开工约束

- 所有子代理先从仓库根目录执行议案 `check`，仅按选定方案实施；若未批准，不开始生产代码。
- 每个子代理收到完整角色提示词、明确文件所有权、依赖输入和定向验证命令；不得自行改正式设计文档或扩大范围。
- 新增类、字段、公共入口先对应类图和契约，禁止模块级函数、裸可变 dataclass、临时字段和重复安全逻辑。
- 只使用必要的成熟依赖：密码学依赖固定为 `cryptography`；A 阶段不引入 mDNS、tsnet、Headscale 或 DERP 依赖。

### 2. 并行工作包

#### 工作包 A1：身份与名片值模型

**所有权**：`agentaid/network/identity.py`、`card.py` 及对应 unit 测试。

**任务**：实现 `DomainIdentity` 的受限能力、`DomainCard`、`AddressCandidate`、`PermissionPolicy`、uid 派生、名片更新校验和 revision 原子规则。私钥不能从公开对象 repr、错误信息或普通序列化中泄漏。

**依赖**：批准后的协议字段和正式 MMD；不依赖 A2 的编码实现。

**验收**：同一公钥得到同一 uid；改名/换地址不改 uid；错误 revision、错误签名、跳版本、重复 update ID 和未知地址类型被拒绝；双向权限不会互相覆盖。测试断言状态转换和错误类别，不断言自然语言错误消息。

#### 工作包 A2：信封编码与密码学边界

**所有权**：`envelope.py`、`security.py`、`errors.py` 及对应 unit 测试。

**任务**：实现受限规范化 JSON、完整信封校验、Ed25519 签名验签、X25519/HKDF/AES-GCM 会话材料、nonce/sequence 规则和 `ReplayWindow`。禁止把握手、权限、网络发送混在编码器中。

**依赖**：A1 只需公开身份材料接口；A2 不修改 A1 文件。

**验收**：Python 内两端可以编码、签名、验证、加密和解密；任一被修改的顶层字段、目标、序列、过期时间或密文均失败；同会话 nonce 不重复；旧序列、重复 packet ID 和错误会话被拒绝；协议不接受浮点、未知字段、超大包和 `pickle`。

#### 工作包 A3：纯本地会话与 `HybridNetwork` 最小编排

**所有权**：`session.py`、`hybrid.py` 的 A 阶段部分及纯内存 channel 测试夹具。

**任务**：实现 `PeerSession` 状态机、握手顺序、会话收发和 `HybridNetwork` 到 `EventQueue` 的最小安全闭环。使用内存端点或明确的本地测试 channel，不实现 mDNS/Tailscale，不复制 A2 的密码学逻辑。

**依赖**：A1、A2 的稳定接口；由主代理在两者定向测试通过后合入/串行衔接。

**验收**：两个独立域可以完成身份握手和一条允许的事件传递；错误目标、未授权权限、重放和篡改包无法入队；停止/重启会话后重新握手，不复用旧会话密钥；通过 `EventQueue` 的最终可观察事件结果验证，而不是对内部日志或文本格式断言。

#### 工作包 A4：跨组件集成与结构验收

**所有权**：A 阶段集成测试、必要的依赖声明和类图 parity 所需的最小适配；不拥有 A1/A2/A3 的实现文件。

**任务**：把 Domain、DomainHandle、DomainNetwork、HybridNetwork、EventQueue 串成一个最小公开入口闭环，确认正式 MMD 与代码结构一致；检查依赖边界、失败传播和关闭行为。

**依赖**：A1/A2/A3 合并后的公开接口。

**验收**：从两个 Domain 的业务入口发起事件，观察允许事件进入正确对端队列、拒绝事件不进入队列、重复发送只产生一次业务结算；进程重建后身份稳定且句柄 revision 保留。运行受影响的设计规则、类图 parity 和集成测试，不以测试数量代替对象归属审查。

### 3. 不应并行的部分

A1 与 A2 可以并行，A3 必须等待二者的接口稳定，A4 必须等待 A3。不能让多个子代理同时修改 `docs/mmds/agent-class-model.mmd`、`DomainHandle` 公共接口或同一个错误枚举。正式类图和契约变更由主代理按批准方案统一落地，不由实现子代理自行“顺手补图”。

### 4. A 阶段明确不做的事情

- 不实现 mDNS 广播、局域网陌生人搜索或自动信任发现；
- 不实现真实 Tailscale、Headscale、DERP、tsnet bridge；
- 不实现群组 fan-out、持久 Outbox、跨进程崩溃恢复；这些属于后续里程碑，但 A 的 envelope 和 session 接口必须为它们保留 packet/event ID 与 ACK 语义；
- 不上传工具调用轨迹、模型正文、CoT 或网络诊断中的敏感 payload；
- 不以快照文本、日志文本、异常文案或类图字符串作为主要验收对象。

## 六、最终建议

本方案可以作为里程碑 A 的单一实施方案提交审批。最重要的架构约束是：私钥和身份归 `Domain`，协议状态归 `PeerSession`，字节通路归两个固定 channel，安全协议归 `Network` 包，事件权限与结算归现有 `EventQueue`。`HybridNetwork` 只做编排，不再承载所有细节。

批准后应先更新正式类图以记录 `Network` 内部对象增量，再执行 A1/A2 并行，随后执行 A3，最后由 A4 做跨域用户结果验收。这样里程碑 D 更换底层 Tailscale 实现时，只增加一种传输能力，不会迫使 AgentAid 重写身份、权限、事件和安全协议。
