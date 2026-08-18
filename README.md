# FinAgent 财智协审

**财务复合任务智能审核系统** —— 基于 LangGraph 多 Agent 编排的一站式财务审核平台。

覆盖财务制度问答、财务数据核验、合规风险审查与智能尽调四大核心场景，内置人工复核（Human-in-the-loop）、审计留痕、知识库待确认与三重兜底重试机制，全流程流式（SSE）输出，面向财务审核、审计与风控场景的算法/后端工程师打造。

---

## 目录

- [核心能力](#核心能力)
- [系统架构](#系统架构)
- [技术栈](#技术栈)
- [项目结构](#项目结构)
- [快速开始](#快速开始)
- [使用指南](#使用指南)
- [API 概览](#api-概览)
- [配置说明](#配置说明)
- [数据库与向量库](#数据库与向量库)
- [开发与测试](#开发与测试)
- [常见问题](#常见问题)
- [安全说明](#安全说明)

---

## 核心能力

| 模块 | Agent | 能力说明 |
| --- | --- | --- |
| 财务制度问答 | `fin_qa` | Hybrid RAG 检索财税制度库，HyDE + Multi-Query Rewrite 查询增强，BGE-M3 稠密+稀疏混合检索 + BGE-Reranker 精排 |
| 财务数据核验 | `verification` | 解析 Excel/CSV/PDF 财务数据，规则校验 + LLM 推理多轨核验，勾稽关系检查、异常波动识别、风险点归纳，结果推送人工复核 |
| 合规风险审查 | `compliance` | 解析合同/发票 PDF/Word，六维度并行风险评分（条款完整性、法规符合性、金额一致性等），输出整改建议与审查报告 |
| 智能尽调 | `diligence` | 分阶段交互式尽调：数据采集、财务指标核验、风险扫描、外部核验，对话推进并自动生成财务健康评分与尽调报告 |
| 审计全链路 | `audit_pipeline` | 合规审查结果自动注入智能尽调会话，前序阶段成果跨 Agent 不丢失 |
| 人工复核 | `review` | 存疑结果推送复核人确认，支持逐项改分、批注与审计留痕，复核决策自动生效 |
| 统一 AI 助手 | `unified_chat` | 单入口流式对话，MiniLM 意图分类自动路由到对应 Agent |

### Agent 工作流

**fin_qa（财务制度问答）**：意图分类（PRECISE / VAGUE / BROAD / GENERAL）→ HyDE 生成假设答案 → Multi-Query 重写 → BGE-M3 混合检索 → BGE-Reranker 精排 → 置信度路由（高置信 RAG 回答；低置信可选择联网补充或直答兜底；泛化问题走 Web 搜索）→ 知识待确认机制兜底 → 记忆保存。

**verification（财务数据核验）**：解析财务文件（Excel/CSV/PDF）→ 加载标准核验项 → 多轨并行核验（规则校验 + LLM 推理）→ 结果聚合 → 风险点分析 → 通知复核人 → **[interrupt] 人工复核** → 应用复核决策 → 发布核验结果。

**compliance（合规风险审查）**：文件上传 MinIO → 文档解析（PDF/Word）→ 文本抽取 → 结构化字段抽取 → **六维度并行评分** → 问题诊断 → 汇总报告 → 结果保存（一次性任务，无中断）。

**diligence（智能尽调）**：加载历史上下文 → 阶段检查（数据采集 → 财务核验 → 风险扫描 → 外部核验）→ 逐轮对话评估回答 → 全阶段完成自动生成尽调报告 → 记忆保存，支持跨会话续聊。

---

## 系统架构

```text
┌─────────────────────────────────────────────────────────────────────┐
│ 前端 Vue 3 (Vite + Element Plus + Pinia)                             │
│  登录 / 工作台 / 统一助手 / 财务问答 / 核验 / 合规 / 尽调 / 复核      │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ HTTP / SSE
┌──────────────────────────────▼──────────────────────────────────────┐
│ FastAPI 后端 (backend/main.py)                                       │
│  /api/v1/auth  /chat  /fin-qa  /verification  /compliance  /diligence│
│  /mcp/kb  /mcp/web-search  /health                                    │
├──────────────────────────────────────────────────────────────────────┤
│ core 层                                                               │
│  orchestrator 编排器 │ query_classifier 意图分类 │ llm_factory LLM 工厂 │
│  knowledge_base Hybrid RAG │ reranker 精排 │ memory 记忆 │ retry 重试 │
├──────────────────────────────────────────────────────────────────────┤
│ LangGraph 多 Agent（langgraph-checkpoint 持久化）                     │
│  fin_qa ── verification ── compliance ── diligence                   │
└──────────┬──────────────────┬──────────────────────┬─────────────────┘
           │                  │                      │
┌──────────▼───────┐  ┌───────▼────────┐  ┌──────────▼─────────────────┐
│ 大模型           │  │ 本地模型        │  │ 存储                        │
│ DeepSeek Chat /  │  │ BGE-M3 嵌入     │  │ PostgreSQL 15（业务数据）   │
│ Coder（OpenAI    │  │ BGE-Reranker    │  │ Milvus 2.4（向量库，        │
│ 兼容接口）        │  │ 精排            │  │  via etcd + MinIO）         │
│                  │  │ MiniLM 意图分类 │  │ MinIO（合规文件上传）        │
└──────────────────┘  └────────────────┘  └─────────────────────────────┘
```

**分层说明**

- **接入层**：REST + SSE 双协议，`/api/v1` 前缀统一路由，JWT 认证（python-jose + bcrypt）
- **编排层**：`orchestrator.py` 统一调度，`query_classifier.py`（MiniLM-L6-v2）做意图路由；MCP 协议封装知识库检索与 Web 搜索能力
- **Agent 层**：LangGraph 状态图，四个 Agent 各自独立的 `graph / nodes / prompts / state`，支持 `interrupt` 人工介入与检查点持久化
- **基础设施层**：PostgreSQL 存业务数据，Milvus 存向量，MinIO 存上传文件，etcd 承载 Milvus 元数据

---

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 后端框架 | Python 3.11+ / FastAPI 0.117 / Uvicorn / SSE（sse-starlette） |
| Agent 编排 | LangChain 1.2 / LangGraph 1.0 / langgraph-checkpoint-postgres |
| 大模型 | DeepSeek Chat / Coder（OpenAI 兼容接口，langchain-openai 接入） |
| 本地模型 | BGE-M3（FlagEmbedding）、BGE-Reranker（sentence-transformers）、MiniLM-L6-v2（transformers） |
| 数据库 | PostgreSQL 15（asyncpg + SQLAlchemy 2.0 异步）、Milvus 2.4（pymilvus） |
| 文档解析 | PyMuPDF（PDF）、python-docx（Word）、openpyxl / pandas（Excel/CSV） |
| 协议 | MCP（FastMCP，知识库 + Web 搜索）、DuckDuckGo 免费搜索兜底、Tavily 可选 |
| 认证 | JWT（python-jose）、bcrypt |
| 前端 | Vue 3 / TypeScript / Vite 5 / Element Plus / Pinia / Axios / markdown-it / highlight.js |
| 部署 | Docker Compose（PostgreSQL + Milvus + etcd + MinIO + Attu） |

---

## 项目结构

```text
.
├── backend/
│   ├── main.py                    # FastAPI 入口：启动迁移、模型预热、挂载 MCP
│   ├── config.py                  # 全项目唯一配置中心（读取 .env.local）
│   ├── agents/                    # LangGraph 多 Agent（每个含 graph/nodes/prompts/state）
│   │   ├── fin_qa/                #   财务制度问答 Agent（Hybrid RAG + 联网兜底）
│   │   ├── verification/          #   财务数据核验 Agent（多轨核验 + 人工复核）
│   │   ├── compliance/            #   合规风险审查 Agent（六维度并行评分）
│   │   └── diligence/             #   智能尽调 Agent（分阶段推进 + 报告生成）
│   ├── api/
│   │   ├── router.py              # 总路由聚合
│   │   └── v1/                    # auth / chat / fin-qa / verification / compliance / diligence
│   ├── core/
│   │   ├── orchestrator.py        # 统一助手编排器（意图路由）
│   │   ├── query_classifier.py    # MiniLM 意图分类器
│   │   ├── llm_factory.py         # LLM 工厂（DeepSeek 多模型缓存）
│   │   ├── knowledge_base.py      # BGE-M3 嵌入 + Hybrid RAG 检索
│   │   ├── reranker.py            # BGE-Reranker 精排
│   │   ├── memory.py              # 对话记忆 / checkpointer
│   │   ├── retry.py               # 三重兜底重试
│   │   ├── logger.py              # 结构化日志
│   │   ├── exceptions.py          # 统一异常体系
│   │   └── data/                  # 训练数据（不入库）
│   ├── db/migrations.py           # 启动时幂等 Schema 补丁
│   ├── mcp_servers/               # 知识库检索 / Web 搜索 MCP Server
│   ├── models/                    # 本地模型权重（bge-m3 / bge-reranker / MiniLM，不入库）
│   └── dependencies.py            # 公共依赖（鉴权等）
├── frontend/
│   ├── src/
│   │   ├── api/                   # axios 接口封装（auth / finQa / verification / compliance / diligence）
│   │   ├── composables/useSSEChat.ts   # SSE 流式对话封装
│   │   ├── stores/                # Pinia 状态（auth）
│   │   ├── router/                # 前端路由
│   │   ├── views/                 # 登录 / 工作台 / 统一助手 / 各业务页面 / 复核页
│   │   └── components/            # 聊天气泡、Markdown 渲染、风险卡片、阶段进度条等
│   └── package.json               # Vue 3 + Vite + Element Plus
├── scripts/
│   ├── verify_env.py              # 环境自检
│   ├── init_db.sql                # 建表脚本（容器首启自动执行）
│   ├── seed_data.py               # 灌入测试账号
│   ├── seed_standard_verification.py  # 灌入标准财务核验项目
│   ├── init_milvus.py             # 初始化 Milvus 集合
│   └── build_knowledge_base.py    # 构建财务制度知识库（文档加载 + 分块 + 入库）
├── samples/                       # 财税知识样例 / 核验样例（数据文件不入库）
├── docker-compose.yml             # PostgreSQL + Milvus + etcd + MinIO + Attu
├── requirements.txt               # Python 依赖（版本锁定）
├── .env.example                   # 配置模板（脱敏占位符，可入库）
└── .env.local                     # 本地私有配置与密钥（不入库，复制模板后自建）
```

---

## 快速开始

### 1. 环境准备

前置要求：Python 3.11+、Node.js 18+、Docker（含 docker-compose）、本地模型权重（见下文）。

```bash
# 项目根目录：创建虚拟环境并安装后端依赖
conda create -n edu_agent python=3.11 -y
conda activate edu_agent
pip install -r requirements.txt
```

> **本地模型权重**：`backend/models/` 下需要 `embedding/bge-m3`、`reranker/bge-reranker-large`、`classifier/all-MiniLM-L6-v2`（及可选微调模型），路径在 `.env.local` 中配置。模型文件体积大，不入库，请从 HuggingFace 自行下载。

### 2. 配置环境变量

仓库内只保留脱敏模板 `.env.example`（占位符示例）。复制模板为私有文件 `.env.local` 并填入**自有凭据**：

```bash
# 项目根目录
cp .env.example .env.local     # Windows: copy .env.example .env.local
```

> **私有配置文件禁止提交**：`.env.local` 含数据库密码、LLM API Key、JWT 密钥等敏感信息，已被 `.gitignore` 排除，严禁提交到仓库；也不要共享给他人。将模板中的 `<...>` 占位符替换为真实值后：

```bash
# 数据库（PostgreSQL）
DB_HOST=localhost
DB_PORT=5433
DB_NAME=finagent
DB_USER=finagent_user
DB_PASSWORD=your_password

# Milvus 向量库
MILVUS_HOST=localhost
MILVUS_PORT=19531

# DeepSeek
DEEPSEEK_API_KEY=your_api_key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL_CHAT=deepseek-chat
DEEPSEEK_MODEL_CODER=deepseek-coder

# 本地模型路径
RERANKER_MODEL_PATH=./models/reranker/bge-reranker-large
CLASSIFIER_MODEL_PATH=./models/classifier/all-MiniLM-L6-v2
BGE_M3_MODEL_PATH=./models/embedding/bge-m3

# JWT
JWT_SECRET_KEY=your_secret_key
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=10080

# Web 搜索（可选：留空自动使用免费 DuckDuckGo）
TAVILY_API_KEY=
```

### 3. 启动基础设施

```bash
# 项目根目录，使用 .env.local 中的连接信息
docker-compose --env-file .env.local up -d
```

| 服务 | 端口 | 说明 |
| --- | --- | --- |
| PostgreSQL | 5433 | 业务数据库，首启自动执行 `scripts/init_db.sql` 建表 |
| Milvus | 19531 | 向量数据库（standalone） |
| etcd / MinIO | 内部 | Milvus 元数据 / 向量文件存储，仅容器内访问 |
| Attu | 30000 | Milvus 可视化界面（http://localhost:30000） |

### 4. 初始化数据

```bash
# 项目根目录
python scripts/verify_env.py          # 环境自检（可选）
python scripts/seed_data.py           # 灌入测试账号
python scripts/seed_standard_verification.py  # 灌入标准财务核验项目
python scripts/init_milvus.py         # 初始化 Milvus 集合
python scripts/build_knowledge_base.py  # 构建财务制度知识库
```

### 5. 启动服务

```bash
# 后端（项目根目录）
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# 前端（frontend 目录）
cd frontend
npm install
npm run dev
```

访问 `http://localhost:5173`，后端 Swagger 文档在 `http://localhost:8000/docs`。

### 6. 验证启动

- `GET http://localhost:8000/health` → `{"status": "ok", "env": "local"}`
- 后端日志出现 `app.started` 且本地模型预热无致命错误
- 前端登录页可打开并使用测试账号登录

---

## 使用指南

| 功能 | 操作路径（前端） | 说明 |
| --- | --- | --- |
| 财务制度问答 | 财务问答页 | 输入财务制度问题，Hybrid RAG 检索制度库回答；泛化问题自动联网；低置信问题可开启联网补充 |
| 财务数据核验 | 数据核验页 → 上传 Excel/CSV/PDF | 系统按标准核验项多轨核验，风险点自动推送复核人，复核通过后发布结果 |
| 合规风险审查 | 合规审查页 → 上传合同/发票 | 六维度并行评分生成风险报告（各维度评分 + 问题诊断 + 整改建议） |
| 智能尽调 | 尽调页 → 新建会话 | 按阶段对话推进尽调，完成后自动生成尽调报告；支持结果注入合规审查结论 |
| 统一 AI 助手 | 助手页 | 不区分场景直接提问，意图分类自动路由到对应 Agent |
| 人工复核 | 复核页 | 待确认核验结果逐项改分、批注，决策自动生效并留痕 |

## 测试账号

| 角色 | 用户名 | 密码 |
| --- | --- | --- |
| 管理员 | `admin` | `Admin@123456` |
| 复核人 | `auditor01` | `Auditor@123456` |
| 财务人员 | `analyst01` | `Analyst@123456` |
| 财务人员 | `analyst02` | `Analyst@123456` |

---

## API 概览

所有业务接口位于 `/api/v1` 前缀下，除登录外均需携带 JWT（`Authorization: Bearer <token>`）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/auth/login` | 登录获取 JWT 令牌 |
| GET | `/auth/me` | 当前用户信息 |
| POST | `/chat/stream` | 统一 AI 助手（SSE 流式，自动路由 Agent） |
| POST | `/fin-qa/chat` | 财务制度问答（非流式） |
| POST | `/fin-qa/chat/stream` | 财务制度问答（SSE 流式） |
| GET | `/fin-qa/sessions/{session_id}/history` | 问答会话历史 |
| POST | `/verification/submit` | 提交财务数据文件，触发多轨核验 |
| GET | `/verification/my-jobs` | 我的核验任务列表 |
| GET | `/verification/my-jobs/{job_id}` | 核验任务详情与结果 |
| GET | `/verification/pending-reviews` | 复核人待确认列表 |
| GET | `/verification/jobs/{job_id}/review` | 获取待复核详情 |
| POST | `/verification/jobs/{job_id}/confirm` | 提交复核决策 |
| POST | `/compliance/upload` | 上传合同/发票，触发六维度合规审查 |
| GET | `/compliance/reviews` | 合规审查记录列表 |
| GET | `/compliance/reviews/{review_id}` | 获取合规审查报告 |
| DELETE | `/compliance/reviews/{review_id}` | 删除合规审查记录 |
| POST | `/diligence/sessions` | 创建智能尽调会话 |
| GET | `/diligence/sessions` | 尽调会话列表 |
| POST | `/diligence/sessions/{session_id}/chat` | 尽调会话对话（非流式） |
| POST | `/diligence/sessions/{session_id}/chat/stream` | 尽调会话对话（SSE 流式） |
| GET | `/diligence/sessions/{session_id}/report` | 获取尽调报告 |
| GET | `/health` | 健康检查（无前缀） |

MCP 端点：`/mcp/kb`（知识库检索）、`/mcp/web-search`（Web 搜索），基于 FastMCP streamable HTTP 实现。

---

## 配置说明

所有配置集中在 [backend/config.py](backend/config.py)，从 `.env.local` 读取（Pydantic Settings），字段大小写不敏感，多余字段自动忽略。

| 配置项 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `DB_HOST` / `DB_PORT` | 否 | localhost / 5433 | PostgreSQL 地址 |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | 是 | — | 数据库名 / 账号 / 密码 |
| `MILVUS_HOST` / `MILVUS_PORT` | 否 | localhost / 19531 | Milvus 地址 |
| `DEEPSEEK_API_KEY` | 是 | — | DeepSeek API Key |
| `DEEPSEEK_BASE_URL` | 否 | https://api.deepseek.com/v1 | OpenAI 兼容基址 |
| `DEEPSEEK_MODEL_CHAT` / `_CODER` | 否 | deepseek-chat / deepseek-coder | 对话 / 代码模型名 |
| `RERANKER_MODEL_PATH` 等 | 否 | ./models/... | 本地模型权重路径 |
| `JWT_SECRET_KEY` | 是 | — | 令牌签名密钥 |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | 否 | 10080 | 令牌有效期（分钟） |
| `TAVILY_API_KEY` | 否 | 空 | 留空自动用 DuckDuckGo |
| `APP_ENV` / `APP_DEBUG` / `APP_PORT` | 否 | local / false / 8000 | 应用基础配置 |

---

## 数据库与向量库

- **PostgreSQL**：业务数据（用户、会话、核验任务、合规审查、尽调报告、审计日志、知识待确认记录等）。建表 SQL 在 [scripts/init_db.sql](scripts/init_db.sql)，启动时 [backend/db/migrations.py](backend/db/migrations.py) 会执行幂等 Schema 补丁。
- **Milvus**：财务制度知识库向量。集合初始化见 [scripts/init_milvus.py](scripts/init_milvus.py)，知识构建见 [scripts/build_knowledge_base.py](scripts/build_knowledge_base.py)（文档加载 → 分块 → BGE-M3 稠密+稀疏向量入库）。
- **检索链路**：BGE-M3 dense + sparse 混合召回 → BGE-Reranker 交叉精排 → 置信度路由。

---

## 开发与测试

```bash
# 环境自检（模型、数据库、Milvus、API Key 连通性）
python scripts/verify_env.py

# 后端调试启动（热重载）
uvicorn backend.main:app --reload
```

代码约定：

- 版本锁定：`requirements.txt` 注释标明版本原因（如 starlette <0.49、bcrypt 4.x 等），升级需谨慎
- 密钥管理：一律从 `.env.local` 读取，禁止硬编码进代码
- 配置中心：新配置项先加进 [backend/config.py](backend/config.py) 再使用
- 日志：统一走 [backend/core/logger.py](backend/core/logger.py) 结构化日志

---

## 常见问题

**Q1：本地模型加载失败 / 启动时模型预热报错？**
检查 `backend/models/` 下模型目录是否存在、`.env.local` 中路径是否正确；首次加载耗时较长属正常，可看日志 `app.local_models_warmed_up`。

**Q2：Milvus 连接失败？**
确认 `docker-compose --env-file .env.local up -d` 已执行且 `milvus` 容器健康（端口 19531）；etcd / MinIO 故障会导致 Milvus 异常，可 `docker logs fin_agent_milvus` 查看。

**Q3：数据库表结构异常？**
`init_db.sql` 在容器首次启动时执行，若本地已有旧版本数据（如早期 `exams / resume_reviews` 等表），请确认无重要数据后重建开发库或重新初始化表结构。

**Q4：DeepSeek 调用失败 / 重试？**
系统内置三重兜底重试机制（`retry.py`）；确认 `DEEPSEEK_API_KEY` 有效、余额充足，且网络可访问 `api.deepseek.com`。

**Q5：前端连不上后端？**
后端 CORS 已放行 localhost 的 3000 / 5173 / 8000 端口；确认后端 8000 端口已启动、前端 `.env`（如有）代理配置正确。

**Q6：Pull 后依赖报错？**
本项目依赖版本严格锁定，先确认 `pip install -r requirements.txt` 完整执行且未混用其他版本的包。

---

## 安全说明

- 仓库仅保留脱敏配置模板 `.env.example`（全部为占位符）；克隆项目后复制为 `.env.local` 并填入自有凭据。`.env.local` 含数据库密码、API Key、JWT 密钥等敏感信息，**已被 .gitignore 排除，严禁提交到仓库**
- 本地模型权重（`backend/models/`）与数据集/样本（`backend/core/data/`、`samples/`）体积大且可能含敏感数据，不入库
- 对外部署请将 `APP_DEBUG` 设为 `false`，并更换默认 `JWT_SECRET_KEY`
- 生产环境建议将 PostgreSQL 与 Milvus 迁移至独立实例，关闭默认口令
