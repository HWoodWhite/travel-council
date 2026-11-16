# C 模块：业务接口与 Validator 交接

2026-11-16 新增：最终确认前查看提示并明确接受，以及费用未核实的明确状态。B、D 请先看本文第 8、9 节；没有修改成员提交 `accept` 的反馈接口。

本次实现的是 Python/FastAPI 后端业务层。前端页面仍需 D 对接；真实 AI、POI 和地图数据仍需 B/A 接入。不要将测试中的规划器或固定模板演示当作已完成真实 AI。

阅读顺序：D 先看第 3 节 HTTP 约定与第 7 节前端适配；B 看第 4 节 AI 对接；A 看第 5 节存储与事实数据；查找具体实现位置看第 6 节。已实际验证的场景见 [本地测试记录](C_LOCAL_TEST_REPORT.md)。

本文标注的是当前本地分支的实现及建议对接位置，不代表其他组员已接受该设计或完成接入。PlanningProvider、BusinessStore 和本地 BackgroundTasks 是为 C 独立测试准备的方案；若 A/B 已有实现，应共同商定适配方式，不能要求组员无条件重写现有工作。

## 1. 已实现与边界

| 能力 | 实现 |
|---|---|
| 权限 | 新接口均要求登录及真实旅行成员关系；发起人操作另作校验 |
| 需求和成员冻结 | 开始规划后禁止加入、审批加入和修改原始需求；解散后不能继续规划 |
| 异步任务 | 创建返回 202，按任务 ID 轮询；同一旅行同时只运行一个任务 |
| V1/V2/V3 | 成功通过校验才发布版本；最多 3 个 AI 版本；每次生成内部最多修复 2 次 |
| 成员反馈 | 按版本记录，可关联节点；修改意见不能为空；旧版本不能继续收新反馈 |
| 反馈隐私 | 成员只能读取自己的反馈；发起人先提交该版本的反馈再查看全员意见 |
| 协商 | B 返回问题 → 发起人提交群外协商结论 → B 解读 → 发起人确认解读 → 重新发起 V1 |
| 最终确认 | 全员接受后确认；或发起人直接锁定，必须二次确认，记录非全员一致的事实 |
| 手工编辑 | 确认后发起人提交完整计划，支持增删改和重排节点；校验成功才保存 |
| 持久化 | 真实旅行的计划、版本、反馈、任务、协商、确认、手工历史存入 SQLite |
| 并发保护 | request_id 幂等；版本/手工修订号检查；旧异步结果不能覆盖新任务或复活解散旅行 |
| 重启/超时 | 启动时中断任务标记失败；轮询、开始任务及结果回写时检查 180 秒期限 |

当前本地执行器使用 FastAPI BackgroundTasks，**只支持单进程、单 Uvicorn worker**。它不是持久消息队列：重启后的任务不会自动恢复执行，需要新 request_id 重试。超时会阻止结果发布，但不会强杀正在运行的 Python 线程；B 必须给外部请求设置超时。A/B 部署多实例前需要共同更换事务/任务执行适配器。

旧 `demo-trip` 保留原来的只读展示和同步 Mock 生成路径，演示计划仍只在内存中；新业务闭环要用自己创建的真实旅行测试。

## 2. 本地验证步骤

在项目根目录的 PowerShell 执行：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
```

测试强制使用独立内存/临时数据库，不会写入正在使用的旅行数据库。测试覆盖完整版本流程、权限隔离、幂等并发、重启恢复、解散时晚到结果、校验失败不保存。

启动时默认不连接真实规划器。新旅行的生成接口返回 `503 planner_unavailable` 表示 B 尚未接入，不表示登录有问题。

如果要在 Swagger 里测试固定模板联调，先在运行后端的终端按 Ctrl+C，再执行：

```powershell
$env:AUTH_DEV_MODE = "1"
$env:PLANNING_PROVIDER = "mock"
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

这会明确返回 `provider=mock-template`，生成计划附带 Mock 警告。Mock 不会根据成员反馈调整路线。模板是广州/佛山/顺德四天游；创建其他天数或城市会被新 Validator 正常拒绝。

Swagger 操作顺序：

1. 登录并将 **access_token 的值** 填入 Authorize，不要粘贴整段 JSON。
2. 创建旅行，日期例如 `2099-01-01 08:00` 到 `2099-01-04 23:59`，城市为广州、佛山、顺德。
3. 提交自己的需求：budget=5000、pace=balanced、submitted=true，其他字段暂时留空。
4. POST `planning-runs`，使用下面的 V1 示例，保存返回的任务 `id`。
5. GET 任务状态，完成后 GET `plans`；随后提交反馈、修订或确认。

每次新的业务操作换一个 request_id；网络重试同一次操作则保留原来的 request_id。终止/失败的任务不能用相同 ID 重跑。

## 3. D：HTTP 接口约定

下列路径均以 `/api/trips/{trip_id}` 为前缀，携带 Bearer Token。

| 方法 | 后缀 | 使用者与用途 |
|---|---|---|
| POST | `/planning-runs` | 发起人开始/继续 V1，202 |
| POST | `/revise` | 发起人生成 V2/V3，202 |
| GET | `/planning-runs/{run_id}` | 成员轮询任务 |
| GET | `/plans` | 成员查看当前计划；响应新增 manual_revision |
| GET | `/plans/versions` | 成员获取版本列表、手工修订号和确认记录 |
| GET | `/plans/versions/{version}` | 成员读取已有 AI 版本；当前版本包含后续手工修改 |
| POST | `/feedback` | 成员提交/更新当前版本的自己的反馈 |
| GET | `/feedback/me?version=1` | 读取自己的反馈；不传 version 默认当前版本 |
| GET | `/feedback?version=1` | 发起人查看全员反馈；须先提交自己的反馈 |
| GET | `/decisions` | 发起人读取待决策问题与解读 |
| POST | `/decisions/{id}/consensus` | 发起人提交协商结论，异步解读，202 |
| POST | `/decisions/{id}/confirm` | 发起人确认已查看的最新解读 |
| POST | `/confirm` | 发起人最终确认或直接锁定 |
| PUT | `/plans/current` | 发起人保存确认后的完整手工修改 |

旧 `/generate?force=true` 在真实旅行上仍返回原 PlanResponse 格式，但同步等待，可能超过前端 15 秒超时；D 应迁移到 `planning-runs`。旧路径采用固定的首次生成幂等键，失败后请用新异步接口发起重试。

V1 请求：

```json
{"request_id":"planning-v1-001","expected_version":0,"force":false}
```

`expected_version` 是已发布的 AI 版本数量。首次为 0，虽然旧 Trip.current_version 默认值为 1；V2 请求填 1，V3 填 2。`force=true` 明确跳过未提交需求/未提交反馈的成员，不会跳过权限、状态和 Validator。

任务响应示例（字段略）：

```json
{"id":"任务UUID","trip_id":"trip-...","kind":"generate","target_version":1,"status":"pending","provider":"mock-template","retry_count":0,"validation_issues":[],"error":null}
```

每隔 2–3 秒 GET 任务一次。`completed` 后读取 plans；`waiting_for_organizer` 后读取 decisions；`failed/cancelled` 显示 error 并停止轮询。不得把 HTTP 202 当作计划已生成。响应不包含私有原始需求。

成员反馈：

```json
{"plan_id":"trip-...-v1","decision":"needs_changes","content":"第二天下午希望轻松些","node_id":null}
```

每成员每 AI 版本一条记录，重复提交更新自己的记录。仅 accept 可省略 content。V3 出现修改要求进入 manual_resolution；不会生成 V4。

协商结论与解读确认是两个步骤，避免把“提交原文”误当作“同意 AI 解读”：

```json
{"request_id":"consensus-001","expected_revision":0,"content":"我们讨论后决定上午去博物馆"}
```

解读任务完成后重新 GET decisions，查看 interpretation，再提交：

```json
{"expected_revision":1,"acknowledged":true}
```

全部问题确认后，以新的 request_id 再发起 planning-runs。确认解读不会直接生成计划，也不会修改原始成员需求或自动豁免硬约束。

无提示时，全员接受后的确认（有提示时需按第 8 节增加确认字段）：

```json
{"plan_id":"trip-...-v2","expected_manual_revision":0,"direct_lock":false}
```

直接锁定须先展示二次确认（有行程提示时，还须按第 8 节明确接受提示）：

```json
{"plan_id":"trip-...-v3","expected_manual_revision":0,"direct_lock":true,"acknowledged":true}
```

手工编辑：先 GET plans 取得完整 plan 和 manual_revision；修改 days/nodes 后提交：

```json
{"plan_id":"trip-...-v3","expected_manual_revision":0,"plan":{"完整计划":"这里须放完整 Plan 对象"}}
```

上面的 plan 只是位置说明，不能直接执行。增删/重排节点都在完整 Plan 中完成。禁止改 plan.id、trip_id、version；成功后 manual_revision +1，AI version 不变。节点费用和总费用均为同一币种下的人均费用，改费用时须一并维护总额。发生 409 必须刷新，不能强行覆盖。

确认后的手工修改保留旧反馈和最初确认作为历史记录；它们**不表示成员已接受手工修改后的路线**。版本列表返回 `confirmation_applies_to_original=true` 提醒前端说明。手工历史已保存，当前还没有独立回滚/历史读取接口。

新业务错误统一为：

```json
{"detail":{"code":"stale_version","message":"行程版本已变化，请刷新后重试"}}
```

校验失败 422 的 detail 还带 issues（code/severity/message/node_id）。既有接口仍可能返回字符串 detail；D 的错误提示须同时支持字符串和对象。认证失败 401、越权 403、不存在 404、状态冲突 409、请求/行程校验 422、规划器未接入 503。

## 4. B：接入真实 AI

实现 `backend/app/services/planning_port.py` 中的 PlanningProvider：

- `name`：服务标识。
- `generate(context)`：返回完整 Plan；V1 前需要协商时返回 `list[DecisionQuestion]`。不得自行写数据库或更改 Trip 状态。
- `repair(context, plan, issues)`：返回修正的完整 Plan。业务层最多调用两次，不递增 AI 版本。
- `interpret(question, content)`：返回可供发起人确认的解读文本。

context 包括旅行、目标版本、已正式提交的成员需求、上一版计划、上一版反馈和协商记录。仅服务端使用，不能直接序列化到前端。问题和解读应采用可共享的措辞，不包含其他成员未授权披露的原始需求。

在应用装配处（main.py）注册真实实现：

```python
from .services.business_service import business_service
from .services.your_planner import YourPlanner

business_service.provider = YourPlanner()
```

上面的 YourPlanner 是 B 要提供的实现名，不是已经存在的类。不要直接调用旧 WorkflowService.generate_plan：它会自行写状态，并且只保存内存计划。现有 agents/workflow 文件本次保留，便于 B 接续工作。

C 提供的本地执行器仅用于联调；B 若已有队列，可把路由中的 BackgroundTasks 替换为队列投递，再由可信 worker 调用 execute_run。不能向公网开放“任意上传 AI 结果”接口。更换执行器时要同时调整启动恢复和 180 秒超时策略。

当前协商解读是文本，不能安全表达“哪条原始硬约束已被共同撤销”。如果产品需要协商后提高个人预算或取消必去地点，A/B/C 需追加结构化、可确认的约束变更契约；当前实现会继续校验原始硬约束，不会盲目放行。

## 5. A：数据库与事实数据

为让 C 可以独立测试，本次新增隔离的 `BusinessStore`，没有改写原 SQLiteRepository 的表设计。新增 `trip_business_state(trip_id PRIMARY KEY, payload TEXT)` 保存 BusinessState JSON，与旅行状态在同一事务提交。

A 后续可拆成 plans/plan_versions/feedback/runs/decisions 等表；保留 `transaction(trip_id)` 的原子读取、校验、写入语义，并迁移现有 JSON 数据。不能在该事务内调用原仓库的 save_trip 等会自行 commit 的方法。

任务以旅行内 request_id 幂等、对同一旅行串行提交。现在同时使用 SQLite BEGIN IMMEDIATE 和共享 RLock。原有成员管理方法仍不是跨进程原子事务，因此目前不支持多 worker；A 需在生产数据库实现完整的行级锁/条件更新。

通过 `business_service.facts_provider = your_loader` 注册事实数据加载函数，签名 `(trip, plan) -> ValidationFacts`。模型在 `schemas/validation.py`：

- places：按 poi_id 查找；opening_hours 按日期给营业时间窗口，空列表代表当天关闭。
- legs：键为 `上一个node_id->下一个node_id`，包含 duration_minutes 和 walking_minutes。
- node_walking_minutes：按节点 ID 提供节点内部步行分钟数，无步行也须明确提供 0；缺失时不会声称完整验证步行上限。
- 所有时间按行程当地时间；同一旅行当前只支持同一时区。跨日节点须拆分。
- 本版未做币种换算；预算、节点费用和总人均费用须采用同一币种。

Validator 检查天数、节点唯一性、有效时间、重叠、旅行/成员可用时间、人均预算、必去/避开地点、营业时间、已知交通和步行上限。必去/避开地点仅按 POI ID 或完整标题精确匹配。步行统计已知路段加节点内部步行，缺失部分明确返回未验证警告。

缺少营业时间或交通数据会返回 warning；自由文字饮食、无障碍、补充偏好会标为待核实。warning 可发布但必须展示，不能把它渲染成“全部约束已验证”。A/B 后续需要补事实模型和语义核实能力。

## 6. 接口与代码位置对照

本节文件链接相对于仓库，便于组员在 GitHub 或本地编辑器中打开，不依赖任何个人电脑路径。函数名作为定位依据，避免代码调整后行号失效。

### 6.1 按职责查找文件

| 内容 | 实际文件 | 查看或修改的位置 |
|---|---|---|
| 应用入口、路由挂载、业务异常响应、重启恢复 | [backend/app/main.py](../backend/app/main.py) | app.include_router、business_error_handler、lifespan；注册真实 provider 的应用装配位置 |
| 登录身份校验 | [backend/app/dependencies.py](../backend/app/dependencies.py) | get_current_user；各路由通过 Depends 使用 |
| 登录与个人资料 HTTP 入口（既有） | [auth.py](../backend/app/routers/auth.py)、[users.py](../backend/app/routers/users.py) | 登录、读取/修改个人资料 |
| 旅行与成员 HTTP 入口（既有） | [trips.py](../backend/app/routers/trips.py)、[members.py](../backend/app/routers/members.py) | 创建、读取、解散、加入及审批 |
| 旅行状态与成员变更限制 | [trip_service.py](../backend/app/services/trip_service.py) | join_trip、review_join_request、remove_member、dissolve_trip 等 |
| 个人需求 HTTP 入口与提交限制 | [preferences.py](../backend/app/routers/preferences.py) | get_my_preference、save_my_preference；只处理当前用户的需求 |
| 计划、任务、版本、确认、手工修改 HTTP 入口 | [plans.py](../backend/app/routers/plans.py) | 下表列出每个路由函数 |
| 成员反馈 HTTP 入口 | [feedback.py](../backend/app/routers/feedback.py) | submit_feedback、get_my_feedback、get_feedback |
| 协商 HTTP 入口 | [decisions.py](../backend/app/routers/decisions.py) | list_decisions、submit_consensus、confirm_decision |
| C 核心业务规则 | [business_service.py](../backend/app/services/business_service.py) | BusinessService：权限、状态、幂等、版本发布、反馈、确认、手工修改 |
| B 的 AI 适配约定 | [planning_port.py](../backend/app/services/planning_port.py) | PlanningInput、PlanningProvider；LegacyMockProvider 为现有模板适配器 |
| A 的本地业务存储适配入口 | [business_store.py](../backend/app/repositories/business_store.py) | BusinessStore.transaction、recover_interrupted_runs |
| A 的既有 SQLite 仓库 | [sqlite_repository.py](../backend/app/repositories/sqlite_repository.py) | 用户、会话、旅行、成员和需求存取；不在此处直接新增真实旅行版本的内存存储 |
| 确定性 Validator | [business_validator.py](../backend/app/validators/business_validator.py) | validate_plan；[plan_validator.py](../backend/app/validators/plan_validator.py) 仅转导该函数，新增规则应写在实际实现文件 |
| 请求、响应和业务状态模型 | [business.py](../backend/app/schemas/business.py) | RunRequest、RunView、ConfirmPlan、ManualPlanUpdate、反馈/协商响应及 BusinessState |
| 计划、需求、反馈输入模型 | [plan.py](../backend/app/schemas/plan.py)、[preference.py](../backend/app/schemas/preference.py)、[feedback.py](../backend/app/schemas/feedback.py) | Plan、PreferencePayload、FeedbackPayload |
| A/B 提供的可信事实格式 | [validation.py](../backend/app/schemas/validation.py) | ValidationFacts、PlaceFacts、LegFacts |
| 新增业务测试 | [test_business_api.py](../backend/tests/test_business_api.py)、[test_business_persistence.py](../backend/tests/test_business_persistence.py)、[test_business_validator.py](../backend/tests/test_business_validator.py) | 分别覆盖 HTTP/业务流程、持久化与恢复、校验规则 |

### 6.2 HTTP 路径到函数的对应关系

以下路径前缀统一为 `/api/trips/{trip_id}`。业务函数列未注明类名的均属于 BusinessService。

| 方法与路径后缀 | Router 文件与函数 | 业务处理函数 | 请求 → 响应模型 |
|---|---|---|---|
| POST `/planning-runs` | plans.py：start_planning | start_run；后台 execute_run | RunRequest → RunView，202 |
| POST `/revise` | plans.py：revise_plan | start_run(kind="revise")；后台 execute_run | RunRequest → RunView，202 |
| GET `/planning-runs/{run_id}` | plans.py：get_planning_run | get_run | 路径参数 → RunView |
| GET `/plans` | plans.py：get_current_plan | get_plan（真实旅行） | 路径参数 → PlanResponse |
| GET `/plans/versions` | plans.py：list_versions | list_versions | 路径参数 → VersionOverview |
| GET `/plans/versions/{version}` | plans.py：get_version | get_plan(version=...) | 路径参数 → PlanResponse |
| POST `/confirm` | plans.py：confirm_plan | confirm_plan | ConfirmPlan → ConfirmationRecord |
| PUT `/plans/current` | plans.py：update_plan | update_manual_plan | ManualPlanUpdate → ManualUpdateResponse |
| POST `/feedback` | feedback.py：submit_feedback | submit_feedback | FeedbackPayload → FeedbackRecord |
| GET `/feedback/me` | feedback.py：get_my_feedback | get_feedback(own=True) | 可选 version 查询参数 → FeedbackRecord 或 null |
| GET `/feedback` | feedback.py：get_feedback | get_feedback | 可选 version 查询参数 → FeedbackOverview |
| GET `/decisions` | decisions.py：list_decisions | get_decisions | 路径参数 → DecisionRecord 列表 |
| POST `/decisions/{decision_id}/consensus` | decisions.py：submit_consensus | submit_consensus；后台 execute_run | ConsensusRequest → RunView，202 |
| POST `/decisions/{decision_id}/confirm` | decisions.py：confirm_decision | confirm_decision | ConfirmDecision → DecisionRecord |
| GET `/preferences/me` | preferences.py：get_my_preference | Router 检查成员身份后调用 SQLiteRepository.get_preference | 路径参数 → PreferenceRecord 或 null |
| PUT `/preferences/me` | preferences.py：save_my_preference | Router 检查阶段及提交状态后调用 SQLiteRepository.save_preference | PreferencePayload → PreferenceRecord |
| POST `/generate`（兼容） | plans.py：generate_plan | 真实旅行调用 start_run、execute_run、get_plan | force 查询参数 → PlanResponse；新页面建议改用异步接口 |

`demo-trip` 的 generate/get plans 仍走旧 WorkflowService；以上其他新业务接口要求真实成员关系，不适用于此演示房间。

注意：[schemas/decision.py](../backend/app/schemas/decision.py) 中旧 DecisionConfirmation(content) 仍保留，但新协商确认 Router 已使用 schemas/business.py 中的 ConfirmDecision。组员应以实际 Router 引用及 Swagger 为准，不应继续按旧模型发送确认请求。

### 6.3 调用方向和职责边界

```text
D 的页面和请求模块
  → C 的 routers：接收请求、校验请求模型、获取当前用户
  → C 的 BusinessService：检查成员权限、状态和版本
  → A 的存储适配：原子保存业务状态

规划任务的执行路径
  → B 的 PlanningProvider：生成、修复或解读
  → A/B 的 facts_provider：加载可核实的事实数据
  → C 的 Validator：检查返回计划
  → C 的 BusinessService：通过校验后提交版本与状态
```

`PlanningProvider` 是服务端 Python 适配约定，不是给前端调用的 HTTP 接口。D 调用 Router 的 URL；B/A 通过服务端适配器衔接。业务函数可以查验用户条件，但原始个人需求不得直接随任务响应返回前端。

## 7. A/B/D 对接时的具体修改入口

以下为对当前代码的对接建议，不是已经完成的工作，也不重新分配组员职责。

| 对接方 | 先看哪里 | 当前需要对齐的内容 |
|---|---|---|
| A | business_store.py、sqlite_repository.py、schemas/validation.py | 确认表结构与迁移方式、保留事务语义；明确 POI ID、营业时间、交通耗时、步行和费用口径；通过 facts_provider 返回事实数据 |
| B | planning_port.py、business_service.py 的 execute_run、main.py | 确认或适配现有 AI 输入输出；接收正式需求及前版反馈；返回完整计划/协商问题/解读；约定超时、修复和任务执行方式 |
| C | routers、schemas、business_service.py、business_validator.py | 维护业务接口、状态与版本规则；与 A/B/D 同步变更契约并补测试 |
| D | 下表列出的 services/modules、request.ts、types | 按请求模型封装调用、处理 202 后轮询、显示 warning/error、反馈和版本；对接确认与完整计划手工编辑 |

### 7.1 前端当前代码与新接口的差异

| D 的修改位置 | 核对到的当前实现 | 新接口需要的适配 |
|---|---|---|
| [services/modules/plans.ts](../miniapp/src/services/modules/plans.ts) | 只有同步 generate 和读取当前计划 | 增加启动任务、轮询、revise、版本列表、confirm、手工编辑；长任务改走 planning-runs |
| [services/modules/feedback.ts](../miniapp/src/services/modules/feedback.ts) | 提交返回类型为 void | 对齐 FeedbackRecord，增加本人反馈及发起人汇总读取方法 |
| [services/modules/decisions.ts](../miniapp/src/services/modules/decisions.ts) | confirm 仍向旧路径提交 `{content}` | 新增 consensus 原文提交与解读轮询；confirm 改传 expected_revision 和 acknowledged，不能继续提交旧格式 |
| [services/request.ts](../miniapp/src/services/request.ts) | 15 秒超时；detail 按字符串解析 | 支持旧字符串、新业务错误对象及 FastAPI 422 校验数组；不要将 202 当作计划已经完成 |
| [types/plan.ts](../miniapp/src/types/plan.ts) | 尚无 poi_id 和 manual_revision | 对齐后端 Plan/PlanResponse，补任务、反馈、协商、确认与手工编辑响应类型；保持字段名 snake_case |
| [services/modules/preferences.ts](../miniapp/src/services/modules/preferences.ts) | 已有 getMine/saveMine 需求接口封装 | 显示草稿/正式提交区别，正确处理已提交或规划后被锁定的 409；方法名以文件实际导出为准 |

前端上述文件本次没有修改。直接使用旧 decisions.confirm({content}) 会与新请求模型不匹配，必须联调后再把该流程接到正式页面。

### 7.2 联调前需共同确认的事项

- A/B/C：协商后若允许撤销必去地点或提高预算，先定义结构化约束变更及确认机制，当前实现不支持文本解读直接覆盖硬约束。
- B/C：确定沿用本地 BackgroundTasks 还是接入 B 的任务执行器；生产多进程需要同步调整恢复、锁和超时策略。
- C/D：确认新业务错误的展示、版本号含义，以及手工修改后“原确认只适用于修改前计划”的提醒。
- A/B/C/D：完成真实数据和多人账号联调后，再更新测试记录中的待测项；不能用本地 Mock 成功代替真实规划验收。

## 8. 最终确认前的提示（2026-11-16）

只改发起人的最终确认，不增加成员 `POST /feedback` 的必填字段。已知错误仍走原来的生成/编辑校验；本功能不重新查询地图、不保证数据实时，也不修改费用数字或宣布预算已核实。

### D：弹窗与接口

点击最终确认前，发起人先请求 `GET /api/trips/{trip_id}/confirmation-preview`：

```json
{
  "plan_id": "trip-example-v2",
  "manual_revision": 0,
  "warnings": ["缺少该日期的营业时间，尚未验证", "待核实｜部分费用待核实"],
  "requires_warning_acknowledgement": true,
  "warnings_token": "服务端返回的字符串，原样传回",
  "cost_status": "unverified",
  "budget_status": "undetermined",
  "cost_warnings": ["待核实｜部分费用待核实"]
}
```

`requires_warning_acknowledgement=true` 时，逐条展示 `warnings`，按钮为“返回查看”和“已了解，继续确认”。返回/关闭弹窗不调用 POST，不写入任何确认；继续按钮只有用户明确点击后才能提交以下请求，不自动勾选或自动重试确认：

```json
{
  "plan_id": "trip-example-v2",
  "expected_manual_revision": 0,
  "direct_lock": false,
  "acknowledged_warnings": true,
  "warnings_token": "原样使用预览接口返回值"
}
```

请求路径仍为 `POST /api/trips/{trip_id}/confirm`。`warnings_token` 绑定计划 ID、手工修订号和提示内容，只用于识别过期弹窗，不是身份令牌，也不能证明用户真的阅读了文字。预览接口仅发起人可调用；它不保证当前已经满足全员接受等条件。

有提示却未明确接受、未带 token 或 token 过期时，返回 409，`detail.code=warning_acknowledgement_required`。`detail` 同时包含完整预览字段，D 重新展示提示并等待用户操作，不能直接自动补参数重试。计划/修订号过期仍按原规则返回 `stale_version`。

无提示时 `warnings=[]`、`requires_warning_acknowledgement=false`，原确认请求可继续使用。直接锁定需要原来的 `direct_lock=true, acknowledged=true`，且有提示时还要同时提交 `acknowledged_warnings=true` 和最新 token；两种确认不能互相代替。原有身份、旅行状态及全员接受检查仍生效。

成功后 `ConfirmationRecord` 新增 `manual_revision`、`acknowledged_warnings`、`warnings`、`warnings_token`，与原有 `plan_id/user_id/confirmed_at` 一起保存。`GET /plans/versions` 的 `confirmation` 可读取记录。确认不会清除 `Plan.warnings`，页面仍展示原提示，不写“所有信息已核实”。旧确认记录缺字段时按 false/空列表/null 读取，不补造历史知情确认。

### B：继续返回现有 Plan.warnings

无需为本次提醒让 B 新增必填的供数或费用输入字段。把营业、交通、费用等需要用户知道的提示写在 `Plan.warnings` 中，保留已有 C 校验提示；不要在修订或确认时静默清空。C 的最终确认弹窗展示全部非空提示并去重，不靠“金额为 0”或某个固定中文关键词筛选；因此 `待核实｜` 和现有校验文案都兼容，普通注意事项也会展示。费用专用状态的识别规则另见第 9 节。

`warnings` 必须是可向用户公开的说明，不得放密钥、内部异常堆栈或成员私密原始需求。已知硬冲突应继续交给 Validator/失败流程处理，不能改写成普通 warning 来绕过。费用总额来源、估算/未知的结构化表示仍是独立待办，本改动不表示它们已解决。

### A：记录保存

新增字段随原有 `BusinessState.confirmation` JSON 保存，无须新增表或补齐景点数据。保留这些字段的序列化与读取即可；旧记录兼容默认值。若后续手工修改行程，原确认及提示快照仍只针对修改前的版本，沿用 `confirmation_applies_to_original` 行为。

### 本轮验证

当前 C 分支后端测试为 47 passed（含第 9 节费用状态）。覆盖关闭弹窗不修改状态、漏确认时拒绝、提示/版本过期、普通成员越权、直接锁定不绕过提示、无提示兼容、确认后保留警告、重复确认以及重启后记录保留。尚未与 D 的实际弹窗联调；本轮未调用真实模型。

## 9. 费用未核实状态（2026-11-16）

本轮只把已有费用警告转换成前端可直接读取的状态，并补上校验提示；不重算 `estimated_cost_per_member`、不修改节点 `estimated_cost`，不把节点合计称为已核实小计。总额和明细的差额、估算依据及未包含的支出仍须由 B/C 另行确定。

### 返回位置与字段

当前方案、历史版本、手工保存等响应中的 `plan` 对象新增三个只读字段；`GET /confirmation-preview` 及其 409 提示响应也在顶层包含同样三个字段：

```json
{
  "estimated_cost_per_member": 1200,
  "cost_status": "unverified",
  "budget_status": "undetermined",
  "cost_warnings": ["待核实｜部分门票费用未知"]
}
```

上例仅展示 Plan 的相关字段，1200 是原方案中的预计金额，不代表本次已经核实的价格。

| 字段 | 值 | 意义与 D 展示要求 |
|---|---|---|
| cost_status | unverified | 识别到费用未核实提示；显示“费用不完整，部分项目待核实” |
| cost_status | not_assessed | 未识别到费用专用提示，但尚无完整费用核实依据；不等于费用完整或免费 |
| budget_status | undetermined | 存在费用未核实项，不能仅因当前数字低于预算就显示“整趟未超预算” |
| budget_status | not_assessed | 尚未对费用完整性和全程预算作出肯定结论；不能显示“预算已核实通过” |
| cost_warnings | 字符串数组 | 已识别的费用提示，去除空白并去重，D 逐项展示 |

这两个状态不是替代原来的 `ValidationIssue`。若金额已超过预算，原 `budget_exceeded` error 仍然拦截，不能用 undetermined 或用户已了解提示来豁免。当前没有 `verified`、`complete`、`within_budget` 等肯定状态；不能通过“没有费用警告”推断费用完整。

### C 的识别与校验

- 数据来源是 `Plan.warnings`，不是金额是否为 0。目前兼容包含 `cost_unverified` 标记的文字，或同条文字同时含费用词（费用、票价、门票、价格、金额）与未知词（待核实、未核实、未知、未验证、不完整、未提供、缺少、缺失）。B 推荐使用明确文案，如 `待核实｜费用待核实：...`，一条提示描述一类问题。
- 此为过渡性的文字识别，不能替代结构化费用明细。未识别的其他警告仍在原 `warnings` 和最终确认弹窗中保留，不会丢弃；仅营业/交通耗时未知不会自动认定费用未知。
- 识别到费用警告后，Validator 增加 `code=cost_unverified, severity=warning`，提示“费用信息不完整，不能判断整趟行程未超预算”。生成仍可发布草案，原有超预算、金额非法等 error 检查不变。
- 三个字段由 C 根据当前方案提示计算。B、D 不必填写，传入 `cost_status=verified` 等值也不会使 C 放行或覆盖计算结果。原金额保持原样，不新增“已知费用小计”，因为现有数据不能区分节点金额是估算还是已核实。
- 用户最终确认后仍返回 unverified/undetermined，不清除费用警告。历史版本按各自的 warnings 计算；旧记录无新字段也能读取，无需数据库迁移。

### B、D 分别需要做什么

B 继续保留并准确描述未知费用，把总额、明细、估算和遗漏项目的问题另行修正；不要把“用户已接受”写成“费用已核实”。费用字段由 `backend/app/schemas/plan.py` 计算，校验提示在 `backend/app/validators/business_validator.py`，确认预览由 `backend/app/services/business_service.py` 返回。

D 在前端 Plan 和确认预览类型中增加以上字段；根据状态显示“费用待核实”或“费用尚未核实完整”，逐项显示 cost_warnings。不得把数值 0 自动显示为“免费”，也不得仅因金额低于成员预算显示“整趟未超预算”。弹窗操作仍按第 8 节处理，费用状态不会因用户点击继续而改变。本轮未修改 miniapp 文件，需要 D 接入后验证页面。

### 验证结果

新增测试覆盖中英文费用提示、无提示和真实零金额不作肯定判断、超预算 error 不被 warning 覆盖、返回金额不变、序列化后状态仍有效且不能由传入值伪造、正式生成/当前计划/历史计划/确认预览/最终确认后的状态一致。全部后端测试 47 passed；一次依赖弃用提示不影响测试结果。本轮未执行真实 AI 或前端端到端测试。
