# 架构设计：可售产品阶段 7 — 数据安全与隐私实现（Data Security and Privacy Implementation）

> 项目：3D Hologram AI Companion（软件原型，可售产品）
> 阶段：Sellable Product Finish Line → Stage 7（静态数据加密 / 密钥管理 / 隐私增强控制 / 彻底删除 / 设备配对安全）
> 日期：2026-07-21
> 作者：高见远（Bob / software-architect）
> 版本：v1
> 团队：`software-sellable-p7-datasecurity`
> 上游 PRD：`docs/prd-sellable7-datasecurity.md`（增量 PRD v1）
> 参考架构：`docs/architecture-sellable6-ux-appcontrol.md`（阶段 6，风格对齐）
> 本文档**只做架构设计 + 任务分解，不含实现代码、不 git commit**。主理人（Lead）已对 §0 九条待确认问题全部拍板（见 §0），本设计严格按此落地。

---

## 0. 主理人拍板落点（设计硬基线）

| # | Lead 拍板 | 本设计落点 |
| --- | --- | --- |
| 1 | **加密原语**：拒绝 `cryptography`，后端纯 stdlib 自实现认证加密（HMAC‑SHA256 派生 keystream 的 CTR 类构造 + HMAC 完整性，Encrypt‑then‑MAC）；前端用 Web Crypto AES‑GCM(256)。自研构造须标注「非工业标准对称加密强度」并列出安全复核要点。 | 新增 `backend/crypto_store.py`（信封层）+ `backend/key_manager.py`（密钥管理），全部仅用 stdlib。前端 `frontend/crypto.js` 用 `crypto.subtle`。安全复核要点见 §1.3 与 `crypto_store.py` 头部约定。 |
| 2 | **密钥来源** = 设备绑定随机主密钥 + **可选**用户口令包裹（口令不落盘），默认**不强制**口令。 | `KeyManager` 首次运行生成 MK（32B 随机）；`passphrase_protected=false` 默认设备绑定；设置页可后续加口令（包裹 MK，不落盘口令）。 |
| 3 | 导出 HMAC 完整性**默认开且不可关**；口令加密**可选、默认关**。 | `MemoryExporter.export` 恒加 `integrity`（HMAC）；`GET /memory/export` 增 `passphrase` 参数走可选加密（P1‑2）。 |
| 4 | fullHistory 默认 30 天、摘要永久可控、全量自动清理**默认开**。 | `retention` 存 `state`，`GET /security/status` 暴露默认；`POST /security/retention` 可改；启动/写前调用 `MemoryExporter.purge_expired`。 |
| 5 | 加密失败 = **阻断相关加载但绝不静默**，显式报错（呼应诚实降级 Decision Rule）。 | `CryptoStore.decrypt` HMAC 失败抛 `DecryptionError`；`load_state`/账本加载统一捕获 → 后端诚实错误（423/500），前端显式报错（§6.5），绝不回退明文。 |
| 6 | 账本（`consents.json`/`device_trust.json`）**纳入加密**（P1‑3），共用密钥 + HMAC。 | `ConsentLedger`/`DeviceTrustLedger` 的 `load`/`_persist` 复用 `CryptoStore`（与 `state.json` 同一 MK）。 |
| 7 | 前端密钥 = 口令派生 KEK（与后端一致）否则 IndexedDB 设备密钥，在线/离线同策略。 | `FrontendCrypto` 用 `crypto.subtle`：口令 → PBKDF2(同参数) 派生 KEK 加密 `companion.local.v1`；无口令 → IndexedDB 设备随机密钥。 |
| 8 | 设备配对 Stage 7 仅做**配对记录加密 + 维持一次性令牌/TTL**，真实 challenge‑response 留 **P2‑1** 不做。 | `DeviceTrustLedger._persist` 加密（P1‑3）；`device_pairing.py` 既有一次性令牌/TTL 逻辑**不改**。P2‑1 不在本阶段。 |
| 9 | 忘记口令 = **加密擦除重置 + 重走首次向导**，无后门；**P2‑4 恢复码暂不引入**（保持零后门）。 | `POST /security/erase` = 加密擦除（覆写+unlink 密钥与数据/账本）；忘记口令 → 前端走「重置」→ 调 `erase` → 重显向导。P2‑4 不引入。 |

**贯穿硬约束（继承自全局 + 阶段 1/3/4/5/6，不可削弱）**：零新增依赖；无静默降级（诚实披露）；复用权威来源（记忆 `/memory/*`、同意 `consent_ledger`、政策 `policy_version`、设备 `device_pairing`）；数据最小化（导出匿名化沿用 `MemoryExporter` 稳定哈希 + 昵称丢弃）；append‑only 账本语义不变（加密是存储形态增强，仅新增运维类 `/security/*` 端点）。

---

## 1. 实现方案 + 框架选型

### 1.1 技术约束

| 约束 | 本阶段落点 |
| --- | --- |
| 零新增第三方依赖 | 后端仅 Python 3.13 标准库（`hashlib`/`secrets`/`hmac`/`base64`/`os`/`json`/`stat`）；前端仅原生 JS + 浏览器 Web Crypto（`crypto.subtle` 为原生能力，不计入依赖）。**不引入 `cryptography`**（Lead 决策 #1）。 |
| 无静默降级 / 诚实披露 | 解密/HMAC 失败统一抛 `DecryptionError`/`KeyLockedError` → 后端返回诚实错误码，前端显式报错（PRD §6.5），绝不回退明文、绝不假装成功。 |
| 复用权威来源 | 加密是对存储形态的增强，不新建平行状态；记忆/同意/设备/政策仍走既有端点与账本。仅新增 `/security/*` 运维端点。 |
| 数据最小化 | 导出 `anonymize=true` 复用 `MemoryExporter` 稳定哈希替换 + 昵称丢弃；HMAC 用 MK 派生，不引入额外 PII。 |

### 1.2 关键设计决策

1. **后端自研认证加密信封（stdlib‑AEAD）**
   - 密文信封字符串格式（全项目统一，见 §7 共享知识 #1）：
     ```
     version|kdf|salt|nonce|hmac|ciphertext
     ```
   - `CryptoStore`（新增）为无状态工具类，被 `save_state`/`load_state` 与两账本 `_persist` 复用（P0‑1/P1‑3）。
   - 严格 **Encrypt‑then‑MAC**：先加密得 `ciphertext`，再对 `AAD = version|kdf|salt|nonce|ciphertext` 计算 HMAC；校验时**先验 HMAC 再解密**（避免 oracle 攻击）。

2. **密钥管理（无外部 KMS）**
   - `KeyManager`（新增）首次运行生成 32 字节随机主密钥 MK，存 `runtime-data/keys/master.key`，文件权限 `0o600`、目录 `0o700`。
   - 可选口令：MK 经 `PBKDF2‑HMAC‑SHA256(passphrase, salt, 200000, dklen=32)` 派生的 KEK 包裹后存盘；**口令本身不落盘**。
   - 进程内缓存已解锁的 MK；口令模式下未解锁前访问数据返回 `locked`（见 §1.4），前端弹出口令解锁（PRD §6.5），绝不落盘口令。

3. **密钥派生（自研构造的强度边界，必须明确）**
   - 给定主密钥 `MK`（32B）：`enc_key = HMAC‑SHA256(MK, b"aead-enc")[:32]`，`mac_key = HMAC‑SHA256(MK, b"aead-mac")[:32]`。
   - 流密码（CTR 类）：块 `i` 的 keystream `K_i = HMAC‑SHA256(enc_key, nonce ‖ struct.pack(">Q", i))`（32B），拼接后截断至明文长度；`ciphertext = plaintext XOR keystream`。
   - **明确标注**：此构造**不是 AES‑GCM**，强度受 SHA‑256 的 PRF 安全与密钥/nonce 长度约束，达不到工业标准对称加密强度（Lead 决策 #1）。作用域仅为「本地 at‑rest 静态加密、阻止明文泄露、防文件篡改」，且必须经 §1.3 安全复核。**不应用于任何传输层或跨设备场景**。

4. **账本加密（P1‑3）**
   - `ConsentLedger.load`/`_persist` 与 `DeviceTrustLedger.load`/`_persist` 改为读写**加密信封**；与 `state.json` 共用同一 MK。append‑only 语义不变（加密仅改变落盘形态，不新增/编辑记录）。

5. **前端 localStorage 加密（P0‑3）**
   - 新增 `frontend/crypto.js`（`FrontendCrypto`）：用 `crypto.subtle` 做 AES‑GCM(256) 加解密、PBKDF2 派生 KEK（`passphrase`）、HMAC（`crypto.subtle` 的 HMAC‑SHA256）。
   - `LocalStateStore` 的 `companion.local.v1` 改为 AES‑GCM 密文；密钥 = 口令派生 KEK（与后端口令一致时）或 IndexedDB 设备随机密钥；解密失败显式报错（不回退明文）。

6. **导出完整性 + 可选口令加密（P0‑5/P1‑2）**
   - 后端 `MemoryExporter.export` 恒加 `integrity`（HMAC，key = MK）；`GET /memory/export` 增 `passphrase` 参数走可选加密（返回 `encrypted:true` + 信封）。
   - 新增 `POST /security/verify-export`（body = 导出 JSON）→ `{valid:bool}` 校验入口；另提供零依赖 `scripts/verify_export.py` 校验脚本。
   - 前端离线导出同构：用 `FrontendCrypto.hmac` 计算完整性；可选口令加密用 `FrontendCrypto.wrapExport`（与后端信封格式一致，可互通）。

7. **加密擦除（P0‑4，替代逻辑删除）**
   - 现有 `DELETE /memory/full-history` 保持「清对话记忆（摘要+完整历史）」语义，但落盘经加密（重加密即覆盖旧明文残留）。
   - 新增 `POST /security/erase` = 真正的「删除我的数据（加密擦除·不可恢复）」：覆写 `master.key`（随机字节，best‑effort 多遍）后 `unlink`，并对 `state.json`/`consents.json`/`device_trust.json` 做覆写+`unlink`。MK/盐销毁后既有密文**不可解密**，绝不保留影子副本。忘记口令路径复用此端点后重走向导（决策 #9）。

8. **诚实披露（P2‑2）**
   - 设置页「数据与隐私安全」区明示：加密已开启、算法（后端 `stdlib-aead-v1` / 前端 `AES-GCM-256`）、密钥来源（设备绑定 / 设备绑定+口令）；未加密（不应发生）显式标注风险，不伪装。

### 1.3 后端自研认证加密安全要点（必读 · QA 复核）

> 以下要点**必须**写入 `backend/crypto_store.py` 头部注释，并由 QA 安全测试覆盖（见 T5）。

- **唯一不可预测 nonce**：每个加密文件使用 `secrets.token_bytes(16)` 生成 nonce，**严禁 keystream 重用**（同一 MK 下 nonce 唯一）。
- **严格 Encrypt‑then‑MAC**：HMAC 在校验阶段先于解密执行；HMAC 校验失败 → 抛 `DecryptionError`，**绝不先解密**（防止 padding/oracle 类攻击）。
- **HMAC 失败 = 阻断而非降级**：`load_state`/账本加载捕获 `DecryptionError`/`KeyLockedError` → 返回诚实错误，**绝不回退明文、绝不静默忽略**。
- **信封头写算法/版本标识**（`version`/`kdf`），便于未来轮换到 AES‑GCM（若后续 Lead 批准 `cryptography`）。
- **强度局限（诚实标注）**：非 AES‑GCM，达不到工业标准对称加密强度；仅用于本地静态数据防明文泄露与防篡改，不用于传输/跨设备。
- **QA 必须覆盖**：① 篡改 `ciphertext` 或 `hmac` → 解密失败；② nonce 重用防护（同一 MK 不允许重复 nonce，已实现为每次随机）；③ 解密失败阻断（不回退默认/明文）；④ 密钥文件权限 `0o600`；⑤ 加密擦除后旧密文不可解密（P2‑5 验证）。

### 1.4 新增后端运维端点（`/security/*`，复用权威来源之外的最小新增）

| 端点 | 方法 | 作用 | 解锁要求 |
| --- | --- | --- | --- |
| `/security/status` | GET | 返回 `{encryption_enabled, algorithm, key_source, passphrase_set, locked, retention:{full_history_ms, summary, auto_purge}}` | 否（locked 时仍可读） |
| `/security/unlock` | POST | `{passphrase}` 解锁 MK 并进程内缓存 | 需口令（仅口令模式下） |
| `/security/passphrase` | POST | `{passphrase, old_passphrase?}` 设/改口令（包裹 MK，不落盘口令） | 改口令时需旧口令（若已设） |
| `/security/rotate-key` | POST | 轮换 MK，重加密全部文件 | 是 |
| `/security/erase` | POST | 加密擦除：覆写+unlink 密钥与数据/账本文件（P0‑4） | 是（强确认） |
| `/security/verify-export` | POST | `{export}` 校验导出包 `integrity`（P0‑5） | 否 |

> 既有端点（`/memory/*`、`/consents`、`/device/*`、`/policy`）**签名与行为不变**，仅其底层落盘/读取经 `CryptoStore` 增强。`DELETE /memory/full-history` 保持「清对话记忆」语义（不销毁密钥）；密钥销毁仅由 `/security/erase` 负责。

---

## 2. 文件列表（区分【新建】/【修改】）

### 【新建】

| 文件（相对 `software-prototype/`） | 职责 |
| --- | --- |
| `backend/crypto_store.py` | `CryptoStore`：stdlib‑AEAD 信封层 `encrypt`/`decrypt`（含 `encrypt_bytes`/`decrypt_bytes`）；派生 `enc_key`/`mac_key`；CTR 类 keystream；Encrypt‑then‑MAC；HMAC 失败抛 `DecryptionError`。头部含 §1.3 安全要点注释。 |
| `backend/key_manager.py` | `KeyManager`：首次 `ensure()` 生成 MK（32B）；`master.key` 读写（权限 `0o600`/`0o700`）；`load`/`unlock`/`get_key`（进程内缓存）；`set_passphrase`（PBKDF2 包裹，不落盘口令）；`rotate`（轮换 MK 并重加密）；`erase`（加密擦除）。 |
| `frontend/crypto.js` | `FrontendCrypto`：Web Crypto AES‑GCM(256) 加解密、`deriveKek`（PBKDF2 同参数）、`hmac`（HMAC‑SHA256）、`wrapExport`/`unwrapExport`（可选口令导出加密）。UMD 挂 `window.FrontendCrypto`。 |
| `frontend/security.js` | `SecurityController`：编排 `/security/*` 与 `FrontendCrypto`，暴露 `status`/`unlock`/`setPassphrase`/`rotateKey`/`erase`/`retention`，统一诚实报错。UMD 挂 `window.SecurityController`。 |
| `scripts/verify_export.py` | 零依赖脚本：读导出 JSON，校验 `integrity`（需 MK，或由 `/security/verify-export` 代劳）；校验失败打印「文件可能被篡改」。 |
| `backend/tests/test_crypto_store.py` | 零依赖单测（`unittest`）：篡改检测、nonce 重用防护、HMAC 失败阻断、密钥文件权限、加密擦除不可恢复。 |
| `frontend/tests/crypto.test.mjs` | 零依赖单测（`node:test`）：AES‑GCM 往返、HMAC、口令派生、解密失败显式报错。 |

### 【修改】

| 文件 | 改动要点 |
| --- | --- |
| `backend/services/exceptions.py` | 新增 `DecryptionError(ValueError)` 与 `KeyLockedError(DecryptionError)`（§7 #3）。 |
| `backend/server.py` | `load_state`/`save_state` 注入 `CryptoStore`+`KeyManager`；`do_GET/do_POST/do_DELETE` 顶部 `load_state` 统一捕获 `DecryptionError`→500、`KeyLockedError`→423；新增 `/security/*` 六个端点（§1.4）；`DELETE /memory/full-history` 保持语义但经加密落盘；启动 `KeyManager.ensure()`；写前调用 `purge_expired`（P1‑1 自动清理）。 |
| `backend/services/consent_ledger.py` | `load`/`_persist` 经 `CryptoStore` 加解密（P1‑3）；`load` 在 HMAC 失败抛 `DecryptionError`（不再静默返回空账本）。 |
| `backend/services/device_pairing.py` | `load`/`_persist` 经 `CryptoStore` 加解密（P1‑3）；既有一次性令牌/TTL 逻辑**不改**（决策 #8）。 |
| `backend/services/memory_export.py` | `export` 增 `integrity`（HMAC，P0‑5）与可选 `passphrase` 加密（P1‑2）；`purge_expired` 支持按类别保留期（P1‑1）。 |
| `frontend/local-state.js` | `read`/`write`/`clearAll` 经 `FrontendCrypto` 对 `companion.local.v1` 做 AES‑GCM 加解密；解密失败显式报错（不回退明文）。 |
| `frontend/data-controls.js` | 离线导出计算 HMAC 完整性（同构后端）；可选口令加密；离线「删除我的数据」走加密擦除（清本地密钥/盐映射，标记不可恢复）；在线「删除我的数据」改调 `SecurityController.erase`。 |
| `frontend/setup-wizard.js` | 新增「保护你的数据」步骤（PRD §6.1）：设备绑定 / 设备绑定+口令（默认不强制口令）；提交落 `/security/passphrase`（或仅 `ensure`）。 |
| `frontend/settings.js` | 「数据与隐私安全」区（PRD §6.2）：加密状态/算法/密钥来源披露（P2‑2）、保留策略控件（P1‑1）、导出（完整性默认开 + 可选口令）、删除（加密擦除确认 §6.4）、口令/轮换入口。 |
| `index.html` | `<head>` 引 `frontend/crypto.js`/`frontend/security.js`；`<body>` 在 `local-state.js` 后、`app.js` 前引新模块；新增向导数据步骤容器、设置页「数据与隐私安全」区、加密擦除确认弹窗、口令解锁弹窗（§6.5）。 |
| `app.js` | `bootStage7()` 注入 `SecurityController` 与 `FrontendCrypto`；路由安全动作（`routeSecurity`）；`/security/*` 错误诚实呈现；`maybeShowWizard` 在加密擦除重置后重显向导。 |
| `docs/API_PROTOCOL.md` | 追加 `/security/*` 六个端点的请求/响应契约（可选，建议）。 |

---

## 3. 数据结构和接口（类图，Mermaid）

> 完整类图见 `docs/class-diagram.mermaid`。下图描述新增/修改模块的职责、与既有 `server`/账本/前端模块的关系，以及它们消费的端点契约。后端信封层与密钥管理为全项目复用单例。

```mermaid
classDiagram
    class CryptoStore {
        <<backend: backend/crypto_store.py (new)>>
        +ENVELOPE_VERSION: str
        +encrypt(plaintext: dict, key: bytes, salt: bytes, kdf: str) str
        +decrypt(envelope: str, key: bytes) dict
        +encrypt_bytes(raw: bytes, key: bytes, salt: bytes, kdf: str) str
        +decrypt_bytes(envelope: str, key: bytes) bytes
        -_derive_keys(mk: bytes) tuple~bytes,bytes~
        -_keystream(enc_key: bytes, nonce: bytes, length: int) bytes
    }
    class KeyManager {
        <<backend: backend/key_manager.py (new)>>
        -_cached_mk: bytes|None
        +get_default() KeyManager
        +ensure() void
        +get_key() bytes
        +load(passphrase: str|None) bytes
        +unlock(passphrase: str) void
        +set_passphrase(passphrase: str, old: str|None) void
        +rotate() void
        +erase() void
    }
    class DecryptionError {
        <<backend: services/exceptions.py (new)>>
        +reason: str
    }
    class KeyLockedError {
        <<backend: services/exceptions.py (new)>>
    }
    class ServerState {
        <<backend: backend/server.py (modified)>>
        +load_state() dict
        +save_state(state: dict) void
        +do_GET() void
        +do_POST() void
        +do_DELETE() void
    }
    class ConsentLedger {
        <<backend: services/consent_ledger.py (modified)>>
        +load(path) ConsentLedger
        +_persist() void
    }
    class DeviceTrustLedger {
        <<backend: services/device_pairing.py (modified)>>
        +load(path) DeviceTrustLedger
        +_persist() void
    }
    class MemoryExporter {
        <<backend: services/memory_export.py (modified)>>
        +export(state, anonymize, passphrase) dict
        +purge_expired(state, retention_ms) int
    }
    class FrontendCrypto {
        <<frontend: frontend/crypto.js (new)>>
        +aesGcmEncrypt(plain, key) str
        +aesGcmDecrypt(env, key) bytes
        +deriveKek(passphrase, salt) Promise~CryptoKey~
        +hmac(data, key) Promise~str~
        +wrapExport(payload, passphrase) Promise~str~
    }
    class LocalStateStore {
        <<frontend: frontend/local-state.js (modified)>>
        +read() dict
        +write(data) void
        +clearAll() void
    }
    class DataControls {
        <<frontend: frontend/data-controls.js (modified)>>
        +exportData(anon) void
        +requestDelete() void
        +confirmErase(confirmText) void
    }
    class SecurityController {
        <<frontend: frontend/security.js (new)>>
        +status() Promise~dict~
        +unlock(pw) Promise~void~
        +setPassphrase(pw, old) Promise~void~
        +rotateKey() Promise~void~
        +erase() Promise~void~
    }
    class SetupWizard {
        <<frontend: frontend/setup-wizard.js (modified)>>
        +renderStep() void
        +submit() void
    }
    class SettingsView {
        <<frontend: frontend/settings.js (modified)>>
        +_sectionSecurity() str
    }
    class AppController {
        <<frontend: app.js (modified)>>
        +bootSecurity() void
        +routeSecurity(action) void
    }
    class BackendAPI {
        <<reused + new /security/* endpoints>>
        GET /security/status
        POST /security/unlock
        POST /security/passphrase
        POST /security/rotate-key
        POST /security/erase
        POST /security/verify-export
        GET /memory/export
        DELETE /memory/full-history
    }

    CryptoStore ..> DecryptionError : raises on HMAC fail
    KeyManager ..> DecryptionError : raises (wrong passphrase)
    KeyManager ..> KeyLockedError : raises (not unlocked)
    KeyLockedError --|> DecryptionError
    ServerState ..> CryptoStore : uses
    ServerState ..> KeyManager : get_key
    ConsentLedger ..> CryptoStore : uses
    DeviceTrustLedger ..> CryptoStore : uses
    MemoryExporter ..> CryptoStore : integrity / encrypt
    ServerState ..> ConsentLedger : get_default
    ServerState ..> DeviceTrustLedger : get_default
    LocalStateStore ..> FrontendCrypto : uses
    DataControls ..> LocalStateStore : offline branch
    DataControls ..> FrontendCrypto : export hmac
    SecurityController ..> FrontendCrypto : derive / encrypt
    SecurityController ..> BackendAPI : /security/*
    SetupWizard ..> SecurityController : setPassphrase
    SettingsView ..> SecurityController : status / erase / rotate
    SettingsView ..> DataControls : export / delete
    AppController ..> SecurityController : boot / route
    AppController ..> BackendAPI : /security/*
```

**端点契约要点（新增 `/security/*`，既有端点见 `API_PROTOCOL.md` 与阶段 6 架构）：**
- `GET /security/status` → `{encryption_enabled:true, algorithm:"stdlib-aead-v1", key_source:"device"|"device+passphrase", passphrase_set:bool, locked:bool, retention:{full_history_ms:int, summary:"permanent", auto_purge:true}}`。
- `POST /security/unlock` `{passphrase}` → 200 `{unlocked:true}`；口令错 → 401 `{error:"key_locked", reason:"wrong_passphrase"}`。
- `POST /security/passphrase` `{passphrase, old_passphrase?}` → 200 `{ok:true}`；改口令错 → 401。
- `POST /security/rotate-key` → 200 `{rotated:true, files_reencrypted:int}`。
- `POST /security/erase` → 200 `{erased:true, unrecoverable:true}`（强确认后调用）。
- `POST /security/verify-export` `{export:object}` → `{valid:bool, reason?:str}`。
- `GET /memory/export?anonymize=<bool>&passphrase=<str>` → `memory.export.v1` + `integrity`（恒有）；`passphrase` 存在时返回 `{schema_version, encrypted:true, envelope:"...", exported_at}`。

---

## 4. 程序调用流程（时序图，Mermaid）

> 完整时序图见 `docs/sequence-diagram.mermaid`。以下覆盖关键路径：静态加密落盘/读取、加密擦除、前端 localStorage 加密、导出完整性、首次向导设密钥、解密失败诚实报错。

### 4.1 后端静态加密落盘 / 读取（P0‑1）

```mermaid
sequenceDiagram
    participant H as Handler(server.py)
    participant KM as KeyManager
    participant CS as CryptoStore
    participant F as runtime-data/state.json

    Note over H,F: 落盘 save_state
    H->>KM: get_key()
    KM-->>H: MK (32B, 进程内缓存)
    H->>CS: encrypt(state_dict, MK)
    CS->>CS: enc_key/mac_key = HMAC(MK)
    CS->>CS: nonce=secrets.token_bytes(16)
    CS->>CS: keystream=HMAC(enc_key, nonce‖i)
    CS->>CS: ciphertext=plaintext⊕keystream
    CS->>CS: hmac=HMAC(mac_key, AAD)
    CS-->>H: "1|none||b64nonce|b64hmac|b64ct"
    H->>F: write_text(envelope)  %% 密文，非 JSON 明文

    Note over H,F: 读取 load_state
    H->>F: read_text()
    F-->>H: envelope string
    H->>KM: get_key()
    KM-->>H: MK
    H->>CS: decrypt(envelope, MK)
    CS->>CS: 先验 HMAC(AAD) == hmac ?
    alt HMAC 不匹配（篡改/密钥错）
        CS-->>H: raise DecryptionError
        H-->>H: 捕获 → 500 {error:"data_unavailable"}
    else 校验通过
        CS->>CS: keystream 解密还原 plaintext
        CS-->>H: state_dict
    end
```

### 4.2 加密擦除删除（P0‑4，替代逻辑删除）

```mermaid
sequenceDiagram
    participant U as User
    participant SC as SecurityController(security.js)
    participant B as BackendAPI
    participant KM as KeyManager
    participant F as runtime-data/* (key+data+ledger)

    U->>SC: erase()  %% 经「删除我的数据」强确认
    SC->>B: POST /security/erase
    B->>KM: erase()
    KM->>F: 随机字节覆写 master.key (best-effort)
    KM->>F: unlink master.key
    KM->>F: 覆写+unlink state.json / consents.json / device_trust.json
    KM-->>B: 完成（MK/盐已销毁）
    B-->>SC: 200 {erased:true, unrecoverable:true}
    SC-->>U: 显式「已不可恢复」；触发重走首次向导

    Note over U,F: 旧密文因 MK 销毁 → 不可解密（加密擦除完成）
    Note over U,F: 绝不保留影子副本 / 交换区副本
```

### 4.3 前端 localStorage 加密（P0‑3）

```mermaid
sequenceDiagram
    participant L as LocalStateStore(local-state.js)
    participant C as FrontendCrypto(crypto.js)
    participant S as localStorage(companion.local.v1)
    participant IDB as IndexedDB(设备密钥)

    Note over L,S: 写入
    L->>C: aesGcmEncrypt(data, key)
    alt 用户设了口令
        L->>C: deriveKek(passphrase, salt)
        C-->>L: KEK (CryptoKey)
    else 无口令
        L->>IDB: 读/生成设备随机密钥
        IDB-->>L: deviceKey
    end
    L->>C: aesGcmEncrypt(data, key)
    C-->>L: "iv|tag|ciphertext" (base64)
    L->>S: setItem(companion.local.v1, envelope)

    Note over L,S: 读取
    L->>S: getItem()
    S-->>L: envelope
    L->>C: aesGcmDecrypt(envelope, key)
    alt 解密失败（密钥错/损坏）
        C-->>L: raise
        L-->>L: 显式报错（§6.5），绝不回退明文
    else 成功
        C-->>L: data
    end
```

### 4.4 导出完整性 + 可选口令加密（P0‑5 / P1‑2）

```mermaid
sequenceDiagram
    participant U as User
    participant DC as DataControls / SecurityController
    participant B as BackendAPI
    participant ME as MemoryExporter
    participant CS as CryptoStore

    U->>DC: 导出(原始/匿名, [口令?])
    DC->>B: GET /memory/export?anonymize=&passphrase=
    B->>ME: export(state, anonymize, passphrase)
    ME->>ME: 构建 memory.export.v1
    ME->>CS: hmac(payload, MK) -> integrity  %% 默认开且不可关
    alt 提供了 passphrase
        ME->>CS: encrypt(payload, KEK=PBKDF2(passphrase))
        ME-->>B: {encrypted:true, envelope:"...", integrity?}
    else 无口令
        ME-->>B: {schema_version, exported_at, ..., integrity:"..."}
    end
    B-->>DC: 下载（Blob）
    Note over U,DC: 校验入口：POST /security/verify-export 或 scripts/verify_export.py
```

### 4.5 首次向导设密钥（P0‑2 / P0‑3）

```mermaid
sequenceDiagram
    participant U as User
    participant W as SetupWizard
    participant SC as SecurityController
    participant B as BackendAPI
    participant KM as KeyManager

    U->>W: 步骤「保护你的数据」
    Note over U,W: 选 ① 仅设备绑定(推荐) ② 设备绑定+口令
    U->>W: 提交
    alt 选了口令
        W->>SC: setPassphrase(passphrase)
        SC->>B: POST /security/passphrase {passphrase}
        B->>KM: set_passphrase(passphrase)  %% 包裹 MK，口令不落盘
        KM-->>B: 200 {ok:true}
    else 仅设备绑定
        W->>SC: ensure()  %% KeyManager 已默认生成设备 MK
    end
    SC-->>W: 完成 → 进入主界面
```

### 4.6 解密失败诚实报错（P0‑4 不静默降级）

```mermaid
sequenceDiagram
    participant H as Handler(server.py)
    participant CS as CryptoStore
    participant FE as Frontend(app.js/SettingsView)
    participant D as 报错弹窗(§6.5)

    H->>CS: decrypt(envelope, MK)
    CS-->>H: raise DecryptionError / KeyLockedError
    alt KeyLockedError（口令模式未解锁）
        H-->>FE: 423 {error:"key_locked"}
        FE->>D: 弹出口令解锁框
    else DecryptionError（篡改/密钥缺失）
        H-->>FE: 500 {error:"data_unavailable", reason:"decryption_failed"}
        FE->>D: 显式「数据不可用」：密钥缺失/口令错误/文件被篡改
    end
    D-->>FE: [重新输入口令] / [重置(安全擦除并重设)]
    Note over FE,D: 绝不回退明文、绝不假装成功
```

---

## 5. 任务列表（T1–T5，按实现顺序，覆盖 P0‑1~P0‑5 + P1‑1~P1‑4 + P2‑2）

> 本阶段遵循「按功能层分组」原则，将后端密码学基座、后端接线、前端加密、前端安全 UI、安全复核分 5 个任务（≤5 上限）。每个任务 ≥3 个相关文件；依赖链最短化，T1 为根。

### PRD 需求 → 任务映射

| PRD 条目 | 落点任务 |
| --- | --- |
| P0‑1 后端静态加密 | T1, T2 |
| P0‑2 密钥管理 | T1, T4, T5 |
| P0‑3 前端 localStorage 加密 | T3, T4 |
| P0‑4 加密擦除 / 诚实报错 | T2, T4, T5 |
| P0‑5 导出完整性 HMAC | T2, T3, T5 |
| P1‑1 更细保留策略 | T2, T4 |
| P1‑2 导出口令加密 | T2, T3 |
| P1‑3 账本加密 | T2 |
| P1‑4 去标识化增强 | T2（复用 anonymize；存储态伪名化留作轻量开关，默认关） |
| P2‑1 设备真实握手 | 本阶段**不做**（Lead 决策 #8） |
| P2‑2 加密状态透明披露 | T4 |
| P2‑4 恢复码 | 本阶段**不引入**（Lead 决策 #9） |
| P2‑5 安全删除验证 | T5 |

### T1 — 后端加密原语与密钥管理（P0‑1 / P0‑2 / P0‑4 基座）

- **源文件**：
  - `backend/crypto_store.py`【新，`CryptoStore`：信封 `encrypt`/`decrypt` + `encrypt_bytes`/`decrypt_bytes`，派生 `enc_key`/`mac_key`，CTR 类 keystream，Encrypt‑then‑MAC，HMAC 失败抛 `DecryptionError`；头部含 §1.3 安全要点】
  - `backend/key_manager.py`【新，`KeyManager`：`ensure` 生成 MK(32B)、`master.key` 权限 `0o600`/`0o700`、`load`/`unlock`/`get_key` 进程内缓存、`set_passphrase`(PBKDF2 包裹，口令不落盘)、`rotate`、`erase`(覆写+unlink)】
  - `backend/services/exceptions.py`【改，新增 `DecryptionError` 与 `KeyLockedError(DecryptionError)`】
- **依赖**：无
- **优先级**：P0
- **验收点**：
  - 信封格式 `version|kdf|salt|nonce|hmac|ciphertext`；nonce=`secrets.token_bytes(16)` 唯一不可预测；严格 Encrypt‑then‑MAC（先验 HMAC 再解密）；HMAC 失败抛 `DecryptionError`。
  - 首次运行生成设备绑定 MK（`runtime-data/keys/master.key`，`0o600`）；可选口令 `PBKDF2‑HMAC‑SHA256(≥200000, dklen=32)` 包裹；口令不落盘；未解锁访问抛 `KeyLockedError`。
  - 单元测试（T5 协同）覆盖：篡改检测、nonce 重用防护、解密失败阻断；`crypto_store.py` 头部明确标注「非工业标准对称加密强度」。

### T2 — 后端存储加密接线 + 账本加密 + 加密擦除 + 导出完整性（P0‑1 / P0‑4 / P0‑5 / P1‑1 / P1‑3）

- **源文件**：
  - `backend/server.py`【改，`load_state`/`save_state` 注入 `CryptoStore`+`KeyManager`；`do_*` 顶部统一捕获 `DecryptionError`→500 / `KeyLockedError`→423；新增 `/security/*` 六端点（§1.4）；`DELETE /memory/full-history` 保持语义但经加密落盘；启动 `KeyManager.ensure()`；写前 `purge_expired`】
  - `backend/services/consent_ledger.py`【改，`load`/`_persist` 经 `CryptoStore` 加解密（P1‑3）；HMAC 失败抛 `DecryptionError` 而非静默空账本】
  - `backend/services/device_pairing.py`【改，`load`/`_persist` 经 `CryptoStore` 加解密（P1‑3）；一次性令牌/TTL 逻辑不改（决策 #8）】
  - `backend/services/memory_export.py`【改，`export` 增 `integrity`(HMAC, P0‑5) 与可选 `passphrase` 加密(P1‑2)；`purge_expired` 支持按类别保留期(P1‑1)】
- **依赖**：T1
- **优先级**：P0
- **验收点**：
  - `runtime-data/state.json` 落盘为密文，业务读取透明解密；`consents.json`/`device_trust.json` 同为密文（P1‑3），append‑only 语义不变；HMAC 失败阻断不静默。
  - 新增 `/security/status`(加密状态/算法/密钥来源/保留期)、`/security/unlock`、`/security/passphrase`、`/security/rotate-key`、`/security/erase`(加密擦除)、`/security/verify-export`(校验)。
  - `export` 默认带 HMAC `integrity`；`passphrase` 存在时返回加密包；自动清理默认开（fullHistory 30 天）。

### T3 — 前端本地存储加密 + 导出完整性（P0‑3 / P0‑5 离线）

- **源文件**：
  - `frontend/crypto.js`【新，`FrontendCrypto`：Web Crypto AES‑GCM(256) 加解密、`deriveKek`(PBKDF2 同参数)、`hmac`(HMAC‑SHA256)、`wrapExport`/`unwrapExport`(可选口令导出加密)】
  - `frontend/local-state.js`【改，`companion.local.v1` 经 `FrontendCrypto` 加密（AES‑GCM，含 IV/标签）；解密失败显式报错不回退明文】
  - `frontend/data-controls.js`【改，离线导出计算 HMAC 完整性（同构后端）；可选口令加密；离线「删除我的数据」走加密擦除路径】
- **依赖**：T1（共享信封/派生参数约定，见 §7）
- **优先级**：P0
- **验收点**：
  - `companion.local.v1` 落 localStorage 为 AES‑GCM 密文；密钥 = 口令派生 KEK（与后端口令一致时）或 IndexedDB 设备随机密钥；解密失败显式报错。
  - 离线导出同构：带 HMAC `integrity`；可选口令加密与后端一致可互通。
  - 离线删除 = 加密擦除（清本地密钥/盐映射，标记不可恢复），绝不保留影子副本。

### T4 — 前端安全 UI：向导密钥步骤 + 设置页数据安全区 + 安全控制器（P0‑2 / P0‑3 / P1‑1 / P2‑2）

- **源文件**：
  - `frontend/security.js`【新，`SecurityController` 编排 `/security/*` 与 `FrontendCrypto`，暴露 `status`/`unlock`/`setPassphrase`/`rotateKey`/`erase`/`retention`，统一诚实报错】
  - `frontend/setup-wizard.js`【改，新增「保护你的数据」步骤（设备绑定 / 设备绑定+口令，默认不强制口令，PRD §6.1）；提交落 `/security/passphrase` 或 `ensure`】
  - `frontend/settings.js`【改，「数据与隐私安全」区（加密状态/算法/密钥来源披露 P2‑2、保留策略 P1‑1、导出完整性默认开+可选口令、删除加密擦除确认 §6.4、口令/轮换入口）】
  - `index.html`【改，引 `crypto.js`/`security.js`；新增向导数据步骤容器、设置页「数据与隐私安全」区、加密擦除确认弹窗、口令解锁弹窗 §6.5】
  - `app.js`【改，`bootSecurity()` 注入 `SecurityController`；`routeSecurity(action)`；`/security/*` 错误诚实呈现；加密擦除重置后重走向导】
- **依赖**：T2, T3
- **优先级**：P0
- **验收点**：
  - 首次向导含「设备绑定 / 设备绑定+口令」选择（默认不强制口令，PRD §6.1）；提交落后端 `/security/passphrase`（或仅 `ensure`）。
  - 设置页明示加密开关/算法/密钥来源（诚实披露 P2‑2）；保留策略可改（P1‑1，默认 fullHistory 30 天、自动清理开）；删除 = 加密擦除确认（PRD §6.4）。
  - `/security/*` 非 2xx → 显式报错（§6.5 诚实报错），绝不静默降级；口令模式未解锁 → 弹出口令解锁框。

### T5 — 安全复核与验证工具（贯穿 P0‑1~P0‑5，QA）

- **源文件**：
  - `scripts/verify_export.py`【新，零依赖校验导出包 HMAC 完整性（P0‑5 校验入口）；失败提示「文件可能被篡改」】
  - `backend/tests/test_crypto_store.py`【新，篡改/nonce 重用/HMAC 失败阻断/密钥文件权限 `0o600`/加密擦除不可恢复 测试】
  - `frontend/tests/crypto.test.mjs`【新，AES‑GCM 往返/HMAC/口令派生/解密失败显式报错 测试】
- **依赖**：T1, T2, T3
- **优先级**：P1
- **验收点**：
  - 篡改密文/hamc → 解密失败抛 `DecryptionError`；nonce 重用被复用检测/禁止；导出包 HMAC 校验失败提示「文件可能被篡改」。
  - 密钥文件权限为 `0o600`；加密擦除后旧密文不可解密验证（P2‑5）。
  - 所有自研构造通过 §1.3 安全复核要点（标注于 `crypto_store.py` 头部）。

---

## 6. 依赖包列表（应为空）

| 包 | 用途 | 状态 |
| --- | --- | --- |
| （无） | 后端仅 Python 3.13 标准库（`hashlib`/`secrets`/`hmac`/`base64`/`os`/`json`/`stat`/`struct`）；前端仅原生 JS + 浏览器 Web Crypto（`crypto.subtle` 为原生能力）+ 浏览器 `IndexedDB`。前端测试用 Node 内置 `node:test`+`node:assert`（零第三方）。**不引入 `cryptography` / React / Vite / 构建工具**（Lead 决策 #1）。 | 零新增第三方依赖 |

**复用的既有模块（不重写）：**
- 后端：`ConsentLedger`/`DeviceTrustLedger`/`MemoryExporter`/`PolicyVersion`/`DeviceTrustLedger`（仅增强落盘形态）；`server.py` 既有 `/memory/*`、`/consents`、`/device/*`、`/policy` 端点（签名不变）。
- 前端：`app.js` 既有 `apiFetch`/`checkBackend`/`state`；阶段 6 模块 `LocalStateStore`/`DataControls`/`SetupWizard`/`SettingsView`/`DisclosureHelper`（仅增强，不重构其既有职责）。

---

## 7. 共享知识（跨文件约定，供工程师实现）

1. **信封格式（全项目统一）**：`version|kdf|salt|nonce|hmac|ciphertext`。各段除 `version`/`kdf` 为 ASCII 标签外，`salt`/`nonce`/`hmac`/`ciphertext` 均为 **base64 标准字母表**（不含 `|`），故以 `|` 分割安全。`version="1"`，`kdf` 对设备 MK 加密为 `"none"`、对口令派生为 `"pbkdf2-sha256:200000"`。
2. **AAD 与 HMAC**：`AAD = version + "|" + kdf + "|" + b64(salt) + "|" + b64(nonce) + "|" + b64(ciphertext)`；`hmac = HMAC‑SHA256(mac_key, AAD.encode())`。**校验顺序：先 HMAC 校验通过，再解密**（Encrypt‑then‑MAC）。
3. **密钥派生（自研构造，须与 §1.3 一致）**：给定 MK(32B)，`enc_key = HMAC‑SHA256(MK, b"aead-enc")[:32]`，`mac_key = HMAC‑SHA256(MK, b"aead-mac")[:32]`。流密码块 `i`：`K_i = HMAC‑SHA256(enc_key, nonce ‖ struct.pack(">Q", i))`（32B），拼接后截断至明文长度；`ciphertext = plaintext XOR keystream`。**此构造非 AES‑GCM，强度受限，仅用于本地 at‑rest。**
4. **口令包裹参数**：`PBKDF2‑HMAC‑SHA256(passphrase, salt=secrets.token_bytes(16), iterations=200000, dklen=32)` → KEK；MK 经 `CryptoStore.encrypt(MK, KEK, salt, "pbkdf2-sha256:200000")` 包裹存盘；**口令本身绝不落盘**。
5. **错误类型（新增于 `services/exceptions.py`）**：`DecryptionError(ValueError)`（HMAC 校验失败/篡改/密钥错，映射 500）；`KeyLockedError(DecryptionError)`（口令模式未解锁，映射 423）。`load_state`/账本加载统一捕获，前端显式报错（§6.5），**绝不回退明文、绝不静默**。
6. **密钥文件权限**：`runtime-data/keys/master.key` 文件权限 `0o600`，目录 `0o700`；MK 仅在进程内存缓存（口令模式下未解锁前返回 `locked`）；覆写擦除用随机字节多遍 best‑effort。
7. **前端一致性**：前端 AES‑GCM(256) 密钥 = 口令派生 KEK（PBKDF2 同参数）或 IndexedDB 设备随机密钥；在线/离线同策略，导出包同构可互通（后端信封与前端 `wrapExport` 格式对齐）。
8. **加密擦除定义**：覆写 `master.key`（随机字节）+ `unlink` 密钥与 `state.json`/`consents.json`/`device_trust.json`；MK/盐销毁后既有密文不可解密；**绝不保留影子副本/交换区副本**。`POST /security/erase` 为唯一执行入口，须强确认（§6.4）。
9. **复用权威来源（硬红线）**：加密是对存储形态的增强，不新建平行状态；记忆仍走 `/memory/*`、同意仍走 `consent_ledger`、设备信任仍走 `device_pairing`、政策仍走 `policy_version`；仅新增运维类 `/security/*` 端点。
10. **导出完整性**：`memory.export.v1` 恒加 `integrity`（HMAC，key=MK）；提供 `POST /security/verify-export` 与 `scripts/verify_export.py` 校验入口，校验失败明确提示「文件可能被篡改」。可选 `encrypted` 包（口令 KEK 加密）用于备份/转移防明文泄露。
11. **加载顺序（index.html，在 `local-state.js` 后、`app.js` 前）**：`crypto.js` → `security.js` → （既有 `setup-wizard.js`/`consent.js`/`disclosure.js`/`local-state.js`/`device-pairing-ui.js`/`data-controls.js`/`settings.js`）→ `app.js`。新模块挂 `window.FrontendCrypto` / `window.SecurityController`。
12. **诚实披露基线**：未加密（不应发生）须显式标注风险，不伪装；算法标签后端=`stdlib-aead-v1`、前端=`AES-GCM-256`；任何解密/解锁失败均显式报错（§6.5 三选项：重新输入口令 / 重置安全擦除并重设）。

---

## 8. 待明确事项（架构师认为仍需 Lead 注意的点）

1. **【已设计·仅记录】口令模式下的「解锁」UX**：默认不强制口令（决策 #2），但一旦用户选了「设备+口令」，服务端重启后首访数据须先解锁（返回 423 → 前端弹出口令框，§6.5）。这要求用户每次重启后输入一次口令——对桌面原型可接受（类密码管理器）。若 Lead 认为体验过重，可改为「口令仅用于导出加密包、设备 MK 仍独立落盘」，但会削弱「口令保护全部数据」的语义。当前设计采用前者（口令包裹 MK），请确认。
2. **【已设计·仅记录】`DELETE /memory/full-history` 与 `/security/erase` 的边界**：前者=清对话记忆（摘要+完整历史，重加密覆盖残留），后者=销毁密钥的彻底加密擦除。两者语义分离、不混淆，对应 UI 的「删除对话记忆」与「删除我的数据（加密擦除）」。请确认此二分符合预期。
3. **【轻量·可延后】P1‑4 存储态伪名化**：本设计仅在导出层保留既有匿名化（稳定哈希+昵称丢弃），「存储态伪名化」作为可选轻量开关（默认关）留待打磨，不在 T1–T5 强制实现。若 Lead 要求本阶段即落，可并入 T2 增加一个 `state` 标记位。
4. **【已确认·不引入】P2‑1 / P2‑4**：设备真实 challenge‑response 握手、恢复码均本阶段不做（决策 #8/#9），保持零后门与最小改动。

---

## 9. 任务依赖图（Mermaid graph）

```mermaid
graph TD
    T1[T1 后端加密原语+密钥管理] --> T2[T2 后端存储加密接线+账本+擦除+导出]
    T1 --> T3[T3 前端本地存储加密+导出完整性]
    T2 --> T4[T4 前端安全UI:向导密钥+设置安全区+控制器]
    T3 --> T4
    T1 --> T5[T5 安全复核与验证工具]
    T2 --> T5
    T3 --> T5
```

> 注：T1 为密码学根（定义信封/派生/错误类型，§7 共享知识）；T2/T3 可并行（后端/前端各沿自身技术栈）；T4 依赖 T2+T3 的端点与前端 crypto 就绪；T5 为 QA 安全复核，依赖 T1–T3 产出。任务总数 = 5（T1–T5），符合 ≤5 上限，每组 ≥3 文件、按功能层分组。
