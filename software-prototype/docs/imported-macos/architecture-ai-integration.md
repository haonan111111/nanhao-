# 架构设计：真实 AI Provider 接入增量（LLM / ASR / TTS）

| 项 | 内容 |
|---|---|
| 文档版本 | architecture-ai-integration.v1 |
| 对应 PRD | `docs/prd-ai-integration.md`（prd-ai-integration.v1） |
| 角色 | 高见远（Gao）· 架构师 |
| 范围 | `software-prototype/backend/`（`services/` + `server.py`），不改动硬件适配器 |
| 硬约束 | （C1）不许静默降级；（C2）UI 显式披露 mock/real；（C3）密钥仅来自环境变量/`.env`，状态上报只列变量名、不打值 |
| 交付形态 | 设计文档（无实现代码） |

---

## 0. 代码现状核查（按真实文件，非假设）

架构师已逐文件核对，关键结论如下：

- `services/providers/doubao.py`：**已是完整的真实 LLM 实现**（stdlib `urllib`，OpenAI 兼容语义；`DoubaoProviderError(RuntimeError)`；缺配置 `_validate_config()` 抛错；HTTP/网络错误透传）。P0-1 仅验证/可选补全。
- `services/providers/factory.py`：`mock`/`doubao` 双分支 + 未知名 `raise ValueError`。**这是 ASR/TTS factory 要对齐的范式。**
- `services/asr/base.py`、`services/tts/base.py`：`ASRProvider`/`TTSProvider` Protocol + `normalize_asr_result`/`normalize_tts_result` 已就绪，签名与字段已稳定。
- `services/asr/factory.py`、`services/tts/factory.py`：目前仅 `mock` 分支 + `raise ValueError`，**无 real 分支**（P0-4 补齐）。
- `services/provider_status.py`：`PROVIDER_SPECS` 只有 `llm.doubao` 是 `real`；`asr`/`tts` 下只有 `mock`（P0-6 补齐）。
- `services/dialogue.py:204-241`：已对 **LLM 与 TTS** 实现「real 抛错、mock 才回退」守卫（即 `if provider.name != "mock": raise`）。
- `server.py:192-241` `handle_asr_transcribe`：**已含 ASR 的 real-or-raise 守卫**（line 219-230：`if provider.name != "mock": return 503, provider_runtime_error_payload(...)`），但 `/session/voice-message` 经由它复用，落点一致。

### 0.1 核查发现的两个真实缺陷（必须在本增量修正）

> 这些与 PRD 第 6 节「衔接点」描述略有出入：PRD 称 ASR 守卫「尚未应用同规则」，实际已应用，但**实现方式存在脆弱性**。

**缺陷 A — mock 的 `name` 不一致导致守卫行为分裂。**
- `MockLLMProvider.name = "mock"`
- `MockTTSProvider.name = "mock_tts"`
- `MockASRProvider.name = "mock_asr"`

守卫用的是 `if provider.name != "mock": raise`。结果：
- LLM 守卫：mock 名恰为 `"mock"` → 失败才回退 mock（符合预期）。
- TTS 守卫（`dialogue.py:233`）：`"mock_tts" != "mock"` 为 **True** → 一旦 mock TTS 抛错会**直接 raise 而非回退**（行为偏离预期，但 mock 极少失败，隐患潜伏）。
- ASR 守卫（`server.py:220`）：`"mock_asr" != "mock"` 为 **True** → 返回 503，导致 line 223-230 的 `MockASRProvider()` 回退分支**成为死代码**。

**修正方案（贯穿 P0-5）**：不再用字符串 `name` 判断身份，改为每个 provider 暴露类属性 **`is_real: bool`**（`Mock*Provider.is_real = False`，`Doubao*Provider.is_real = True`）。守卫统一用 `if provider.is_real: raise / 503`，彻底消除字符串脆弱性。

**缺陷 B — 守卫在 `get_asr_provider()` / `get_tts_provider()` 工厂抛错时引用未定义 `provider`。**
`server.py:211-220` 在 `try` 内先 `get_asr_provider()`，若工厂抛 `ValueError`（未知 provider），`except` 中 `provider.name` 会 `NameError`。虽当前除 `mock` 外无分支不会触发，但 P0-4 加入 `doubao` 分支后工厂不再轻易抛错（构造不校验配置），风险低；仍建议守卫先捕获 `provider` 绑定，或在守卫前做工厂调用与调用分离。本设计在 P0-5 中给出健壮写法。

---

## 1. 实现方案 + 框架选型

### 1.1 选型结论

- **仅用 Python 标准库 `urllib`**（与现有 `providers/doubao.py` 完全一致）。**不引入 `requests`、不引入异步框架。**
  - 理由：与现状风格统一、零新依赖、便于在受限原型/设备环境运行；`doubao.py` 已证明 stdlib 足以覆盖「POST JSON + 错误透传」。
- **新增 provider 复用 `DoubaoProvider` 的形态**：`__init__` 从 `AI_COMPANION_DOUBAO_*_*` 读配置；`_validate_config()` 缺配置即抛；`_post_*()` 用 `urllib.request` 并 catch `HTTPError`/`URLError` 透传为 `*ProviderError`；返回 `normalize_*()`。
- **错误类型**：新增 `DoubaoASRProviderError(RuntimeError)` 与 `DoubaoTTSProviderError(RuntimeError)`，与现有 `DoubaoProviderError` 一致，便于守卫按类型识别与日志/状态上报。
- **不支持「静默降级」**：任何 real provider 调用失败 → 抛错 → 守卫映射为 `503`/`4xx`；`ALLOW_MOCK_FALLBACK` 开启时**仅**允许显式标注后的 mock 回退（C1 的例外，须在 UI 披露，见 §5/P0-5）。

### 1.2 ASR 真实传输决策（Volcengine 字节，Q1 已拍板统一 doubao）

- **目标形态（P0，Q3=非流式）**：`audio_base64` 一次性上传 → 返回文本。最契合 **Volcengine「一句话识别」HTTP 一次性接口**（非 WebSocket）。
- **落点（以字节文档为准，本增量做到结构完整、错误透明，真实联调待密钥）**：
  - 鉴权：Volcengine ASR 用 `app_id` + `access_key`/`secret_key` 经 **HMAC-SHA256 签名生成 `token`**（标准库 `hmac`/`hashlib` 即可实现，无需新依赖）。
  - 请求体：`audio`（base64 或二进制）、`format`、`sample_rate`、`language`。
  - 响应体：识别文本 + 置信度 + 时长。
  - 文档落点标注在 `asr/doubao.py` 的 `_sign_request()` 与 `_transcribe_http()` 处，明确「此处字段名/端点以 Volcengine 最新文档校准」，避免硬编码臆测。
- **风险与降级路径**：若字节**仅**提供 WebSocket 实时识别（stdlib 无 WS 客户端），则有两种选择，本设计**默认走 HTTP 一次性接口**；若证明不可行，则作为 **P2 决策**：(a) 引入 `websocket-client` 依赖并申报；或 (b) 改用「录音文件转写」异步 HTTP（提交+轮询）。该决策点写入 §8 待确认事项，不影响 P0 结构。

### 1.3 TTS 真实传输决策（Volcengine，统一 doubao）

- **目标形态（P0，Q3=非流式）**：`text/voice/emotion` → 返回**音频元数据**（`audio_base64` + `mime_type` + `duration_ms`），前端/设备按现有 `audio_tts` 命令消费。
- **落点**：Volcengine「大模型语音合成」HTTP（提交+查询 或 同步）接口；鉴权用 `app_id` + `access_key`/`secret_key`（或 `token`）+ `cluster` + `voice_type`。
  - `emotion` 映射到 Volcengine 的「情感/音色」相关参数（如支持），不支持则忽略并保留在 `normalize_tts_result.emotion` 用于 UI 标注，不阻断。
  - 返回音频字节 → `base64` 编码填入 `audio_base64`，`mime_type` 取实际格式（如 `audio/mpeg`）。
- 文档落点同样标注在 `tts/doubao.py`。

---

## 2. 文件清单（相对 `software-prototype/`）

### 2.1 新增

| 文件 | 作用 |
|---|---|
| `backend/services/asr/doubao.py` | `DoubaoASRProvider`（`transcribe` + 签名 + HTTP + 归一），`DoubaoASRProviderError` |
| `backend/services/tts/doubao.py` | `DoubaoTTSProvider`（`synthesize` + 签名 + HTTP + 归一），`DoubaoTTSProviderError` |
| `backend/tests/test_asr_doubao.py` | ASR doubao：配置校验、签名占位、工厂接线、错误透传（mock server 回放） |
| `backend/tests/test_tts_doubao.py` | TTS doubao：同上 |

### 2.2 修改

| 文件 | 修改点 |
|---|---|
| `backend/services/asr/factory.py` | 增加 `doubao` 分支返回 `DoubaoASRProvider()`；未知名 `raise ValueError`（对齐 `providers/factory.py`） |
| `backend/services/tts/factory.py` | 增加 `doubao` 分支返回 `DoubaoTTSProvider()`；未知名 `raise ValueError` |
| `backend/services/provider_status.py` | `PROVIDER_SPECS` 补 `asr.doubao`、`tts.doubao` 的 `required_config` + `real: True` |
| `backend/services/asr/mock.py` | 增加类属性 `is_real = False` |
| `backend/services/tts/mock.py` | 增加类属性 `is_real = False` |
| `backend/services/providers/mock.py` | 增加类属性 `is_real = False` |
| `backend/services/asr/doubao.py` / `tts/doubao.py` | 类属性 `is_real = True` |
| `backend/services/asr/base.py` / `tts/base.py` | 在 Protocol docstring 约定 `is_real: bool` 为必需类属性（Protocol 不强制，仅文档约束） |
| `backend/server.py` | `handle_asr_transcribe` 守卫改用 `is_real`；接入 `ALLOW_MOCK_FALLBACK` 分支（§5）；修正缺陷 B |
| `backend/dialogue.py` | LLM/TTS 守卫由 `name != "mock"` 改为 `is_real`（修正缺陷 A），并接入 `ALLOW_MOCK_FALLBACK`（§5） |
| `backend/.env.example` | 增加 ASR/TTS doubao 配置段 + `AI_COMPANION_ALLOW_MOCK_FALLBACK`；注释「真实 .env 不入库」 |
| `backend/tools/provider_probe.py` | 扩展 ASR/TTS 探针（复用 LLM 探针退出码语义：0 ready / 2 缺配置 / 3 需显式允许网络 / 4 真实调用失败） |
| `scripts/Probe-Provider.ps1`、`scripts/Check-Providers.ps1` | 扩展覆盖 ASR/TTS（P1-4） |
| `backend/tests/test_api_provider_status.py` | 断言 `asr.doubao`/`tts.doubao` 的 `is_mock/status/missing_config/can_claim_real_ai` |
| `backend/tests/test_provider_probe.py` | 增加 ASR/TTS 探针用例（P1-4） |
| `backend/tests/test_api_asr.py` | 适配 `is_real` 与 `debug.mock_fallback` 字段断言 |

---

## 3. 数据结构 / 接口

### 3.1 Provider Protocol（现有，本增量仅补充 `is_real` 约定）

| Protocol | 方法签名 | 关键约定 |
|---|---|---|
| `ASRProvider`（`asr/base.py`） | `transcribe(*, audio_base64: str\|None, text: str, language: str, audio_format: str, sample_rate: int\|None) -> dict` | 返回经 `normalize_asr_result` 的 dict；类属性 `is_real: bool` |
| `TTSProvider`（`tts/base.py`） | `synthesize(*, text: str, voice: str, emotion: str) -> dict` | 返回经 `normalize_tts_result` 的 dict；类属性 `is_real: bool` |
| `LLMProvider`（`providers/base.py`，已存在） | `generate(*, text, nickname, persona, summary_memory) -> dict` | `is_real: bool`（建议补类属性） |

### 3.2 真实实现形态（伪签名，非实现代码）

```text
class DoubaoASRProvider:            # asr/doubao.py
    name    = "doubao"
    is_real = True
    # 配置（仅 env）：
    app_id, access_key, secret_key, cluster, api_base, timeout
    transcribe(*, audio_base64, text, language, audio_format, sample_rate) -> dict:
        _validate_config()              # 缺任一 required_config -> DoubaoASRProviderError(列缺失变量名)
        token = _sign_request()         # HMAC-SHA256(access_key, secret_key)  # 落点：Volcengine 文档
        raw   = _post_audio(token, ...) # urllib；HTTPError/URLError -> DoubaoASRProviderError(透传)
        text_out = _extract_text(raw)   # 解析响应；结构不符 -> DoubaoASRProviderError
        return normalize_asr_result({text, language, confidence, duration_ms,
                                     provider="doubao", mode="real",
                                     audio_format, sample_rate})

class DoubaoTTSProvider:            # tts/doubao.py
    name    = "doubao"
    is_real = True
    app_id, access_key, secret_key, cluster, voice, api_base, timeout
    synthesize(*, text, voice, emotion) -> dict:
        _validate_config() -> DoubaoTTSProviderError
        token = _sign_request()
        audio_bytes = _post_synth(token, text, voice, emotion)  # urllib；错误透传
        return normalize_tts_result({mode:"real", text, voice, emotion,
                                     audio_base64=b64(audio_bytes), mime_type,
                                     duration_ms, provider="doubao"})
```

### 3.3 错误类型

| 类型 | 基类 | 触发 |
|---|---|---|
| `DoubaoProviderError` | `RuntimeError` | LLM 缺配置/HTTP/网络/契约不符（已存在） |
| `DoubaoASRProviderError` | `RuntimeError` | ASR 缺配置/签名失败/HTTP/网络/响应解析失败（新增） |
| `DoubaoTTSProviderError` | `RuntimeError` | TTS 同上（新增） |
| `ProviderContractError` | `ValueError` | LLM 回复缺字段（已存在，ASR/TTS 类比可在 P2 引入契约校验） |

> ASR/TTS 错误**绝不**携带密钥值；`provider_status` 与探针只列 `missing_config` 变量名（C3）。

### 3.4 `normalize_*` 结果结构（现状，本增量不改字段）

- ASR：`text / language / confidence / duration_ms / provider / mode / audio_format / sample_rate`
- TTS：`mode / text / voice / emotion / audio_url / audio_base64 / mime_type / duration_ms / provider`

---

## 4. 调用流程（Mermaid）

### 4.1 ASR 转录请求：client → factory → doubao ASR → normalize

```mermaid
sequenceDiagram
    actor Client
    participant Srv as server.py /asr/transcribe
    participant Gate as provider_unavailable_payload(asr)
    participant Fac as get_asr_provider()
    participant Dou as DoubaoASRProvider
    participant Norm as normalize_asr_result

    Client->>Srv: POST {audio_base64, language, audio_format, sample_rate}
    Srv->>Gate: 配置就绪门禁(status==ready?)
    alt not_ready 且 ALLOW_MOCK_FALLBACK=off
        Gate-->>Client: 503 provider_not_ready (missing_config 仅列变量名)
    else 允许继续
        Srv->>Fac: 返回 DoubaoASRProvider(is_real=True)
        Srv->>Dou: transcribe(...)
        Dou->>Dou: _validate_config() 缺配置→DoubaoASRProviderError
        Dou->>Dou: _sign_request() HMAC token（落点：Volcengine）
        Dou->>Dou: _post_audio() urllib HTTP
        Dou->>Norm: normalize_asr_result({mode:"real",provider:"doubao",...})
        Norm-->>Srv: transcript
        alt 调用失败 且 ALLOW_MOCK_FALLBACK=on
            Srv->>Mock: MockASRProvider.transcribe()
            Srv-->>Client: 200 + debug.fallback_error + debug.mock_fallback=true
        else 调用失败 且 ALLOW_MOCK_FALLBACK=off
            Srv-->>Client: 503 provider_request_failed（无 mock 内容）
        end
    end
```

### 4.2 dialogue 中 LLM / TTS / ASR 的 real-or-raise 守卫（统一 `is_real`）

```mermaid
flowchart TD
    A[handle_session_message / handle_asr_transcribe] --> B[get_*_provider(): provider]
    B --> C{try provider.method(...)}
    C -- 成功 --> D[使用 result（mode=real/mock 如实）]
    C -- 异常 exc --> E{provider.is_real?}
    E -- false mock --> F[debug.fallback_error= sanitized(exc)<br/>复用 Mock*Provider（原型韧性）]
    E -- true real --> G{ALLOW_MOCK_FALLBACK?}
    G -- off --> H[raise / 返回 503<br/>（绝不出现 mock 内容，满足 C1）]
    G -- on --> I[debug.fallback_error= sanitized(exc)<br/>debug.mock_fallback=true<br/>复用 Mock*Provider（显式标注降级）]
    F --> D
    I --> D
```

> `debug.mock_fallback=true` 是 C2「显式披露」的机器可读信号，前端据此强提示「已降级至模拟」。

---

## 5. 关键设计：real-or-raise 守卫 + `ALLOW_MOCK_FALLBACK`（P0-5）

统一规则（三个 provider 一致，借 `is_real` 消除缺陷 A）：

1. **real provider 调用成功** → 正常返回，`mode=real`，`source=doubao`。
2. **real provider 调用异常** 且 `AI_COMPANION_ALLOW_MOCK_FALLBACK != "true"` → **抛错/返回 503**，`debug.fallback_error` 为空（不混入任何 mock 内容）。满足 C1。
3. **real provider 调用异常** 且 `AI_COMPANION_ALLOW_MOCK_FALLBACK == "true"` → 回退 `Mock*Provider`，设置：
   - `debug.fallback_error = "<ErrType>: <sanitized msg>"`（不含密钥）
   - `debug.mock_fallback = true`（新增，UI 强制披露「已降级至模拟」）
   - `mode` 由 `normalize_*` 自然为 `mock`
4. **mock provider 调用异常** → 同 3 的披露式回退（原型韧性，不影响生产语义）。

**配置就绪门禁（`provider_unavailable_payload`）与运行时失败是两个层面**：
- 门禁在「选中 real 但 `missing_config` 非空」时返回 503（C1 的「缺密钥即报错」）。
- `ALLOW_MOCK_FALLBACK=on` 时，**门禁也放宽**：允许以 mock 继续并标注（仅当用户显式开启，符合 Q6 拍板）。`off` 时门禁严格 503。

**`can_claim_real_ai` 不受影响**：只要任一 real 未 `ready`，即为 `false`；回退期间 `mode=mock` + `mock_fallback=true`，UI 横幅照常显示（C2）。

---

## 6. 任务列表（有序、含依赖、按实现顺序）

> 前缀 `P0/P1` 对应 PRD。DAG：T1→T2 表示 T2 依赖 T1。

| # | 任务 | 对应 PRD | 依赖 | 产出/验收 |
|---|---|---|---|---|
| T1 | `asr/doubao.py`：实现 `DoubaoASRProvider`（`transcribe`、HMAC 签名占位、urllib HTTP、错误透传、`is_real=True`） | P0-2 | — | 模块可 import；配置校验/错误透传单测 |
| T2 | `tts/doubao.py`：实现 `DoubaoTTSProvider`（`synthesize`、签名占位、urllib HTTP、错误透传、`is_real=True`） | P0-3 | — | 同上 |
| T3 | `asr/factory.py`、`tts/factory.py` 增加 `doubao` 分支 + 未知名 `raise ValueError` | P0-4 | T1,T2 | 工厂返回真实实现；未知名抛错 |
| T4 | `provider_status.py` 补 `asr.doubao`/`tts.doubao` 的 `required_config` + `real:True` | P0-6 | — | `build_provider_status` 对 ASR/TTS 输出准确 `is_mock/status/missing_config/can_claim_real_ai` |
| T5 | mock 三个 provider 增加 `is_real=False`；`base.py` 文档约定 `is_real` | P0-5(前置) | — | 消除缺陷 A 的字符串脆弱性 |
| T6 | `server.py` ASR 守卫改用 `is_real` + 接入 `ALLOW_MOCK_FALLBACK`（修正缺陷 B） | P0-5 | T3,T4,T5 | `/asr/transcribe`、`/session/voice-message` 缺配置→503；开启回退→标注 |
| T7 | `dialogue.py` LLM/TTS 守卫改用 `is_real` + 接入 `ALLOW_MOCK_FALLBACK` | P0-5 | T5 | LLM/TTS 同规则；修正 TTS mock 名不一致 |
| T8 | `.env.example` 增加 ASR/TTS doubao 段 + `AI_COMPANION_ALLOW_MOCK_FALLBACK` 注释 | P1-1 | T1,T2 | 配置样例可复制 |
| T9 | 单测：`test_asr_doubao.py`、`test_tts_doubao.py`（配置校验/工厂接线/错误透传/mock server 回放） | P0-2/3 | T1,T2,T3 | 覆盖「缺配置抛错」「HTTP 失败透传」「工厂 doubao 分支」 |
| T10 | 扩展 `test_api_provider_status.py`、`test_api_asr.py` 适配新字段 | P0-6/P0-5 | T4,T6 | 断言 `asr.doubao`/`tts.doubao` 状态与 `mock_fallback` |
| T11 | `tools/provider_probe.py` + `Probe-Provider.ps1`/`Check-Providers.ps1` 扩展 ASR/TTS（退出码语义复用） | P1-4 | T1,T2,T4 | 探针覆盖三层；不泄露密钥 |
| T12 | 前端 Provider 状态面板 + 连接测试入口（显式 mock/real 标签、`mock_fallback` 披露、`can_claim_real_ai` 横幅） | P1-3 | T4,T6,T7 | UI 强制披露（C2） |

**实现顺序建议**：`T1,T2` 并行 → `T3,T4,T5` 并行 → `T6,T7` → `T8` → `T9,T10` → `T11` → `T12`（前端可与后端并行，最后联调）。

---

## 7. 依赖包清单

| 包 | 用途 | 决策 |
|---|---|---|
| Python 标准库（`urllib`/`hmac`/`hashlib`/`json`/`os`） | HTTP 调用、Volcengine 签名 | **唯一依赖，零新增** |
| `requests` | — | **不引入**（与 `doubao.py` 风格统一，零新依赖） |
| `websocket-client` | ASR 流式 WS | **本期不引入**；若字节仅提供 WS 实时识别，作为 P2 决策（见 §8） |

---

## 8. 共享知识（跨文件约定）

1. **环境变量前缀统一 `AI_COMPANION_*`**；密钥**只**从环境变量/`.env` 读，绝不硬编码（C3）。
2. **配置读取模式**（复制 `providers/doubao.py`）：`os.environ.get("AI_COMPANION_DOUBAO_ASR_*", "").strip()`；`timeout` 取自 `AI_COMPANION_DOUBAO_*_TIMEOUT`（默认 20，float）。
3. **`normalize_*` 结果结构**为唯一对外契约：`asr/base.py` / `tts/base.py` 的字段顺序与类型不得任意增删（新增字段走 P2 评估）。
4. **错误类型命名**：`Doubao*ProviderError(RuntimeError)`；错误信息**只列缺失变量名/透传状态码**，绝不拼接密钥值（C3）。
5. **`is_real: bool` 类属性约定**：每个 provider 必须声明，守卫唯一判定依据（消除缺陷 A）。
6. **工厂范式**：`mock`/`doubao` 双分支 + 未知名 `raise ValueError`；**不存在隐式默认 mock**（P0-4 验收点）。
7. **密钥签名落点**：ASR/TTS 的 HMAC 签名与 HTTP 端点以 **Volcengine 官方文档**校准，代码内以注释明确标注「落点」，避免臆测字段。
8. **披露信号**：所有回退/降级必须在 `debug` 写入 `fallback_error` 与（开启回退时）`mock_fallback=true`，供前端 C2 披露。

---

## 9. 待明确事项：Q1–Q6 拍板

| 编号 | 问题 | **拍板结论（架构师建议默认值）** | 设计落点 |
|---|---|---|---|
| **Q1** | ASR/TTS 是否统一 doubao？ | **是，统一 doubao（字节 Volcengine）**。降低多账号复杂度，复用同一签名体系。 | `asr/doubao.py`、`tts/doubao.py` 均对接 Volcengine |
| **Q2** | 密钥如何分发？ | **本地 `.env`**，经安全渠道分发，绝不入库（现状已满足）。 | `.env.example` 仅留空骨架；真实 `.env` 入 `.gitignore` |
| **Q3** | 是否流式 TTS？ | **本期非流式**；流式留 P2-3。 | `synthesize` 返回完整 `audio_base64`；不为流式预留分支 |
| **Q4** | ASR 输入源？ | **沿用 `audio_base64` 入参**（与 `ASRProvider.transcribe` 签名一致）；真实麦克风留硬件阶段。 | 后端契约不变；仅采集端后续替换 |
| **Q5** | 是否加内容安全过滤层？ | **复用现有边界**（LLM system_prompt 已限中文/禁医疗）；ASR/TTS 新增内容安全作为路线图「AI 服务架构」阶段事项，不在本增量。 | 本增量不新增过滤层 |
| **Q6** | 真实失败是否允许可选 mock 回退？ | **`AI_COMPANION_ALLOW_MOCK_FALLBACK` 默认关闭**；开启时仍必须显式标注（`debug.mock_fallback=true` + UI 披露），绝不静默。 | 见 §5 守卫设计 |

### 9.1 仍需字节文档确认的技术落点（非阻塞，不影响结构）

- **ASR**：Volcengine 是否提供「一句话识别」HTTP 一次性接口；`token` 签名算法（`access_key`/`secret_key` 的 HMAC 参数与过期机制）；请求/响应字段名。
- **TTS**：「大模型语音合成」HTTP 提交/查询 vs 同步接口选择；`voice_type`/`cluster` 取值；音频格式与 `mime_type` 映射。
- 若 ASR 仅靠 WebSocket：触发 §1.2 的 P2 依赖决策（`websocket-client` 引入申报）。

---

## 10. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 字节 ASR 仅 WebSocket，stdlib 无 WS 客户端 | P0-2 无法纯 stdlib 联调 | §1.2 默认走 HTTP 一次性接口；不可行则 P2 申报 `websocket-client` |
| 无密钥无法真连 | 联调测试面受限 | 本增量可测面：配置校验、错误透传、工厂接线、状态上报（均已纳入 T9/T10） |
| 守卫字符串判断脆弱（缺陷 A） | mock 回退行为分裂 | T5 引入 `is_real`，T6/T7 统一守卫 |
| 工厂抛错时 `provider` 未绑定（缺陷 B） | `NameError` 掩盖真实错误 | T6 守卫先绑定 `provider` 再 try |
| 密钥误打印 | 违反 C3 | 错误信息与状态上报只列变量名；单测断言响应体不含密钥值（沿用 `test_provider_probe.py` 的 `assertNotIn` 模式） |
