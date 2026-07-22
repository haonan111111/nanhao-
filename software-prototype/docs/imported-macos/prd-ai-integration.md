# 增量 PRD：真实 AI Provider 接入（LLM / ASR / TTS）

| 项 | 内容 |
|---|---|
| 文档版本 | prd-ai-integration.v1 |
| 对应路线图 | PRODUCT_ROADMAP「阶段 2：Real AI provider integration」 |
| 角色 | 许清楚（Xu）· 产品经理 |
| 范围 | 软件原型 `software-prototype/`，不改动硬件适配器 |
| 硬约束 | 不许静默降级；UI 显式披露 mock/real；隐私/安全策略层可见 |

---

## 1. 本增量目标

**把当前软件原型中 mock 的 LLM / ASR / TTS 三层替换为可配置的真实 AI provider（首选 doubao/字节 Volcengine），保持 Provider 抽象与按配置切换，密钥配置驱动、绝不硬编码，且任何缺失密钥或调用失败都必须显式报错、不得静默回退到 mock。**

### 成功标准（Acceptance Criteria）
1. 配置 `AI_COMPANION_LLM_PROVIDER=doubao` 且密钥齐全时，真实 LLM 可端到端生成符合 `REQUIRED_REPLY_FIELDS` 的回复；缺密钥或调用失败则返回明确的非 2xx 错误（不回退 mock）。
2. 配置真实 ASR（如 doubao）时，音频输入可转写成文本；缺配置或调用失败显式报错。
3. 配置真实 TTS（如 doubao）时，文本可合成为可播放音频元数据；缺配置或调用失败显式报错。
4. `GET /providers/status` 正确上报每个 provider 的 `is_mock` / `status` / `can_claim_real_ai`，UI 明确披露当前是 mock 还是 real。
5. factory 严格按配置切换 real/mock；遇到不支持的 provider 名称直接抛错（现状 `factory.py` 已是此行为），不存在隐式默认成 mock。

---

## 2. 用户故事

### 2.1 开发者集成视角
- **作为后端开发者**，我希望在 `backend/services/asr/` 与 `backend/services/tts/` 下分别新增 `doubao.py`，实现 `ASRProvider` / `TTSProvider` Protocol（见 `asr/base.py`、`tts/base.py`），并让 `factory.py` 在 `provider_name == "doubao"` 时返回真实实现、其余名称抛 `ValueError`，以便我能在不改动 HTTP 路由与 session 协议的前提下接入真实服务。
- **作为运维/集成工程师**，我希望通过 `.env` 或环境变量配置 `AI_COMPANION_DOUBAO_*`，并且 `Check-Providers.ps1` / `Probe-Provider.ps1` 能校验 ASR/TTS 的就绪与连通（当前脚本仅覆盖 LLM），以便我在上线前确认配置完整、网络可达。

### 2.2 测试人员验证视角
- **作为 QA**，我希望 `GET /providers/status` 在「选了 real 但缺密钥」时返回 `status=not_ready` 且 `missing_config` 列出缺失项，且 session 调用返回 `503`（而非 200 + mock 内容），以便我能用自动化断言验证「不许静默降级」。
- **作为 QA**，我希望有一个「连接测试」按钮，对选中的 ASR/TTS/LLM 分别发起一次安全探针（不返回密钥明文），并在 UI 上以绿/黄/红三态展示，以便我做回归与验收。

### 2.3 终端用户体验视角
- **作为用户**，我希望设备/前端界面在右上角清晰标注「AI：真实(doubao) / 模拟」以及 ASR、TTS 各自状态，以便我明确知道当前对话是否在用真实 AI。
- **作为用户**，当真实 AI 因密钥缺失或网络失败而无法服务时，我希望看到明确、可读的错误提示（如「语音识别服务暂不可用，请检查配置」），而不是设备假装听懂了用 mock 应答糊弄我。

---

## 3. 需求池

### P0（必须，达成增量目标的核心）

| 编号 | 需求 | 说明 / 落点 |
|---|---|---|
| P0-1 | **LLM doubao 真实实现并连通** | `providers/doubao.py` 已预留（OpenAI 兼容语义、标准库实现、`validate_reply_contract` 校验 + `normalize_reply` 归一）。需补充：流式可选、错误透传。确保 `generate()` 在缺密钥时抛 `DoubaoProviderError`，在契约不符时抛 `ProviderContractError`。 |
| P0-2 | **真实 ASR 实现** | 新增 `asr/doubao.py` 实现 `ASRProvider.transcribe()`：输入 `audio_base64`/`audio_format`/`sample_rate`，返回 `normalize_asr_result(...)` 规范字段（`text/language/confidence/duration_ms/provider/mode/...`）。遵循 `asr/base.py` 契约；缺配置/调用失败显式抛错。 |
| P0-3 | **真实 TTS 实现** | 新增 `tts/doubao.py` 实现 `TTSProvider.synthesize()`：输入 `text/voice/emotion`，返回 `normalize_tts_result(...)`（`audio_url`/`audio_base64`/`mime_type`/`duration_ms`/`provider`/`mode`）。缺配置/调用失败显式抛错。 |
| P0-4 | **factory 按配置切换 real/mock** | `asr/factory.py`、`tts/factory.py` 增加 `doubao` 分支并返回真实实现（参考 `providers/factory.py` 的 mock/doubao + `raise ValueError` 结构）；未知名称抛错，**不得**默认落回 mock。 |
| P0-5 | **缺密钥或调用失败必须显式报错、不得静默降级** | 现状 `dialogue.py:213-241` 已对 LLM/TTS 实现「real 抛错、mock 才回退」逻辑，可保留；需把同一规则扩展到 ASR 调用路径（`/asr/transcribe`、`/session/voice-message`）。后端对 real provider 异常返回 `503`/`4xx` 且 `debug.fallback_error` 不出现 mock 伪装内容；`provider_status` 中 `can_claim_real_ai` 在任一 real 未就绪时为 `false`。 |
| P0-6 | **provider_status 正确上报 real/mock** | `provider_status.py` 的 `PROVIDER_SPECS` 当前仅有 `llm.doubao` 为 `real`；需补充 `asr.doubao`、`tts.doubao` 的 `required_config` 与 `real: True`，使 `build_provider_status()` 对 ASR/TTS 也输出准确 `is_mock/status/missing_config/can_claim_real_ai`。 |

### P1（重要，保障可维护与合规）

| 编号 | 需求 | 说明 |
|---|---|---|
| P1-1 | **配置化密钥（env / .env）** | 所有密钥走环境变量/配置文件，绝不硬编码；`.env.example` 扩展 ASR/TTS 段并加注释；真实 `.env` 不入库（现状已满足）。`provider_status` 与探针脚本只能列缺失项名、不得打印密钥值。 |
| P1-2 | **可插拔其他 provider 的结构** | 三层 factory 保持「名称→实现类」映射；新增 provider 只需加一个模块 + 在 `PROVIDER_SPECS` 注册。建议抽象出共享的「HTTP Provider 基类 / 重试包装器」减少重复（P2 落实重试）。 |
| P1-3 | **隐私披露 UI 文案** | 前端在状态区显式展示 LLM/ASR/TTS 各自的 mock/real 标签与「模拟仅供原型测试」提示；当 `mock_disclosure_required=true` 时强制展示披露条；当某 real 处于 `not_ready` 时展示醒目告警。 |
| P1-4 | **连接测试入口与探针脚本扩展** | 前端「连接测试」按钮分别触发 LLM/ASR/TTS 安全探针；`Check-Providers.ps1`、`Probe-Provider.ps1` 扩展覆盖 ASR/TTS（沿用现有退出码语义：0 ready / 2 缺配置 / 3 需显式允许网络 / 4 真实调用失败）。 |

### P2（增强，后续迭代）

| 编号 | 需求 | 说明 |
|---|---|---|
| P2-1 | **重试 / 超时 / 限流** | doubao 实现内统一超时（已有 `AI_COMPANION_DOUBAO_TIMEOUT`）；增加有限次指数退避重试、对 429/限流的可观测计数；重试耗尽仍失败则按 P0-5 显式报错。 |
| P2-2 | **成本计量占位** | 在 `debug` 或新 `usage` 字段记录 token / 字符数 / 调用次数占位，为后续「成本计量」与 `can_claim_real_ai` 仪表盘预留；不在此增量内实现计费。 |
| P2-3 | **流式 TTS / 低延迟链路** | 评估 TTS 是否需流式返回以降低「听到声音」延迟；本期可先支持非流式，流式作为后续优化。 |

---

## 4. 配置 Schema（建议）

沿用现有 `AI_COMPANION_*` 前缀与 `.env.example` 风格。密钥**只**从环境变量/`.env` 读取，不进代码。

### 4.1 通用切换
```text
AI_COMPANION_LLM_PROVIDER=mock|doubao
AI_COMPANION_ASR_PROVIDER=mock|doubao
AI_COMPANION_TTS_PROVIDER=mock|doubao
```

### 4.2 Doubao LLM（现状已存在）
```text
AI_COMPANION_DOUBAO_API_BASE=   # OpenAI 兼容 base URL
AI_COMPANION_DOUBAO_API_KEY=    # 密钥，不入库
AI_COMPANION_DOUBAO_MODEL=      # 模型 ID
AI_COMPANION_DOUBAO_TIMEOUT=20  # 秒
```

### 4.3 Doubao ASR（新增建议，具体字段以字节/Volcengine 文档为准）
```text
AI_COMPANION_DOUBAO_ASR_APP_ID=
AI_COMPANION_DOUBAO_ASR_ACCESS_KEY=
AI_COMPANION_DOUBAO_ASR_SECRET_KEY=
AI_COMPANION_DOUBAO_ASR_CLUSTER=   # 可选：集群/资源标识
AI_COMPANION_DOUBAO_ASR_TIMEOUT=20
```
> 也可复用同一 Volcengine 账号的 `AI_COMPANION_DOUBAO_API_KEY`（待确认问题 Q1）。

### 4.4 Doubao TTS（新增建议）
```text
AI_COMPANION_DOUBAO_TTS_APP_ID=
AI_COMPANION_DOUBAO_TTS_ACCESS_KEY=
AI_COMPANION_DOUBAO_TTS_SECRET_KEY=
AI_COMPANION_DOUBAO_TTS_VOICE=default   # 音色
AI_COMPANION_DOUBAO_TTS_TIMEOUT=20
```

### 4.5 就绪校验规则（写入 `provider_status.PROVIDER_SPECS`）
- `asr.doubao`: `required_config = [AI_COMPANION_DOUBAO_ASR_APP_ID, AI_COMPANION_DOUBAO_ASR_ACCESS_KEY, AI_COMPANION_DOUBAO_ASR_SECRET_KEY]`, `real: True`
- `tts.doubao`: `required_config = [AI_COMPANION_DOUBAO_TTS_APP_ID, AI_COMPANION_DOUBAO_TTS_ACCESS_KEY, AI_COMPANION_DOUBAO_TTS_SECRET_KEY]`, `real: True`

---

## 5. UI 设计稿（文字描述）

### 5.1 Provider 状态展示（建议置于前端「诊断 / 安全策略」面板）
- 三张卡片：**LLM / ASR / TTS**，每张含：
  - 左上角状态圆点：`绿=ready(real)`、`黄=not_ready(缺配置)`、`灰=mock`、`红=unsupported`。
  - 标题下方一行：`当前：真实 doubao` 或 `当前：模拟(mock)`。
  - 若 `not_ready`：显示「缺少配置：AI_COMPANION_DOUBAO_ASR_APP_ID …」（仅列变量名，绝不显示密钥值）。
  - 若 `mock`：显示披露条「⚠ 模拟提供者，仅用于原型测试，非真实 AI」。
- 顶部总览：`can_claim_real_ai=true/false`；当 `false` 时显示「当前不可宣称真实 AI 服务」横幅。

### 5.2 连接测试入口
- 每张卡片一个「连接测试」按钮 → 调用后端安全探针（复用 `Probe-Provider` 语义，ASR/TTS 新增）。
- 测试结果以「成功 / 缺配置 / 网络未允许 / 调用失败」四态回填卡片，并写入 `GET /diagnostics` 日志。
- 仅在 `AI_COMPANION_*` 为 real 且用户显式点击（或带 `-AllowNetwork`）时才发起真实网络调用；默认不联网。

### 5.3 对话中可见性
- 会话 `debug` 字段已含 `source` / `tts_source` / `fallback_error`；前端可在「开发者信息」折叠区展示，帮助用户/QA 区分本次回复来自 real 还是 mock，以及是否发生过真实的失败。

---

## 6. 待确认问题（需用户 / 架构师拍板）

| 编号 | 问题 | 建议默认 | 影响 |
|---|---|---|---|
| **Q1** | ASR / TTS 是否也用 doubao（字节 Volcengine）？还是 ASR 用其他（如 Azure / Whisper）、TTS 用其他（如 Azure TTS / ElevenLabs）？ | 统一 doubao，降低多账号复杂度 | 决定 `asr/doubao.py`、`tts/doubao.py` 实现与配置键 |
| **Q2** | 密钥由谁提供、如何分发？（字节开放平台账号 / 内部统一密钥网关 / 设备端本地 `.env`） | 本地 `.env`，经安全渠道分发，不入库 | 影响 P1-1 与上线流程 |
| **Q3** | 是否需要**流式 TTS**（边合成边播）以降低延迟？还是本期非流式即可？ | 本期非流式，P2-3 再评估 | 影响 TTS 实现复杂度与音频元数据返回方式 |
| **Q4** | ASR 输入源：本期是否仍由前端/手机用 `audio_base64` 上传（与 `ASRProvider.transcribe` 签名一致），真实麦克风采集留待硬件阶段？ | 是，沿用 `audio_base64` 入参 | 不影响后端契约，仅影响采集端 |
| **Q5** | doubao LLM 的 `system_prompt` 已限定「简体中文 / 禁止医疗诊断」，ASR/TTS 是否需额外的内容安全/合规过滤层？ | 复用现有边界，新增内容安全作为路线图「AI 服务架构」阶段事项 | 影响 P0 之外的安全增强范围 |
| **Q6** | 真实 provider 失败时，是否允许一个**全局**「降级到 mock 并显式标注」的可选模式（仅当用户在配置中显式开启 `AI_COMPANION_ALLOW_MOCK_FALLBACK=true`）？默认关闭，关闭时严格按 P0-5 报错。 | 默认关闭；开启时仍必须在 UI 标注「已降级至模拟」 | 平衡可用性与「不许静默降级」硬约束 |

---

## 附：与现有代码的衔接点（接地气）
- `providers/doubao.py`：已实现真实 LLM 骨架，本增量主要为**补全连通与错误透传**，无需重写。
- `providers/factory.py`：`mock` / `doubao` 双分支 + `raise ValueError` 已是「按配置切换、未知即报错」的正确范式，ASR/TTS factory 应对齐。
- `dialogue.py:213-241`：已对 LLM/TTS 实现「real 抛错、mock 才回退」——契合硬约束；需把同一规则覆盖到 ASR 调用路径。
- `provider_status.py:PROVIDER_SPECS`：补齐 `asr.doubao` / `tts.doubao` 的 real 规格，使状态上报完整。
- `README.md` 已声明：「选了 doubao 但缺配置 → 状态 `not_ready`，session 返回 `503` 而非静默回退 mock」——本 PRD 将其扩展到 ASR/TTS。
