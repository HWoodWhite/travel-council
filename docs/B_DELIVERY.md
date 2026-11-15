# B 模块交付说明：PlanningProvider 与 Review Agent

| 项目 | 内容 |
|---|---|
| 交付日期 | 2026-11-15 |
| 集成基线 | `feat/a-data-storage` @ `bee981e`（已含 C `8f1e804` 与 A 全部实现） |
| 本轮范围 | 第一批：Q1 只做 Provider；Q2 Review Agent 可调用类；Q3 httpx + DeepSeek；Q4 允许确定性本地 Provider；Q5 按 `A_INTEGRATION` 第 3 节接入供数；Q6 按分工方案第 5 章验收并在线跑通；D1 方案③；D3 沿用 BackgroundTasks；D4 方案①；D5 不做结构化约束变更；Q7 补样例；Q8 人均 CNY + A 目录 ID；Q9 不新增测试库。第二批追加：落地 `main.py` 注册、legs 二次供数（revision 递增）、Review Agent 只读业务 HTTP 端点、建 `feat/b-ai-planning` 并提交；候选 ID 跨轮映射本轮不做 |
| 新增依赖 | 无（`httpx`、`python-dotenv` 已在 `backend/requirements.txt`） |
| 验证状态 | 后端 127 passed；离线与真实在线 smoke 均 `ok: true`；A 离线检查 6 项 / 4 项通过；前端类型检查与小程序构建通过；OpenAPI 含 3 个 review 端点 |

## 1. 本轮改动的文件

| 路径 | 变化 | 职责 |
|---|---|---|
| `backend/app/services/b_llm_client.py` | 新增 | `DeepSeekClient`（httpx、JSON 输出、有界超时）、`PlannerError` |
| `backend/app/services/b_planning_provider.py` | 新增 | `BPlanningProvider`（generate / repair / interpret）、`DeterministicPlanner`、`DeepSeekPlanner`、`build_provider()`、A 供数接入与 legs 二次取证 |
| `backend/app/routers/b_review.py` | 新增 | 3 个只读 Review Agent 端点，复用 C 的权限检查 |
| `backend/app/main.py` | 修改 | 仅两处：注册 `business_service.provider`、挂载 `b_review_router` |
| `backend/app/agents/review_agent.py` | 修改 | 保留旧 `explain` / `summarize_feedback`，新增 `explain_plan`、`merge_feedback`、`interpret_consensus` |
| `backend/app/services/workflow_service.py` | 修改 | 仅加 deprecated 说明，行为未改（D1 方案③） |
| `backend/tests/test_b_provider.py` | 新增 | 11 个用例，全部离线、不依赖 Key |
| `backend/tests/test_b_review_api.py` | 新增 | 7 个端点用例（鉴权、权限透传、追溯、边界） |
| `contracts/examples/b-planning-result.json` | 新增 | B 生成结果样例（完整 Plan） |
| `contracts/examples/b-decision-questions.json` | 新增 | B 待决策问题样例 |
| `scripts/check_b.py` | 新增 | 独立 smoke，支持 `--online` 与 C 的内部修复循环 |
| `docs/B_DELIVERY.md` | 新增 | 本文 |
| `backend/.env` | 修改（gitignore） | 模型 Key 与 B 配置，**不入库** |

## 2. 明确未改动的文件

`business_service.py`、`planning_port.py`、C 的 `routers/`（除新增 B 自有文件外）、`schemas/`、`validators/`、`repositories/`、`requirements.txt`、`.env.example`、`miniapp/`。即：没有改 C/A 的执行器、契约或数据结构，没有依赖引入。`main.py` 只增加了注册与路由挂载两处装配，未改其既有逻辑。

## 3. 配置

| 变量 | 默认 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 空 | 模型密钥，**只写在 `backend/.env`**（已 gitignore），不进代码/文档/样例/提交 |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | 官方 OpenAI 格式地址 |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 官方文档当前模型名 |
| `B_LLM_TIMEOUT_SECONDS` | `45` | 单次模型调用读超时，连接超时固定 5 秒；C 的任务上限 180 秒内还需容纳最多两次 repair |
| `B_PLANNER_BACKEND` | `deterministic` | `deterministic` 可复现离线；`deepseek` 真实模型，缺 Key 时明确报错不静默回退 |

`build_provider(backend=None, bind_run=True)`：`bind_run=True`（正式任务）走 A 的 `prepare_for_run`，要求 `PlanningInput.run_id` 且 C 已创建任务快照；`bind_run=False` 走 A 的 `prepare()`，用于独立预览与 smoke。`main.py` 注册后默认使用 `.env` 的 `B_PLANNER_BACKEND`（当前 `deterministic`），改成 `deepseek` 即启用真实模型；真实规划不再返回 503。

## 4. 运行与调用样例

```bash
# 离线、可复现
backend/.venv/bin/python scripts/check_b.py

# 真实 DeepSeek 调用（读取 backend/.env 的 Key）
backend/.venv/bin/python scripts/check_b.py --online

# B 的测试
backend/.venv/bin/python -m pytest backend/tests/test_b_provider.py -q
```

```python
from app.services.b_planning_provider import build_provider
from app.services.business_service import business_service

# 以下两行是「注册改动清单」，本轮未落地，等与 C 确认后执行
business_service.provider = build_provider()          # 默认 deterministic
business_service.provider = build_provider("deepseek")  # 真实模型
```

`scripts/check_b.py` 仍在进程内独立装配、不导入 `app.main`，用于离线/在线预览；正式服务由 `main.py` 装配（第 5 节）。

## 5. 已落地的装配（第二批确认）

按 `C_BACKEND_HANDOFF.md` 第 4 节，`backend/app/main.py` 现在包含：

```python
from .services.b_planning_provider import build_provider
from .routers.b_review import router as b_review_router

business_service.facts_provider = catalog_service.facts_for_plan   # A 原有
business_service.provider = build_provider()                       # B 新增
app.include_router(b_review_router)                                # B 新增
```

只增加注册与路由挂载，未改 A 的 `facts_provider` 装配和任何既有逻辑。`business_service.provider` 不再是 `None`，因此真实规划不再返回 503 `planner_unavailable`；默认走确定性 Provider，切 `.env` 的 `B_PLANNER_BACKEND=deepseek` 启用真实模型。合并前仍建议把这个改动与 C 同步一次（`main.py` 是 A/C 共改文件）。

## 6. 与 A 供数的接入约定（Q5 / Q8）

- 地点来自 `CatalogRepository.list_pois()` 的真实目录条目，`poi_id` 只用 A 的稳定 ID；`_finalize()` 会拒绝任何非目录 ID，并把节点标题规范化为目录真名（C 的 Validator 按「完整标题或 POI ID」精确匹配 `must_visit`）。
- **显式 `selected_poi_id`**：随仓库交付的离线目录 5354 条**全部没有坐标**，而 A 的 `resolve()` 自动选定要求坐标，因此 B 在唯一精确名称时直接显式选择；多候选时不选择，让 A 返回 `ambiguous`，B 转成 `DecisionQuestion`（选项 2–6 条，措辞不含成员原始需求）。
- `required_fields=[]`：按本轮确认的方案①，只把业务硬约束列为必需；A 的缺失/阻塞项**全部写入 `Plan.warnings`** 保留问题归属，绝不编造坐标、营业时间、票价或交通值。C 的 Validator 对缺营业/交通仍会报 warning 并展示。
- **legs 二次供数（第二批确认）**：第一次 `revision=1` 只带 places（显式 `selected_poi_id`、无 legs）；解析成功后第二次 `revision=2` 带同样的 places 和相邻有向路段（`zip(keys, keys[1:])`，≤30 条 `transit`），不做无界两两查询。两次 `request_hash` 不同，A 分别保存证据包，不会互相覆盖。路段结果（status / duration / walking）进模型输入；离线缺路线时 A 返回 `offline_route_missing`，B 按方案①继续生成，并把该**阻塞项**标为「供数阻塞项」写入 `Plan.warnings`（`_warnings` 先按 blocking 排序再去重再截断，避免被重复的地点提示挤出）。
- 幂等与证据由 A 的 `(trip_id, run_id, request_hash)` 保证；B 不写库、不发布版本、不改 Trip 状态。
- 费用统一「人均 CNY」，`estimated_cost_per_member` 不小于节点费用之和。

## 7. 异常与边界策略（D4 方案①）

| 情况 | B 的行为 | C 的结果 |
|---|---|---|
| 连接失败 / 超时 / HTTP 非 200 | `PlannerError("模型服务连接失败" / "模型服务返回 HTTP …")` | `execute_run` 置 `failed` |
| 返回非 JSON / 顶层非对象 / 结构不符 Plan | `PlannerError("模型返回格式错误" / "模型输出不符合 Plan 结构")` | `failed` |
| 非目录 `poi_id` | `PlannerError` | `failed` |
| A 返回 `unavailable` 且无可靠地点 / 缺 `run_id` | `PlannerError` | `failed` |
| A 返回 `needs_data` 但仍有已解析地点 | 继续生成，缺失项进 warnings | 正常进入 Validator |
| `needs_clarification` 且 V1 之前 | 返回 `list[DecisionQuestion]` | `waiting_for_organizer` |
| `interpret` 结果为空或 >4000 字符 | `PlannerError` | `failed` |

B **不重试、不自行记录状态、不绕过 C 的统一入口**；最多两次内部修复由 C 的 `execute_run` 调用 `repair()` 完成，不增加对外版本号。

## 8. Review Agent（Q2：可调用类，不接 HTTP）

| 方法 | 输出 |
|---|---|
| `explain_plan(plan)` | 按天汇总节点数、时间范围、人均费用、warnings |
| `merge_feedback(records)` | 结构化修改项，保留 `source_user_id` / `source_version` / `source_node_id` / `original_text`，可追溯到原始意见 |
| `interpret_consensus(question, content)` | ≤4000 字符的可共享解读，明确「未自动修改硬约束」 |
| `explain` / `summarize_feedback` | 旧方法保留，兼容旧骨架 |

### HTTP 端点（第二批确认：只读业务端点）

`backend/app/routers/b_review.py`，在 `main.py` 挂载，全部用 `Depends(get_current_user)`，且**复用 C 的 BusinessService 权限检查**：

| 方法与路径 | 权限来源 | 返回 |
|---|---|---|
| `GET /api/trips/{trip_id}/review/plan?version=` | `business_service.get_plan`（成员检查） | `explain_plan(plan)` 的按天结构化解释 |
| `GET /api/trips/{trip_id}/review/feedback?version=` | `business_service.get_feedback`（发起人且须先提交自己反馈） | `change_items`（含 `source_user_id` / `original_text`）、`pending_member_ids` |
| `POST /api/trips/{trip_id}/review/interpret` | `business_service.get_decisions`（发起人检查） | `interpretation` 纯文本，≤4000 字符 |

反馈端点返回的原始意见只对**已通过 C 权限检查的发起人**可见，不扩大访问范围；`interpret` 不写任何业务状态（C 的 `submit_consensus` 流程不受影响）。请求模型 `InterpretationRequest` 定义在 B 自己的 router 文件里，未改 C 的 `schemas/`。B 也不会把成员原始需求放进 `DecisionQuestion`。

## 9. 样例

- `contracts/examples/b-planning-result.json`：完整 Plan，`poi_id` 为 `gz-*`，费用人均 CNY，附 warnings。
- `contracts/examples/b-decision-questions.json`：地点歧义时的待决策问题（3 个选项）。

## 10. 验收记录（2026-11-15，macOS / Python 3.13.12）

| 检查 | 结果 |
|---|---|
| `pytest backend/tests -q` | **127 passed, 1 warning**（原 109 + B 11 + 端点 7） |
| `pytest backend/tests/test_b_provider.py -q` | 11 passed |
| `pytest backend/tests/test_b_review_api.py -q` | 7 passed |
| `scripts/check_b.py`（离线） | `ok: true`，2 天、3 个目录 POI、Validator 0 error；warnings 含「供数阻塞项：离线目录中没有当前条件的有效路线」 |
| `scripts/check_b.py --online` | `ok: true`，真实 DeepSeek 返回完整 Plan，`internal_repairs: 0`，Validator 0 error |
| 装配 / OpenAPI | `business_service.provider = b-deterministic`；`facts_provider` 保留；3 个 review 路径出现在 `/openapi.json` |
| 二次供数探针 | `revision 1→2`、`legs 0→2`、2 条 `LegResult(unavailable)`、2 个 `offline_route_missing` |
| `scripts/check_a.py` | `ok: true` |
| `scripts/check_planning_data.py` | `ok: true`，4/4 检查，联网请求 0 次 |
| `npm run type-check` / `npm run build:mp-weixin` | 通过 |
| Key 安全 | 仅 `backend/.env` 命中；`git grep` 在 tracked 文件中无结果 |

分工方案第 5 章验收对照：模型配置说明（第 3 节）、Agent 与编排调用样例（第 4 节 + `contracts/examples`）、测试（第 10 节）齐备；「修改成员需求后结果体现变化」由 `test_changed_preferences_change_the_result` 覆盖；「输出符合 Plan 结构」「格式错误和服务失败均能结束为可查询状态」由 `test_malformed_model_output_is_explicit_error`、`test_deepseek_client_reports_connection_and_format_errors` 与 C 的统一 `failed` 兜底覆盖。

## 11. 已知限制与未解决问题

1. **候选 ID 未跨轮持久化（第二批确认：本轮不做）**：发起人确认歧义后，新一轮 `run_id` 不同；B 靠「重建同一目录查询 + `context.decisions` 文本」重新显式选择。若出现同名多候选，仍需人工确认；严格的选项→ID 映射需 A/B/C 新增结构化契约（接口变更，须先决策）。
2. **文本解读不撤销硬约束**（D5①）：协商结论不会提高预算或取消必去地点；C 会继续按原始硬约束校验。
3. **默认 `facts_provider` 只读本地目录**，不自动消费 `PlanningDataBundle`；`estimated` 路线不算 `verified` 严格交通事实。带 run 上下文的事实适配仍需 A/B/C 约定。
4. **执行器沿用 FastAPI BackgroundTasks**（D3①）：单进程、180 秒、重启后任务标失败、重试须用新 `request_id`。
5. Review Agent 已接 3 个**只读** HTTP 端点，但没有写状态端点；`review/interpret` 不替代 C 的 `submit_consensus` 流程。
6. 离线目录无坐标、多数无营业/票价，且没有有效路线缓存，因此二次供数必然产生 `offline_route_missing` 阻塞项（已作为 warning 透出）；真实 POI/交通需按 `A_MAP_SETUP.md` 配高德 Web 服务 Key（当前未配置）。
7. `scripts/check_planning_data.py` 的独立验收库 `.cache/a-planning-check.db` 使用固定 openid，重复运行会触发 `UNIQUE constraint failed: users.openid`；本次将旧库改名为 `.cache/a-planning-check.db.bak-20261115` 后通过。这属 A 脚本的重跑问题，未改 A 代码。
8. `miniapp/src/manifest.json`（AppID）仍是未提交改动，**未包含在本批提交中**。
9. `main.py` 是 A/C 共改文件，合并前建议与 C 同步注册与路由挂载两处改动。

## 12. 需要你验证的点

1. 把 `backend/.env` 的 `B_PLANNER_BACKEND` 改为 `deepseek` 后，用**正式服务**（不是 smoke 脚本）走一遍 `planning-runs` → 轮询 → `revise`，确认注册后的真实任务链路（会走 C 的任务快照与 `prepare_for_run`）。
2. 在 Swagger / 小程序里试 3 个 review 端点，确认「发起人先提交自己反馈才能看全员反馈」的权限行为与返回字段满足 D 的页面需求。
3. 确认 `required_fields=[]` + 阻塞项作为 warning 透出的边界符合产品预期（分工方案第 9 章要求区分「关键约束不满足 / 偏好未满足 / 关键数据不足」）。
4. 确认二次供数在离线目录必然产生 `offline_route_missing` 阻塞项是否可接受；若要真实交通证据，需配高德 Key 并允许 `allow_online`（会消耗 A 的请求预算）。
5. 与 C 同步 `main.py` 的两处装配改动，确认没有与其他人的改动冲突。
