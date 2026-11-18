# B 模块交付说明：PlanningProvider 与 Review Agent

| 项目 | 内容 |
|---|---|
| 交付日期 | 2026-11-17（第六批：在 `integration/abcd` 上按 C 单人真机反馈修 4 处） |
| 集成基线 | `integration/abcd` @ `c6a18b4`（已含 A/B/C/D 最新） |
| 本轮修复 | ① 未知费用描述统一为「费用待核实，未计入当前合计」；② 协商解读接真实 DeepSeek、去掉开发说明；③ 高德在线补坐标触发（must 地点缺坐标不传 selected_poi_id）；④ 餐馆供数查询（每城市 meal 查询、参考人均标来源、查不到标「餐厅待选」） |
| 新增依赖 | 无 |
| 验证状态 | 后端 247 passed；离线与真实在线 smoke 均 `ok: true`；真实 DeepSeek 解读已验证 |

## 1. 改动文件

| 路径 | 变化 | 职责 |
|---|---|---|
| `backend/app/services/b_planning_provider.py` | 修改 | Provider 三态入口 `resolve_provider()`、多城市取景点、需求字段补齐、确认结果映射、费用待核实语义、数据问题分级 |
| `backend/app/main.py` | 修改 | `business_service.provider = resolve_provider()`、挂载 `b_review_router` |
| `backend/app/services/business_service.py` | 修改 | 仅底部一行：不再单独判断 `PLANNING_PROVIDER=mock`，装配统一交给 `main.py` |
| `backend/.env.example` | 修改 | 更新切换规则与 `B_PLANNER_BACKEND` 说明 |
| `backend/app/routers/b_review.py` | 新增（第二批） | 3 个只读 Review 端点，复用 C 的权限检查 |
| `backend/app/services/b_llm_client.py` | 新增（第一批） | DeepSeek httpx 客户端、`PlannerError` |
| `backend/app/agents/review_agent.py` | 修改（第一批） | 解释、反馈合并、结论解读三个能力 |
| `backend/tests/test_b_provider.py` / `test_b_review_api.py` | 修改 / 新增 | 20 + 7 个用例 |
| `docs/B_DELIVERY.md` | 修改 | 本文 |
| `backend/.env` | 修改（gitignore） | Key 与本地配置，**不入库** |

## 2. 未改动的文件

`planning_port.py`、`schemas/`、`validators/`、C 的 `routers/`（除 B 自有文件）、`repositories/`、`requirements.txt`、`miniapp/`。**没有改数据结构、Validator 或 C 的最终确认逻辑**——方向 3① 中的「确认页展示待核实项 + 二次确认」属 C/D 的实现，B 只提供可识别的 warnings（见第 6 节）。

## 3. 配置与切换规则（方向 1A）

| 变量 | 取值 | 效果 |
|---|---|---|
| `PLANNING_PROVIDER` | `mock` | C 原来的 `LegacyMockProvider`，用于单独回归 C 业务流程 |
| | `b` | B 规划器，内部再由 `B_PLANNER_BACKEND` 选择 |
| | 留空 / 其它 | `provider=None`，真实规划返回 503 `planner_unavailable` |
| `B_PLANNER_BACKEND` | `deterministic` | 离线可复现，建议 A+B+C 联调先用这个 |
| | `deepseek` | 真实模型，需 `DEEPSEEK_API_KEY` |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `B_LLM_TIMEOUT_SECONDS` | — | 使用 Windows CMD 联调时，[启动后隐藏输入 Key](WINDOWS_TEST_START.md)。手动启动后端时可以通过本机环境配置。 |

`build_provider(backend=None, bind_run=True)`：`bind_run=True` 走 A 的 `prepare_for_run`（需 `run_id` 与 C 的任务快照），`False` 走 `prepare()`（独立预览与 smoke）。`resolve_provider(mode=None)` 是纯函数，可直接测试三态，不需要 reload `main.py`。

当前本机 `.env` 为 `PLANNING_PROVIDER=b` + `B_PLANNER_BACKEND=deepseek`；C 联调时把后者改成 `deterministic` 即可，改完需**重启后端**（`.env` 变化不触发 `--reload`）。

## 4. 运行

```bash
backend/.venv/bin/python -m pytest backend/tests -q
backend/.venv/bin/python scripts/check_b.py            # 离线
backend/.venv/bin/python scripts/check_b.py --online   # 真实 DeepSeek
```

`scripts/check_b.py` 在进程内独立装配、不导入 `app.main`；正式服务由 `main.py` 装配。

## 5. 装配（方向 1A）

```python
# backend/app/main.py
from .services.b_planning_provider import resolve_provider
from .routers.b_review import router as b_review_router

business_service.facts_provider = catalog_service.facts_for_plan   # A 原有
business_service.provider = resolve_provider()                     # 三态统一
app.include_router(b_review_router)
```

`business_service.py` 底部改为 `BusinessService(business_store)`，不再读环境变量。`main.py` 是 A/C 共改文件，合并前请与 C 同步。

## 6. 与 A 供数、费用与数据问题的约定

- **多城市（修 B2 + C 反馈 1）**：`_build_request()` 遍历 `trip.cities` 分别取目录 POI，并给每城市分配 `quota = max(1, 10 // 城市数)` 名额，避免第一个城市占满 10 个、后面城市没有景点；`PlaceQuery.city` 用各自城市；`_compose()` 按 `CityStop.day_start/day_end`（或顺序）决定每天城市，节点 `city` 与该地点目录城市一致，不再按天轮换标签导致「广州景点标成佛山」。
- **需求字段（修 B3）**：`_constraints()` 补齐 `member_availability`、`dietary_restrictions`、`interests`，连同原有 budget / pace / must_visit / avoid / walking_limit / 文字备注；`generate()` 与 `repair()` 都传这些字段，且 `repair()` 额外带 `feedback` / `decisions` / `previous_plan`。
- **澄清闭环（修 C 反馈 3）**：`DecisionQuestion.options` 末尾带 `〔目录ID:xxx〕` 标记；发起人确认后，B 从 `context.decisions` 的 `content` 提取该 ID 并写入下一轮的 `selected_poi_id`。**若结论里没有可解析的 ID 标记，B 不再取第一个候选，而是保留原始词、不显式选择，让 A 返回 `ambiguous` 并继续返回 `DecisionQuestion` 要求明确选择**。这是 B 侧约定，未改 C 的 schema；D 提交结论时须把选中选项（含标记）带上。
- **费用总额与明细（修 C 反馈 1/2）**：`estimated_cost_per_member`由各节点金额重算。景点读取A归一化后的`ticket_cny`；餐馆只读取`reference_cost_cny`并标estimated，保留来源和查询时间。未知项标unknown，数值占位不解释为免费，统一提示「费用待核实，未计入当前合计」。无具体餐馆的模型估算与供应商参考消费分别提示，两者均非核实账单。repair不把旧估算重新认定为核实门票。
- **待核实草案（方向 3①）**：所有「未核实」类 warning 统一前缀 `待核实｜`（`missing_field` / `offline_route_missing` / `transport_estimate` / 入口未核实 / 费用待核实）。C/D 可按此前缀筛选，在确认页强制展示并二次确认；B 不阻止草稿进入确认流程。
- **数据问题分级**：`ambiguous` → 返回 `DecisionQuestion` 等发起人选择；`place_closed` / `no_reliable_match` / `no_route` → B 先排除该地点重新取证一次，仍失败则抛 `PlannerError`（C 置 `failed`）；`network_error` / 配额 / 预算类 → 直接 `PlannerError`；其余缺失项 → 待核实草案继续生成。
- **legs 二次供数**：第一次 `revision=1` 只带 places，第二次 `revision=2` 带相同 places 与相邻有向路段（≤30 条 `transit`），A 按 `request_hash` 分别存证据包。
- `poi_id` 只取 A 目录 ID，`_finalize()` 拒绝非目录 ID，并把标题与**城市**规范化为目录真名/城市（模型把广州景点写成佛山会被强制改回目录城市，修 C 反馈 4）；`repair()` 复用 generate 的供数路径（`_build_request` + `_prepare`）取归一化票价/城市，过期/未知票价不会被原始目录读回（修 C 反馈 2）。费用统一人均 CNY；B 不写库、不改 Trip 状态、不发布版本。

**第六批（2026-11-17，integration/abcd）**：

- **费用描述统一（C 反馈）**：未知门票与路段费用统一为 `待核实｜费用待核实，未计入当前合计：…`，A 的 `cost_cny` 问题文案不再以「不能按 0 计入预算」出现，避免与「未计入合计」并列让用户误以为免费。
- **协商解读接 DeepSeek（C 反馈）**：`interpret()` 自由文本分支优先调用真实模型分析结论（`chat_text`，纯文本、不复述开发说明），无 Key 或失败回退简洁模板；`review_agent.interpret_consensus` 移除「A/B/C 追加结构化」等开发说明。
- **高德在线补坐标（C 反馈，A/B 配合）**：must 地点（用户指定）在 `allow_online` 且缺坐标时不再传 `selected_poi_id`，交给 A 在线 resolve 补坐标；补足地点仍传目录 ID（坐标补全属 A 的 resolve 职责）。
- **餐馆供数（C 反馈）**：`_build_request` 每城市加一个 `categories=["meal"]` 查询；`_questions` 跳过餐馆歧义；餐馆候选进入 `_spec` 与 `allowed`。A增量契约将餐饮参考人均改为独立的`reference_cost_cny`，并传递`reference_cost_observed_at`和`reference_cost_source`；generate/repair均不再复用或回退读取`ticket_cny`。`_finalize`将该金额标estimated，在节点描述中保留来源和查询时间，并注明非确定账单。查不到时模型标「餐厅待选/用餐自由安排」；meal的`no_reliable_match`不阻塞生成。旧餐馆门票数据不会自动迁移成参考消费。

## 7. 异常与边界

| 情况 | B 的行为 | C 的结果 |
|---|---|---|
| 连接失败 / 超时 / HTTP 非 200 / 返回非 JSON / 结构不符 Plan | `PlannerError` | `execute_run` 置 `failed` |
| 供数服务错误（网络、配额、时间预算） | `PlannerError("供数服务失败：…")` | `failed` |
| 硬阻塞（关闭 / 查不到地点 / 无法到达） | 替换地点重试一次，仍失败则 `PlannerError` | `failed` |
| 缺营业/票价/交通等事实 | 带 `待核实｜` 前缀的草案 | 正常进入 Validator |
| `needs_clarification` 且 V1 之前 | `list[DecisionQuestion]` | `waiting_for_organizer` |
| 无可靠地点 / 缺 `run_id` / 解读越界 | `PlannerError` | `failed` |

B 不重试模型调用、不自行记录状态；最多两次内部修复由 C 调用 `repair()` 完成，不增加对外版本号。

## 8. Review Agent 与 HTTP 端点

`explain_plan` / `merge_feedback`（保留 `source_user_id`、`original_text` 可追溯）/ `interpret_consensus`，另有 3 个只读端点，全部 `Depends(get_current_user)` 并复用 C 的权限检查：

| 方法与路径 | 权限来源 | 返回 |
|---|---|---|
| `GET /api/trips/{trip_id}/review/plan?version=` | `get_plan`（成员） | 按天结构化解释 |
| `GET /api/trips/{trip_id}/review/feedback?version=` | `get_feedback`（发起人且须先提交自己反馈） | `change_items`、`pending_member_ids` |
| `POST /api/trips/{trip_id}/review/interpret` | `get_decisions`（发起人） | `interpretation`，≤4000 字符 |

原始意见只对已授权发起人可见；`review/interpret` 不写状态、不替代 `submit_consensus`。

## 9. 样例

- `contracts/examples/b-planning-result.json`：完整 Plan，`poi_id` 为目录 ID，费用人均 CNY。
- `contracts/examples/b-decision-questions.json`：地点歧义时的待决策问题（3 个选项）。

## 10. 验收记录（2026-11-16）

| 检查 | 结果 |
|---|---|
| `pytest backend/tests -q` | **247 passed, 1 warning**（integration/abcd 基线） |
| 离线 smoke | `ok: true`，Validator 0 error；warnings 含 `待核实｜费用待核实，未计入当前合计：…` |
| 在线 smoke | `ok: true`，真实 DeepSeek 返回完整 Plan，Validator 0 error |
| 协商解读 | deepseek 返回真实模型分析（纯文本、无开发说明）；deterministic 回退简洁模板 |
| Key 安全 | 仅 `backend/.env`；tracked 文件无命中 |

## 11. 已知限制与未解决问题

1. **确认前提示由 C 实现（本批未合入 B 基线）**：C 在 `26bb10b` 新增 `GET /api/trips/{trip_id}/confirmation-preview` 与确认参数 `acknowledged_warnings` / `warnings_token`；B 只需继续把提示写进 `Plan.warnings`（`待核实｜` 前缀兼容，C 第 8 节确认），无需新增必填字段。D 需接确认弹窗。
2. **C 的费用状态已就绪（本批未合入 B 基线）**：C 新增只读字段 `cost_status`/`budget_status`/`cost_warnings`（由 `Plan.warnings` 文字识别）与 Validator 的 `cost_unverified` warning；B 用 `待核实｜费用待核实：…` 文案即可被识别。该改动在 C 分支，集成时合并。
3. **选项→ID 依赖文字标记**：`DecisionQuestion.options` 里的 `〔目录ID:xxx〕` 是 B 侧约定，需 C/D 提交结论时把选中选项（含标记）带上。若剥离标记，B 不再取第一个，而是继续澄清，直到获得明确 ID。
4. 文本解读不撤销硬约束；`facts_provider` 仍只读目录、不消费 `PlanningDataBundle`；执行器沿用 BackgroundTasks（单进程、180 秒、重启标失败、重试需新 `request_id`）。
5. 离线目录无坐标、多数无票价/营业，且无有效路线缓存，二次供数必然产生 `offline_route_missing`（作为 `待核实｜` warning 透出）；真实 POI/交通需按 `A_MAP_SETUP.md` 配高德 Key。
6. **tzdata**：A 已在 `feat/a-data-storage@23c70be` 补进 `requirements.txt` 并更新环境说明；B 分支未合并，本分支 `requirements.txt` 仍无。集成后统一安装并重启。
7. 本批 4 个文件（`b_planning_provider.py`、`test_b_provider.py`、`B_DELIVERY.md`）改动尚未提交；`miniapp/src/manifest.json`（AppID）已在上一个提交 `1b797f8` 入库。

## 12. 需要你 / C / D 验证的点

1. **集成顺序**：本批改动基于旧基线（`bee981e`），A/C/D 都已前移（`309a376` / `26bb10b` / `00bd0bf`）。需负责人把 A/C/D 与本分支合并后在最新集成版本上联调；`main.py` 的 B 装配与 `business_service.py` 的 C 改动（confirm 预览、费用状态）会在合并时冲突，需手工解决。
2. C 用 `b+deterministic` 复测「费用总额=明细之和」「城市归属」「选项不取第一个」，再切 `deepseek` 验证。
3. D 提交群聊结论时把选中选项（含 `〔目录ID:xxx〕`）带上；接 `confirmation-preview` 弹窗与 `cost_status`/`cost_warnings` 展示。
4. `tzdata`：集成后统一 `pip install -r requirements.txt` 并重启；Windows 原机仍需复测时区。
5. 本批 4 个改动尚未提交，是否提交由你决定。
