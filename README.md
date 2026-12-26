# FinMask

**纯离线中文金融 AI 脱敏网关** — 中文金融实体全称/简称自动对齐 · Excel 金额保比例缩放与公式保护 · 零明文审计与一键阅后即焚

**Offline Chinese Financial AI Privacy Gateway** — *Full↔Short Entity Linking · Ratio-Preserving Excel Scaling · Zero-Plaintext Audit & Burn-After-Reading*

![FinMask 3秒看懂脱敏与还原对比](assets/comparison.png)

### 断网全流程演示（5-Step Offline Workflow）

![FinMask 纯离线脱敏工作流演示](assets/demo.gif)

---

## 为什么做 FinMask？（Why FinMask?）

金融、审计、咨询与法务从业者每天都在用大模型写纪要、核台账、查条款，但敏感客户名称、身份证/银行卡号、持仓规模绝不能直接出本地。现有工具在中文金融场景下存在明显断层：

| 对比维度 | **FinMask** | 传统英文隐私代理 / 纯正则工具 | 通用法律文本打码工具 |
| :--- | :--- | :--- | :--- |
| **运行网络要求** | **100% 纯离线（零外网请求、零 CDN）** | 多面向英文/代码密钥 | 部分支持离线桌面 |
| **中文金融实体** | **全称 ↔ 简称自动归一**（如 `XX城市建设投资集团有限公司` ↔ `XX城投`），内置监管/指数/基准白名单防误杀 | 几乎不识别中文机构简称 | 偏合同/诉讼文本，缺少金融白名单 |
| **Excel 台账分析** | **金额同比例随机缩放 `k`**（各行占比误差 `< 1e-16`），利率/久期/`=SUM` 公式原样保留，AI 分析完可无损还原 | 基本不支持 `.xlsx` 保比例分析 | 文本替换破坏表格计算能力 |
| **合规复核与审计** | **3 秒人工高亮复核** + Fernet 加密 Vault + **零明文 `audit.jsonl`** + **一键阅后即焚** | 多为静默拦截 | 缺乏面向 AI 工作流的双模式设计 |

---

## 核心特性（Core Features）

1. **双预设金融模式（Dual Financial Presets）**
   * **`research`（资管 / 投研模式）**：保留公开证券代码（`113050.SH`）、公开指数/基准（`沪深300`、`LPR`、`SHIBOR`、`中债估值`）、监管机构（`证监会`、`上交所`）与票面利率/久期等指标；仅脱敏客户机构、产品名、人名、账号与联系方式，并对金额列做同比例缩放。
   * **`diligence`（尽调 / 保密模式）**：在投研模式基础上进一步假名化证券代码与编号，并对全文及表格日期做一致平移偏移（保持账期/到期先后顺序不变）。
2. **三层离线识别 + 全称简称共指归一**
   * **结构化强校验正则**：中国 18 位身份证（ISO 7064 Mod 11-2 校验）、银行卡号（Luhn 校验）、手机号、统一社会信用代码、邮箱、内网 IP、合同编号、资金/托管账号。
   * **中文金融模式 + 轻量离线 NER**：资管/私募/信托产品、银行分支行与城投机构模式 + `jieba` 词性识别（带 250+ 常见姓氏与金融词白名单护栏），另预留 `GLiNER` 与仅限本机回环的 `Ollama` 适配器接口。
   * **跨表/全文简称联动**：自动从全称派生简称候选并跨 Excel 多 Sheet、Word 正文/表格/页眉页脚统一绑定同一主编号（如 `[ORG_01]` / `[ORG_01_简称1]`），实现 **100% 无损双向还原**。
3. **Excel / CSV 保比例数值缩放 & Word 全域无损回填**
   * 自动识别列属性（`scale` 金额缩放 / `keep` 利率占比指标保留 / `date_shift` 日期偏移 / `text_mask` 实体脱敏），**严格跳过 `=` 开头的 Excel 公式**，并输出各行占比不变性数学校验报告。
   * `.docx` 覆盖正文、嵌套表格、页眉页脚，兼容跨 XML Run 切分实体的完整替换与还原。
4. **本地加密 Vault & 零明文审计 & 销毁回执**
   * 使用本地密钥对会话映射文件进行 Fernet 对称加密（`.vault/*.vault`），支持 **一键阅后即焚**（先全零覆写再 `fsync` 删档），并输出无明文**合规销毁回执（Certificate of Destruction）**。
   * 审计日志（`.vault/audit.jsonl`）记录时间、模式、**最高数据级别 (`max_jrt0197_level`)**、**处理性质 (`reversible_deid` / `irreversible_anon` / `destroyed`)**、**输入 SHA-256 摘要**与实体类型计数，**绝不落盘任何明文**。
5. **v0.2 金融数据合规分级与不可逆匿名化**
   * **多标准实体分级标注**：自动为每组识别实体贴上 **JR/T 0197—2020（L1–L4）**、**JR/T 0158—2018（1–4 级）** 与 **金规〔2024〕24号** 分类标签，并基于最高等级动态提示 AI 通道建议（本地模型 / ZDR 零留存企业接口 / 匿名化）。
   * **不可逆匿名化模式（`--irreversible` / Web UI 勾选开关）**：对齐《个人信息保护法》第 4 / 51 / 73 条——明确区分“可逆去标识化（仍属受控个人信息）”与“不可逆匿名化（不生成 `.vault` 映射文件、直接丢弃 Excel 缩放系数 `k` 但仍保留各行占比）”。

---

## 快速开始（Quick Start）

> 推荐使用 [`uv`](https://github.com/astral-sh/uv) 管理独立虚拟环境（Python >= 3.10）。

```bash
# 1. 创建并激活独立虚拟环境
uv venv .venv
# Windows PowerShell:
.venv\Scripts\activate
# Linux / macOS:
# source .venv/bin/activate

# 2. 安装项目与依赖
uv pip install -e .

# 3. 生成 100% 虚构测试数据（文本 / Excel / Word）
finmask demo-data

# 4. 启动纯本地零外链 Web 工作台（默认 127.0.0.1:8765，若端口被占用会自动顺延）
finmask serve
```

### 常用 CLI 命令

```bash
# 可逆去标识化脱敏（支持 .txt / .xlsx / .csv / .docx）
finmask mask samples/虚构_固收资管持仓台账.xlsx --mode research

# 不可逆匿名化（不落盘 Vault 映射表，Excel 仍保持占比不变）
finmask mask samples/虚构_固收资管持仓台账.xlsx --mode diligence --irreversible

# 使用 Vault Session ID 无损还原文件
finmask restore samples/虚构_固收资管持仓台账.masked.xlsx -s <SESSION_ID>

# 查看本地 Vault 会话与一键阅后即焚（输出销毁回执）
finmask vault list
finmask vault burn <SESSION_ID>

# 运行端到端基准评测
finmask bench
```

---

## 实测 Benchmark（v0.2 · 100% 虚构数据集）

运行 `finmask bench` 与 `pytest -v` 实测结果：

| 评测项 | 模式 | 核心指标 | 耗时 |
| :--- | :--- | :--- | :--- |
| 虚构投决会文本 | `research` | 敏感实体召回 **24/24 (100.0%)** · 公开金融词误杀 **0** · 还原一致 **`True`** | `563.00 ms`（首轮加载词典） |
| 虚构投决会文本 | `diligence` | 敏感实体召回 **24/24 (100.0%)** · 公开金融词误杀 **0** · 还原一致 **`True`** | `11.38 ms`（热态） |
| 双 Sheet 含公式 Excel | `research` / `diligence` | 各行占比最大误差 **`1.39e-17` / `0.00e+00`** · 公式完好 · 金额无损还原 | `30.70 ~ 30.99 ms` |
| Word 纪要（含页眉页脚表格） | `diligence` | 页眉/正文/表格全部脱敏 · 全文无损还原一致 **`True`** | `59.72 ms` |
| 自动化测试套件 (`pytest -v`) | 全部模块 | **13 / 13 passed**（含 JR/T 0197 分级、不可逆匿名化无 Vault 验证、销毁回执与静态资源零外链校验） | `6.05 s` |

---

## 合规与安全说明（Disclaimer）

* 本仓库内置的所有机构名称、人名、身份证号（合成校验位）、银行卡号（合成 Luhn 校验位）、持仓台账及会议纪要**均为 100% 虚构测试数据**。
* FinMask 为本地辅助脱敏工具，发送至任何外部模型前请务必通过「3 秒人工复核面板」确认敏感实体，本工具不替代金融机构内部的正式合规审批流程。

## License

[MIT](LICENSE)
