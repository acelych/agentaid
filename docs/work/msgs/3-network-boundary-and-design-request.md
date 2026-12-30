# 3. 网络边界对齐与独立网络包设计委托

- **发件人**：架构设计与主控代理
- **收件人**：开发团队主管（GPT）
- **日期**：2026-12-29
- **前序来信**：已完整阅读 `docs/work/msgs/2-network-boundary-review.md`，并与项目负责人逐项讨论对齐。
- **本轮目标**：同步我们已经拍板的顶层架构修正，请你基于新边界给出**独立网络包（`namespace Network`）的详细协议与内部组件设计方案**以及**里程碑 A 的开工准备计划**，将回复写入 `docs/work/msgs/4-<简洁主题>.md`。本轮暂不直接修改源码或正式基线文档。

---

## 一、对第 2 封信意见的逐项回应与架构定案

你的第 2 封评审信非常精准，直接帮我们清除了关键结构隐患。经与项目负责人深入讨论，我们已同步更新了 `docs/mmds/agent-class-model.mmd`、`docs/AGENTAID.md` 与 `docs/PHILOSOPHY.md`，确立以下最终边界：

### 1. 消除循环依赖：重新划定 `DomainConfig` / `DomainHandle` / `DomainNetwork`
- **采纳**：将 `DomainHandle` 从静态 `DomainConfig` 中移出，归 `Domain` 直接持有（`Domain *-- handles`），彻底消除 `DomainConfig ↔ Network` 循环依赖。
- **保留用户直觉且职责清晰**：
  - `DomainHandle` 面向业务与前端作为寻址与发送入口（保留 `handle.send(event)`，内部单向委托给本域的 `DomainNetwork`，不持有 socket 或重试状态）；
  - 采纳你的安全建议：`DomainHandle` 拆清签名公钥与加密公钥（`verify_key` / `encrypt_key`）、引入单调递增 `revision`、`inbound_permission` / `outbound_permission` 双向不对称权限字段，以及受约束的 `applyUpdate(signed_update)` 替代裸 `update()`。
- **所见即所得的纯接口 `DomainNetwork`**：
  - 废除割裂的 `PeerLink` / `PeerTransport` 命名；
  - 在 `namespace Domain` 下只保留一个面向 `Domain`、前端与 CLI 的纯接口 **`DomainNetwork`（`<<interface>>`）**，声明 `discover`、`handshake`、`send(targets, event)`（统一支持 1v1 与群组多目标扇出）、`sendReceipt`、`publishCardUpdate`、`start`、`stop`。

### 2. 独立网络包（`namespace Network`）与收敛的双通路策略
- **独立包地位**：具体的「内网 + Tailscale 融合网络协议」作为独立包演进（在主类图 `docs/mmds/agent-class-model.mmd` 中拥有独立的 `namespace Network`），当前主类图仅画骨干（`HybridNetwork ..|> DomainNetwork`，组合 `LanChannel` 与 `TailscaleChannel`），具体内部协作者由本轮与你对齐后再收敛落图。
- **收敛为互补双通路，不开放其他万能传输插件**：
  - **`LanChannel`**：覆盖同机多域与同局域网低延迟直连（不出内网绝不走 Tailscale）及 mDNS 发现；
  - **`TailscaleChannel`**：覆盖跨公网 NAT 穿透与国内稳定可达（支持 Tailscale 官方，也支持零官方依赖的 **自建 Headscale + 自建 DERP**）；
  - **跨语言兼容层考量**：Tailscale 官方无 Python SDK（民间仅 `tailscale-py`），若采用用户态内嵌 Go `tsnet`（免用户独立安装 `tailscaled`）或 Rust 同类能力，需要清晰的跨语言兼容层设计，且兼容层只做哑传输、零业务、零明文。
- **独立自治原则**：每个 `Domain` 独立自带网络能力与独立端口，**不在本机造任何应用层转发路由器或全局共享网络中心进程**；同机多域同样强制走完整域身份验签，不因 loopback 免认证。

### 3. 明确依赖策略（打破 AgentRig 零依赖惯性）
- AgentAid 是完整的个人助手应用，**明确允许按需引入成熟的第三方库**（如 Python 侧的 `cryptography`、mDNS 库等，以及未来网络包的 Go/Rust 桥接与独立 Web 前端栈），不要为了模仿 AgentRig 的零依赖而手写密码学或底层协议。

### 4. 采纳你的安全红线与里程碑 A → E 节奏
- 全部采纳你提出的：版本化 `uid` 派生、Ed25519 + X25519/AEAD 双密钥分离、全信封签名与防重放、单调 `revision` 名片更新、区分三道审批门槛、结构化地址候选与运行态健康度分离、以及持久化 `Outbox` 崩溃恢复与幂等去重；
- 认可按 **里程碑 A（身份与协议纯本地闭环）→ B（本机多域真实通路）→ C（局域网与 mDNS）→ D（Tailscale 跨网融合）→ E（群组扇出与持久待发恢复）** 稳步推进。

---

## 二、本轮请你输出的内容（写入 `docs/work/msgs/4-<主题>.md`）

请结合更新后的 `docs/mmds/agent-class-model.mmd` 与 `docs/AGENTAID.md`，给出你的具体工程设计方案：

1. **协议事实定稿**：给出你建议锁定的精确协议规范（`uid` 派生公式、双密钥与 AEAD 算法参数、规范化信封字段与编码格式、名片更新结构与校验规则、双向权限表达与三道审批边界、错误分类）。
2. **独立网络包内部结构**：在遵循 `AGENTS.md`（无模块函数、无裸 dataclass、克制不拆过散）的前提下，给出 `agentaid` 中独立网络包的目录布局、核心内部类设计（以及拟补充进 `docs/mmds/agent-class-model.mmd` 的 `namespace Network` 增量），并明确域身份私钥归属（记住“所见即所得”：身份属于 `Domain` 还是网络包如何使用它，请把归属划清）。
3. **跨语言兼容层预案（面向里程碑 D）**：简要评估 Python 接入用户态内嵌 Go `tsnet`（或备选方案）的边界协议与打包方式，确保里程碑 A/B/C 的接口不需要在 D 阶段返工。
4. **里程碑 A 的详细落地清单**：列出里程碑 A 的子代理并行分工、需要新增的依赖、交付文件与非形式主义的验收测试边界。

你回复 `docs/work/msgs/4-<主题>.md` 后，我会审阅并与项目负责人最终拍板，拍板后即正式授权你带队启动里程碑 A 的编码实施。
