# 智游plan 数据字典（按当前代码核对）

## A 增量：目录、升级与快照

沿用原有用户、旅行和 C 的业务 JSON。新增结构由 `backend/app/repositories/migrations.py` 管理：

| 表/字段 | 用途和约束 |
|---|---|
| `schema_migrations(version, applied_at)` | 已完成扩展升级版本，version主键；一次事务应用全部待升级项 |
| `catalog_pois(id, city, payload, updated_at)` | 稳定地点ID主键，完整Poi JSON；按city/id索引查询 |
| `catalog_routes(from_poi_id, to_poi_id, mode, payload, updated_at)` | 起点/终点/方式复合主键；导入时在同一事务检查端点存在 |
| `trip_business_state.revision` | 新增非空整数，默认0；存储修订号，与AI版本/人工修订号分开 |
| `planning_input_snapshots(trip_id, run_id, request_id, payload)` | `(trip_id,run_id)`主键及`(trip_id,request_id)`唯一约束；不可变输入快照，仅服务端读取 |
| `catalog_pois.province/category` | 升级3新增检索列与索引，旧记录回填；官方未知城市在JSON中为null，索引列用空串表示未知 |

升级5新增：

| 表 | 字段及约束 |
|---|---|
| poi_aliases | alias_id主键、canonical_id、checked_at、review_note、source_url；显式复核且禁止循环 |
| acquisition_cache | cache_key主键、payload、expires_at(epoch秒) |
| map_usage | id主键、family、endpoint、reserved_at(epoch秒)、outcome；尝试账本，不含Key |
| map_rate_slot | scope主键、reserved_at；同库全局间隔预约 |
| planning_data_bundles | id主键、trip_id、run_id、request_hash、payload、created_at；trip/run/hash唯一，不可变 |

Poi新增details_observed_at、aliases、parent_poi_id、entrance_location/exit_location、ticket_checked_on/walking_checked_on、date_reviews。普通搜索不会给详情原文或价格续期。date_reviews以ISO日期为键，每项含windows、last_entry、evidence。Route新增alternatives（最多5个）、实际使用的起终点坐标及入口使用标记；方案包含总步行、最长连续步行和segments。分段耗时单位为秒，摘要为分钟，未知不填0。

统一供数模型在schemas/planning_data.py，版本1；返回ready/needs_clarification/needs_data/unavailable，包含逐地点、逐路段、字段质量及issues。当前JSON Schema用`scripts/prepare_data.py schema`生成，详见[A正式交付](A_DELIVERY.md)。PlanningInput新增可选run_id以绑定规划任务；默认业务校验仍读目录，不自动消费该包。

升级4将旧目录的省级地区标签统一为简称，例如“广东省→广东”“北京市→北京”，同步JSON与索引列，保持地点ID及来源不变。新数据及省份查询参数使用同一规范，避免官方与地图数据分成两组。

快照保留旅行、正式需求、上一版计划及对应反馈、协商、基础/目标版本、运行/请求ID和未提交成员ID。与运行记录、旅行状态一起提交；新worker使用快照，历史任务没有的快照不伪造回填。

目录JSON字段以 `schemas/catalog.py` 为准：来源和核实日期必填；未知数值为null；开放窗口采用ISO星期1–7及日期例外，缺星期表示未知，空窗口表示关闭。周历和路线有维护有效期；每个地点带时区；当前事实适配只支持Asia/Shanghai。交通质量为verified/estimated/unknown，费用0为有依据的该项零金额、null为未知；费用CNY人均，耗时分钟，坐标须与坐标系一起提供。

完整说明、数据来源与覆盖限制见[A交付](A_DELIVERY.md)。

官方数据包及资源哈希见 `backend/data/catalog/official_mct.manifest.json`。地点新增可空的省份、城市、地址、景区等级、供应商标识和营业原文；类别扩展hotel。路线新增供应商、带时区的查询时间及服务日期，仍按方向和方式保存最近缓存，不是历史票价数据库。政府目录来源与地名社区参考表的区别见 [A交付的数据来源](A_DELIVERY.md#3-数据来源覆盖与语义)。

> 前四节保留 2026-11-11 基线；2026-11-12 C 业务扩展见第 5 节，覆盖旧的“计划未持久化/反馈未实现”描述。最终字段以 schemas 和 Swagger 为准。

## 1. API 模型

### User

| 字段 | 类型/约束 | 可空 | 实际含义 |
|---|---|---:|---|
| `id` | string | 否 | 内部用户 ID，当前为 `user-` + 随机 12 位十六进制 |
| `nickname` | string | 否 | 新用户默认“微信用户”；更新接口限制 1–20 字符 |
| `avatar_url` | string | 是 | 相对静态路径或开发模式 data URL |
| `gender` | `female \| male` | 是 | 前端 onboarding 视为必填，但首次资料未完成时 API/数据库允许空 |
| `created_at` | datetime | 否 | 创建时间 |
| `updated_at` | datetime | 否 | 资料更新时间 |

OpenID 只存在 SQLite，不属于 API `User`。客户端不会获得微信 `session_key` 或 AppSecret。

### Auth 模型

| 模型 | 字段 |
|---|---|
| `WechatLoginPayload` | `code: string(min 1)`；`device_id: string(8–80)` |
| `AuthResponse` | `access_token: string`；`token_type: "bearer"`；`user: User` |

### Trip

| 字段 | 类型/约束 | 可空 | 实际含义 |
|---|---|---:|---|
| `id` | string | 否 | 真实旅行当前为 `trip-` + 8 位随机十六进制；另有 `demo-trip` |
| `title` | string | 否 | 创建请求限制 1–30 字符 |
| `start_date` | string | 否 | `YYYY-MM-DD`，由服务层解析 |
| `start_time` | string | 否 | `HH:mm`；模型默认 `09:00` |
| `end_date` | string | 是 | 创建接口要求提供；兼容模型允许空 |
| `end_time` | string | 是 | 创建接口要求提供；兼容模型允许空 |
| `days` | integer 1–5 | 否 | 从开始/结束涉及的日历日计算 |
| `status` | `TripStatus` | 否 | 见状态枚举 |
| `current_version` | integer | 否 | 默认 1；当前生成流程不会递增 |
| `organizer_id` | string | 否 | 发起人的用户 ID |
| `invite_code` | string | 否 | 真实旅行为 6 位大写十六进制 |
| `cities` | `CityStop[]` | 否 | 创建时是候选城市集合，不代表顺序 |
| `members` | `Member[]` | 否 | 嵌入旅行 JSON 的快照；读取时补全资料和提交状态 |

### TripStatus

| 值 | 当前主动写入 | 含义/现状 |
|---|---:|---|
| `collecting` | 是 | 创建旅行后的需求收集阶段 |
| `ready_to_plan` | 否 | 预留；踢人规则允许此状态 |
| `planning` | 否 | 预留 |
| `awaiting_decision` | 否 | 预留 |
| `reviewing` | 是 | Mock 计划生成成功后 |
| `revising` | 否 | 预留 |
| `manual_resolution` | 否 | 预留 |
| `confirmed` | 否 | 预留 |
| `dissolved` | 是 | 发起人解散旅行后 |

枚举存在不等于对应流程已经实现。

### Member

| 字段 | 类型 | 实际含义 |
|---|---|---|
| `id` | string | 当前直接使用用户 ID |
| `nickname` | string | 嵌入快照；读取时优先使用用户表的非默认昵称 |
| `submitted` | boolean | 读取时按 `trip_preferences.submitted` 动态计算 |
| `avatar` | string | 用户头像 URL/data URL；无头像时可能是昵称首字或默认 emoji |
| `role` | `organizer \| member` | 旅行内角色 |

### CityStop

| 字段 | 类型 | 可空 | 实际含义 |
|---|---|---:|---|
| `city` | string | 否 | 城市名称 |
| `day_start` | integer | 是 | 当前创建时为空 |
| `day_end` | integer | 是 | 当前创建时为空 |
| `theme` | string | 否 | 创建时为等待后续规划的固定文案 |

### TripCreate / JoinTripPayload

| 模型 | 字段约束 |
|---|---|
| `TripCreate` | `title` 1–30；日期时间字符串；`cities` 数组 1–5；`organizer_nickname` 1–20，默认“我” |
| `JoinTripPayload` | `invite_code` 恰好 6 字符；`nickname` 1–20 字符 |

### PreferencePayload / PreferenceRecord

| 字段 | 类型/约束 | 默认 | 实际含义 |
|---|---|---|---|
| `budget` | number，`>= 0`，可空 | `null` | 集体行程预算；正式提交要求 `> 0` |
| `pace` | `relaxed \| balanced \| packed`，可空 | `null` | 旅行节奏；正式提交必填 |
| `interests` | string[] | `[]` | 兴趣标签 |
| `must_visit` | string[] | `[]` | 必去地点/体验；当前 Mock 生成未读取 |
| `avoid` | string[] | `[]` | 希望避开的内容；当前 Mock 生成未读取 |
| `available_from` | string，可空 | `null` | 兼容旧表单字段，当前页面已不收集 |
| `available_until` | string，可空 | `null` | 兼容旧表单字段，当前页面已不收集 |
| `walking_limit_minutes` | integer 0–600，可空 | `null` | 单次连续步行上限 |
| `dietary_restrictions` | string[] | `[]` | 饮食限制标签 |
| `dietary_note` | string，可空 | `null` | 自然语言饮食习惯 |
| `accessibility_needs` | string，可空 | `null` | 兼容旧字段，当前页面已不单独收集 |
| `note` | string，可空 | `null` | 其他补充说明 |
| `submitted` | boolean | `false` | `true` 后后端禁止再次更新 |
| `trip_id` | string | — | 仅 `PreferenceRecord`，所属旅行 |
| `user_id` | string | — | 仅 `PreferenceRecord`，所属用户 |
| `updated_at` | datetime | — | 仅 `PreferenceRecord`，保存时间 |

当前没有字段级最大文本长度、标签数量或去重校验。需求只允许本人读写；其他成员和发起人只能从 `Member.submitted` 看到完成状态。

### PlanResponse / Plan

`PlanResponse` 包含 `trip_id: string`、`version: integer`、`plan: Plan`。

| Plan 字段 | 类型/约束 | 含义 |
|---|---|---|
| `id` | string | 计划 ID；当前来自固定模板 |
| `trip_id` | string | 所属旅行，Mock Agent 会替换 |
| `version` | integer | 当前取旅行 `current_version` |
| `name` | string | Mock Agent 固定改为“AI 协调行程” |
| `score` | integer | 模板综合分；模型未限制 0–100 |
| `estimated_cost_per_member` | number | 模板人均估算费用 |
| `pace` | `relaxed \| balanced \| packed` | 计划节奏 |
| `summary` | string | 摘要 |
| `warnings` | string[] | 提示列表，默认空 |
| `days` | `PlanDay[]` | 每日计划 |

### PlanDay / TimelineNode / InspirationLink

| 模型 | 字段 |
|---|---|
| `PlanDay` | `day: integer`；`city: string`；`theme: string`；`nodes: TimelineNode[]` |
| `TimelineNode` | `id`；`type`；`city`；`title`；`start_time`；`end_time`；`estimated_cost`；`description`；`inspirations` |
| `InspirationLink` | `platform`；`title`；`source_url`；`cover_url` |

`TimelineNode.type` 仅允许 `poi`、`intercity_transport`、`meal`、`rest`。`estimated_cost` 默认 0；该默认不代表A的未知费用已确认免费。B不能通过省略字段或null转0来绕过未知价格；硬预算处理见[A接入费用契约](A_INTEGRATION.md#33-费用字段契约)。时间字段是字符串，Pydantic 本身不校验格式；Validator 按 `HH:mm` 解析。

`InspirationLink.platform` 仅允许 `xiaohongshu`、`other`，默认 `xiaohongshu`；当前内容来自固定 JSON，没有真实抓取或平台 API。

### Feedback / Decision（仅模型存在，接口固定 501）

| 模型 | 字段 |
|---|---|
| `FeedbackPayload` | `plan_id: string`；`decision: accept \| needs_changes`；`content?: string`；`node_id?: string` |
| `DecisionConfirmation` | `content: string` |

当前没有 Feedback、Decision 的数据库表和成功响应模型。

### AgentRunContext / ValidationIssue（内部模型）

| 模型 | 字段 |
|---|---|
| `AgentRunContext` | `run_id`、`trip_id`、`ai_draft_number(1–3)`、`status`、`validation_issues[]`、`retry_count(0–2)` |
| `ValidationIssue` | `code`、`severity(warning/error)`、`message`、`node_id?` |

Agent 运行状态允许 `pending`、`running`、`waiting_for_organizer`、`completed`、`failed`。当前上下文只在进程字典中，未对外暴露；自动 repair/retry 没有执行。

## 2. SQLite 实际表

数据库默认 `backend/data/travel_council.db`，可由 `TRAVEL_COUNCIL_DB_PATH` 覆盖。SQLite 没有声明枚举约束；枚举主要由 Pydantic 和服务层维护。

### `users`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `id` | TEXT | PRIMARY KEY |
| `openid` | TEXT | NOT NULL, UNIQUE；不返回客户端 |
| `nickname` | TEXT | NOT NULL |
| `avatar_url` | TEXT | 可空 |
| `gender` | TEXT | 可空；迁移会把男女以外的既有值清空 |
| `created_at` | TEXT | NOT NULL，ISO datetime |
| `updated_at` | TEXT | NOT NULL，ISO datetime |

### `sessions`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `token` | TEXT | PRIMARY KEY；原始 token 的 SHA-256 十六进制摘要 |
| `user_id` | TEXT | NOT NULL，引用 `users(id)` |
| `expires_at` | TEXT | NOT NULL，ISO datetime |

没有会话清理任务；查询时通过 `expires_at > now` 排除过期会话。

### `trips`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `id` | TEXT | PRIMARY KEY |
| `payload` | TEXT | NOT NULL；完整 `Trip` JSON，包括成员快照 |
| `created_at` | TEXT | NOT NULL |
| `updated_at` | TEXT | NOT NULL；每次 `save_trip` 更新 |

应用启动时若不存在 `demo-trip`，会从 `contracts/examples/trip.json` 写入。

### `trip_memberships`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `trip_id` | TEXT | 复合主键；引用 `trips(id)` |
| `user_id` | TEXT | 复合主键；引用 `users(id)` |
| `role` | TEXT | NOT NULL，业务值 organizer/member |
| `joined_at` | TEXT | NOT NULL |
| `archived_at` | TEXT | 可空；非空表示该用户已移入回收站 |

索引：`idx_memberships_user(user_id)`。当前连接未显式执行 `PRAGMA foreign_keys=ON`，不要假设 SQLite 会自动级联或阻断引用操作。

### `trip_preferences`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `trip_id` | TEXT | 复合主键 |
| `user_id` | TEXT | 复合主键 |
| `payload` | TEXT | NOT NULL；完整 `PreferencePayload` JSON |
| `submitted` | INTEGER | NOT NULL，0/1；用于快速补全成员状态 |
| `updated_at` | TEXT | NOT NULL |

踢出成员时会显式删除该用户在该旅行的需求。

### `trip_join_requests`

| 列 | SQLite 类型 | 约束/说明 |
|---|---|---|
| `trip_id` | TEXT | 复合主键 |
| `user_id` | TEXT | 复合主键 |
| `nickname` | TEXT | NOT NULL |
| `status` | TEXT | NOT NULL；当前写入 `removed`、`pending`、`rejected`、`approved` |
| `requested_at` | TEXT | NOT NULL；每次状态写入会刷新 |

## 3. 未进入 SQLite 的数据

| 数据 | 当前位置 | 后果 |
|---|---|---|
| 当前 Plan | `SQLiteRepository.plans` 进程字典 | 后端重启丢失；没有历史版本 |
| AgentRunContext | `WorkflowService.runs` 进程字典 | 重启丢失；没有查询接口 |
| 固定计划模板 | `contracts/examples/plans.json` | 所有旅行生成时取同一首个模板 |
| 头像二进制 | `backend/data/avatars/` | 数据库只保存路径；没有清理/对象存储 |
| 用户旅行需求模板 | uni-app 本地存储 | 只在当前设备有效，换设备不恢复 |
| 首页/待办派生状态 | 前端运行时计算 | 没有服务端待办表 |

## 4. 当前一致性和演进注意事项

1. 成员同时存在于 `trips.payload.members` 与 `trip_memberships`。踢出、批准重入等变更必须保持两者同步。
2. 昵称、头像和提交状态读取时动态补全，但旅行 JSON 仍保留旧快照。
3. 个人删除只修改 membership 的 `archived_at`；不会删除 `trips`、头像或其他成员数据。
4. 个人归档不会从 `trips.payload.members` 移除成员；其他有效成员仍可能在旅行成员快照中看到该用户。踢出成员才会同时删除成员快照和 membership。
5. 回收站超期清理发生在读取回收站时，不是定时任务。
6. 当前计划、反馈、决策和版本历史没有持久化结构；实现后必须先补充表设计与 API 契约。
7. `prototype.html` 中的节点详情、反馈汇总、锁定终版和人工编辑字段不是现有后端数据模型的一部分。

## 5. C 业务扩展（2026-11-12）

新增 `trip_business_state` 表：`trip_id TEXT PRIMARY KEY`，`payload TEXT NOT NULL`。JSON 对应 `schemas/business.py::BusinessState`，和 Trip 状态在同一事务写入。A 可在保持事务语义的前提下拆表并迁移数据。

| 数据 | 含义 |
|---|---|
| plans | 已发布完整计划列表，最多 3 个 AI 版本 |
| feedback | `version:user_id` 键，每成员每版本一条；含 plan_id、decision、content、node_id、updated_at |
| runs | StoredRun 字典；持久化幂等键、目标版本、前状态、重试次数和校验问题 |
| active_run_id | 当前运行任务，同一旅行最多一个 |
| decisions | 协商问题、原文、解读、revision、状态 |
| confirmation | 确认人、计划、时间、direct_lock 和 unanimous |
| manual_revision | 手工修订计数，与 AI version 分开 |
| manual_history | 每次手工修改前的完整计划快照；没有公开读取/回滚接口 |

新增 RunRequest、RunView、ConfirmPlan、ManualPlanUpdate、ConsensusRequest、ConfirmDecision，详见 [请求示例](C_BACKEND_HANDOFF.md)。RunView 不暴露 request_id、fingerprint、原始个人需求等内部数据。

PlanResponse 新增 manual_revision（默认 0），TimelineNode 新增可空 poi_id；原有计划字段兼容。费用统一按人均、同一币种表达，禁止 NaN/Infinity。PreferencePayload 可用时间须为当地 `YYYY-MM-DD HH:mm`，结束晚于开始；FeedbackPayload 在 needs_changes 时要求非空文字。

验证事实模型定义在 schemas/validation.py。PlaceFacts 记录按日期营业窗口，LegFacts 记录节点间交通和步行分钟数。该事实输入来自服务端 A/B 适配器，不接受手工编辑客户端提交的“已验证”标记。

原始成员需求继续仅通过 preferences/me 对本人开放；反馈及任务返回不会直接包含其他成员的原始需求。旧 demo-trip 的计划/AgentRunContext 仍保留内存路径，真实旅行改走 BusinessStore。
