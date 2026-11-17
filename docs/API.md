# 智游plan API 文档（按当前代码核对）

## A 增量：只读地点与交通目录

以下接口要求原有 Bearer Token，返回字段模型见 `backend/app/schemas/catalog.py`，对接说明见 [A 模块交接](A_DELIVERY.md)。写入仅通过本地导入/采集 CLI，不提供公共写接口。

省级地区标签统一为简称，“广东”与“广东省”查询得到相同结果；API返回规范简称。城市继续沿用项目标签“广州/佛山/顺德”，不自动把顺德并入佛山查询结果。未知城市、票价和开放信息保持null。

| 方法 | 路径 | 返回 |
|---|---|---|
| GET | `/api/catalog/pois?city=广州&limit=100&offset=0` | `Poi[]`，城市可省略，limit 1–200 |
| GET | `/api/catalog/pois?province=广东&keyword=丹霞&category=attraction` | 地区、名称关键词及类型组合过滤，可分页 |
| GET | `/api/catalog/pois/{poi_id}` | `Poi`，不存在404 |
| GET | `/api/catalog/routes?from_poi_id=...&to_poi_id=...&mode=walking` | `Route[]`，mode可省略；无记录返回空数组 |
| GET | `/api/catalog/resolve?city=北京&keyword=故宫博物院` | 本地PlaceResolution；歧义不选第一项，默认过滤景点/博物馆/公园，可指定category |
| GET | `/api/catalog/pois/{poi_id}/visit?date=2026-11-16` | OpeningAssessment；known/closed/unknown，非法日期422 |
| GET | `/api/catalog/coverage` | 实际数量、地区分布、城市/坐标完整度及地图配置状态，不含Key |

`sources` 包含来源URL、checked_on及字段核实说明。0表示有依据的该项零费用，不作为未知占位。地点门票 `ticket_cny`、路线 `duration_minutes/walking_minutes/cost_cny` 为 null 时表示未知；`quality=estimated` 表示估算，不能展示为已经实测。所有费用为CNY人均，所有耗时为分钟，路线区分方向。前端不得把未知转换成0；基础免费范围及estimated交通票价需结合来源、日期和quality显示。

全国官方名录的`city/address`也可能为null；`province/scenic_grade`提供地区及等级，`provider/provider_id`记录来源标识。地图可补`adcode/opening_hours_text`，营业原文不直接等于严格日期周历。路线的`observed_at`带时区，`service_date/departure_time`记录出发日期和指定时间，缓存须同时核对这些参数和交通方式。按交付流程初始化的库包含5347条官方记录及7条细化样本；初始化不会自动填充地图坐标，不能只读取第一页作为全部结果。

A另提供内部Python统一供数`PlanningDataService.prepare_for_run(trip_id,run_id,request)`，无需新增公共写接口。它可显式联网，返回候选、日期营业、交通方案/分段和逐项失败；模型在schemas/planning_data.py，`scripts/prepare_data.py schema`可生成当前JSON Schema。公共目录查询全部不联网，路线列表可能包含旧观察，使用前须判断时效。供数、状态、预算及事实适配限制见[A正式交付](A_DELIVERY.md)；费用、问题类型和blocking处理要求见[A_INTEGRATION第3节](A_INTEGRATION.md#3-b规划服务接入)。

> 更新：2026-11-13。C业务接口及A数据适配已实现；真实AI和前端联合验收待小组接入。详细示例见 [C 模块交接](C_BACKEND_HANDOFF.md)。

## 1. 基础约定

- 本地默认地址：`http://127.0.0.1:8000`
- Swagger UI：`GET /docs`
- JSON 字段：`snake_case`
- 日期：`YYYY-MM-DD`；时间：`HH:mm`（24 小时制）
- 日期时间响应：ISO 8601，SQLite 当前写入 UTC 偏移
- 通用错误：`{"detail":"错误原因"}`
- Pydantic 校验失败：HTTP 422，FastAPI 标准校验错误数组
- 除 `/health`、登录和静态头像外，业务接口都要求 Bearer Token。

```http
Authorization: Bearer <access_token>
```

缺少/格式错误的令牌、令牌不存在或已过期均返回 401。访问令牌有效期为 30 天；当前无刷新、登出或吊销接口。

## 2. 接口总览

| 方法 | 路径 | 认证 | 状态 | 用途 |
|---|---|---:|---|---|
| GET | `/health` | 否 | 已实现 | 健康检查 |
| POST | `/api/auth/wechat` | 否 | 已实现 | 微信/开发模式登录 |
| GET | `/api/users/me` | 是 | 已实现 | 当前用户资料 |
| PUT | `/api/users/me` | 是 | 已实现 | 更新昵称、性别 |
| POST | `/api/users/me/avatar` | 是 | 已实现 | 上传头像 |
| GET | `/static/avatars/{filename}` | 否 | 已实现 | 正式模式静态头像文件 |
| GET | `/api/trips` | 是 | 已实现 | 当前用户未归档旅行 |
| POST | `/api/trips` | 是 | 已实现 | 创建旅行 |
| GET | `/api/trips/recycle-bin` | 是 | 已实现 | 当前用户回收站 |
| POST | `/api/trips/{trip_id}/restore` | 是 | 已实现 | 恢复个人旅行记录 |
| POST | `/api/trips/{trip_id}/dissolve` | 是 | 已实现 | 发起人解散旅行 |
| GET | `/api/trips/{trip_id}` | 是 | 已实现 | 获取旅行房间 |
| DELETE | `/api/trips/{trip_id}/members/me` | 是 | 已实现 | 个人删除/归档旅行 |
| POST | `/api/trips/join` | 是 | 已实现 | 邀请码加入或申请重入 |
| DELETE | `/api/trips/{trip_id}/members/{member_id}` | 是 | 已实现 | 发起人踢出成员 |
| GET | `/api/trips/{trip_id}/join-requests` | 是 | 已实现 | 发起人查看待审批重入 |
| POST | `/api/trips/{trip_id}/join-requests/{member_id}` | 是 | 已实现 | 发起人审批重入 |
| GET | `/api/trips/{trip_id}/preferences/me` | 是 | 已实现 | 当前用户自己的需求 |
| PUT | `/api/trips/{trip_id}/preferences/me` | 是 | 已实现 | 保存/提交自己的需求 |
| POST | `/api/trips/{trip_id}/generate` | 是 | 兼容入口 | 同步生成 V1；建议迁移到 planning-runs |
| GET | `/api/trips/{trip_id}/plans` | 是 | 已实现 | 获取当前持久化计划；旧 demo-trip 仍用内存 |
| GET | `/api/trips/{trip_id}/decisions` | 是 | 已实现 | 发起人查看待决策事项 |
| POST | `/api/trips/{trip_id}/decisions/{decision_id}/confirm` | 是 | 已实现 | 发起人确认最新解读 |
| POST | `/api/trips/{trip_id}/feedback` | 是 | 已实现 | 提交当前版本的反馈 |

新增 planning-runs、revise、confirm、版本列表、手工编辑和反馈读取接口见第 8 节。

## 3. 系统与登录

### GET `/health`

响应 200：

```json
{"status":"ok","service":"travel-council-api"}
```

### POST `/api/auth/wechat`

请求：

```json
{"code":"wx-login-code","device_id":"device-stable-random-id"}
```

约束：`code` 至少 1 字符；`device_id` 8–80 字符。

- 配置 `WECHAT_APP_ID`、`WECHAT_APP_SECRET` 且 `AUTH_DEV_MODE != 1`：使用 `code` 请求微信 `jscode2session`。
- 其他情况：以 `device_id` 的 SHA-256 摘要生成稳定开发身份，`code` 不决定用户身份。

响应 200：

```json
{
  "access_token": "random-token",
  "token_type": "bearer",
  "user": {
    "id": "user-...",
    "nickname": "微信用户",
    "avatar_url": null,
    "gender": null,
    "created_at": "2026-11-11T00:00:00+00:00",
    "updated_at": "2026-11-11T00:00:00+00:00"
  }
}
```

微信网络/凭证失败返回 401。每次登录都会创建新会话，不复用旧 token。

真实微信配置下身份由 OpenID 决定；开发模式身份由本地 `device_id` 决定，所以换设备或清空前端本地存储会形成新开发用户。后端不强制资料完整，onboarding 必填是前端规则。

## 4. 用户资料

### GET `/api/users/me`

返回当前 `User`。服务端 OpenID 不在响应中。

### PUT `/api/users/me`

```json
{"nickname":"Lynn","gender":"female"}
```

- `nickname`：1–20 字符；服务去除首尾空白，结果为空返回 422。
- `gender`：可省略/为 `null`，或为 `female`、`male`。
- 省略或传 `null` 性别时，Repository 保留当前性别。

响应为更新后的 `User`。

### POST `/api/users/me/avatar`

```json
{"data_url":"data:image/png;base64,..."}
```

仅接受 PNG、JPEG/JPG、WebP Base64 Data URL，解码后不得超过 2 MiB。格式/内容无效为 422，超过大小为 413。

用户/成员头像转换代码把未设置的 `AUTH_DEV_MODE` 也按 `1` 处理。若头像保存在本机 `/static/avatars/`，`GET /api/users/me`、资料更新/头像上传响应及旅行成员响应会将其内联为 data URL；显式设置其他值时返回相对静态地址。登录接口本身没有调用这层头像转换。

## 5. 旅行

### GET `/api/trips`

返回当前用户 membership 未归档的 `Trip[]`，按旅行记录最近更新时间倒序。被踢出或已个人删除的旅行不在列表中。

### POST `/api/trips`

```json
{
  "title": "我们的广佛周末之旅",
  "start_date": "2026-11-20",
  "start_time": "13:30",
  "end_date": "2026-11-22",
  "end_time": "18:00",
  "cities": ["广州", "佛山", "广州"],
  "organizer_nickname": "Lynn"
}
```

规则：

- `title` 1–30；`organizer_nickname` 1–20。
- `cities` 输入 1–5 项；服务去空、按首次出现去重，结果仍须 1–5 个。
- 时间必须符合 `YYYY-MM-DD HH:mm`，结束严格晚于开始。
- 以涉及的日历日计算 `days`，最多 5 天。
- 创建后状态 `collecting`、版本 1；当前用户成为 `organizer`；生成 6 位大写十六进制邀请码。
- 城市只代表候选集合，`day_start/day_end` 初始为空。

成功返回 201 + `Trip`；业务校验失败返回 422。

### GET `/api/trips/{trip_id}`

真实旅行只允许有效成员读取。`demo-trip` 是演示例外：任意已登录用户可读取。成员数据会动态使用用户表中的最新昵称/头像，并根据需求表计算 `submitted`。

错误：旅行不存在 404；不是成员 403。

### POST `/api/trips/{trip_id}/dissolve`

仅发起人可用。未结束旅行状态改为 `dissolved`；已经解散时原样返回。按后端本机时间判断已经结束的旅行不能再解散，返回 409，应直接个人删除。

错误：不存在 404；非发起人 403；已结束 409。

### DELETE `/api/trips/{trip_id}/members/me`

把当前用户自己的 membership 标记为归档，不删除旅行和其他成员数据。只允许旅行已 `dissolved`，或结束日期时间不晚于后端当前时间。成功返回 204；不存在 404、非成员 403、条件不满足 409。

### GET `/api/trips/recycle-bin`

```json
[
  {
    "trip": {"id":"trip-...","title":"..."},
    "archived_at": "2026-11-11T00:00:00+00:00",
    "expires_at": "2026-11-25T00:00:00+00:00"
  }
]
```

实际 `trip` 为完整 `Trip`。接口读取时会删除该用户超过 14 天的 membership；旅行主体及其他成员不受影响。

### POST `/api/trips/{trip_id}/restore`

把 14 天内的个人 membership 恢复为未归档并返回 `Trip`。超过期限、从未归档或不存在均返回 404。

## 6. 加入、踢出与重入审批

### POST `/api/trips/join`

```json
{"invite_code":"A1B2C3","nickname":"小雨"}
```

邀请码恰好 6 字符，查找时去空白并转大写；昵称 1–20 字符并在加入时去首尾空白。

首次加入返回：

```json
{"status":"joined","trip":{"id":"trip-..."}}
```

曾有该旅行入队申请记录（包括被踢后）返回：

```json
{"status":"pending","trip":null}
```

已经是有效成员时直接返回 `joined`；旅行最多 6 人。邀请码不存在 404、满员 409、空昵称 422。

解散旅行禁止加入；开始规划后禁止新增成员或审批重入，返回 409。已存在的有效成员可在非解散旅行重复加入。

### DELETE `/api/trips/{trip_id}/members/{member_id}`

仅发起人可踢普通成员，且旅行必须为 `collecting` 或 `ready_to_plan`。成功会删除目标需求和 membership、从 `Trip.members` 移除、写入 `removed` 重入记录，并返回更新后的 `Trip`。

发起人不能踢自己。错误：不存在 404、非发起人 403、阶段/成员不合法 409。

### GET `/api/trips/{trip_id}/join-requests`

仅发起人读取当前 `pending` 申请：

```json
[{"user_id":"user-...","nickname":"小雨","requested_at":"2026-11-11T00:00:00+00:00"}]
```

非发起人返回 403；旅行不存在由全局异常处理返回 404。

### POST `/api/trips/{trip_id}/join-requests/{member_id}?approve=true|false`

仅发起人使用。批准时检查人数、从用户资料构造成员、恢复 membership 并标为 `approved`；拒绝标为 `rejected`。返回 `Trip`。

非发起人 403；申请不存在/已处理、满员、申请用户不存在为 409。旅行不存在返回 404；开始规划后不能审批成员变更。

## 7. 旅行需求

### GET `/api/trips/{trip_id}/preferences/me`

仅旅行成员读取自己的记录。尚未保存时响应 200 + `null`，否则返回 `PreferenceRecord`。发起人没有读取其他成员具体需求的接口。

### PUT `/api/trips/{trip_id}/preferences/me`

```json
{
  "budget": 1500,
  "pace": "balanced",
  "interests": ["历史文化", "美食"],
  "must_visit": ["陈家祠"],
  "avoid": ["高空项目"],
  "walking_limit_minutes": 60,
  "dietary_restrictions": ["不吃辣"],
  "dietary_note": "海鲜少一些",
  "note": "第二天下午想轻松一些",
  "submitted": true
}
```

- 草稿 `submitted=false` 时业务字段可为空。
- 正式提交时 `budget > 0` 且 `pace` 必须存在，否则 422。
- 已存在正式提交记录不能再次更新，返回 409。开始规划后也禁止补交或修改草稿。
- 旅行不存在 404、不是成员 403。

响应为完整 `PreferenceRecord`。字段见 [DATA_DICTIONARY.md](./DATA_DICTIONARY.md)。

## 8. C 业务闭环（已实现的后端接口）

查找这些接口具体写在哪个文件、哪个函数，以及请求/响应模型，见 [交接文档第 6 节“接口与代码位置对照”](C_BACKEND_HANDOFF.md)。前端现有调用与新接口的差异见同文第 7 节。

完整请求示例、权限、错误码及前端轮询方式见 [C 模块 HTTP 契约](C_BACKEND_HANDOFF.md#3-dhttp-接口约定)。以下路径统一以 `/api/trips/{trip_id}` 为前缀。

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/planning-runs` | 发起人生成/继续 V1，202 + RunView |
| POST | `/revise` | 发起人根据反馈生成 V2/V3，202 + RunView |
| POST | `/revision-discussion` | 发起人创建或读取当前反馈对应的下一版讨论，200 + DecisionRecord |
| GET | `/planning-runs/{run_id}` | 成员查询运行状态、校验问题与错误 |
| GET | `/plans` | 当前 PlanResponse，含 manual_revision |
| GET | `/plans/versions` | AI 版本、手工修订号、确认记录 |
| GET | `/plans/versions/{version}` | 已发布的指定版本 |
| POST | `/feedback` | 成员提交当前版本反馈 |
| GET | `/feedback/me` | 自己的反馈；可选 version 查询参数 |
| GET | `/feedback` | 发起人先提交自身反馈，再查看全员意见 |
| GET | `/decisions` | 发起人查询问题及解读 |
| POST | `/decisions/{id}/consensus` | 提交协商原文并创建解读任务，202 |
| POST | `/decisions/{id}/confirm` | 确认指定 revision 的解读 |
| GET | `/confirmation-preview` | 发起人读取当前计划提示、manual_revision 和 warnings_token，无写入 |
| POST | `/confirm` | 全员接受后确认，或二次确认后直接锁定；有提示时须明确接受提示 |
| PUT | `/plans/current` | 确认后保存完整手工修改；校验失败不保存 |

新业务错误为 `{"detail":{"code":"...","message":"..."}}`，422 校验错误可包含 issues。旧接口的字符串 detail 仍保留。真实旅行要求有效成员关系，权限不足 403，状态或过期版本 409。

2026-11-16：最终确认有提示时，ConfirmPlan 增加 `acknowledged_warnings=true` 和预览返回的 `warnings_token`；缺少确认或 token 过期返回 409 `warning_acknowledgement_required`，detail 包含最新预览。确认记录保留提示快照，计划原提示不清除。直接锁定的 `acknowledged` 与此字段独立；成员反馈接口不变。弹窗、请求/响应样例及 B/D 修改说明见 [C 交接文档第 8 节](C_BACKEND_HANDOFF.md#8-最终确认前的提示2026-11-16)。

### 费用状态

Plan 响应新增只读 `cost_status`（unverified / not_assessed）、`budget_status`（undetermined / not_assessed）、`cost_warnings`。它们根据当前方案的费用警告计算，确认预览也返回同名字段。`unverified` 表示费用不完整；没有匹配警告也只表示尚未评估，不表示全程预算通过。Validator 返回 `cost_unverified` warning，原超预算 error 保留。金额未重算，用户确认后状态不自动变为已核实。详见 [C 交接文档第 9 节](C_BACKEND_HANDOFF.md#9-费用未核实状态2026-11-16)。

### ABCD 联调补充 2026-11-17

`POST /revision-discussion` 使用 `RunRequest`：`request_id`、当前已发布的 `expected_version=1/2`、以及明确跳过尚未反馈成员时的 `force`。先提交发起人自己的反馈且至少有一条修改要求，才能创建讨论。同一请求幂等返回原讨论；同一反馈的不同请求也不会重复创建问题。旅行进入 `awaiting_decision`，仍保留已发布的当前计划。

V2/V3 必须先完成本轮讨论：提交共同结论 → 核对解读 → 确认最新 revision → 显式调用 `/revise`。直接 `/revise` 缺少讨论返回 409 `revision_consensus_required`；存在未确认事项返回 `decisions_pending`。`force=true` 只用于明确跳过缺席反馈，不跳过讨论。成员反馈更新使原结论失效，revision 增加并要求重新解读确认；解读任务执行期间暂拒反馈写入。确认已发布计划可以结束修订讨论，但仍须满足原有确认及提醒接受规则。

`DecisionRecord` 增加 `kind`（`general/place_selection/hard_conflict/revision`）、`target_version`、`option_effects`、`selected_option_index`。`GET /decisions` 仅返回下一目标版本的事项；历史记录继续持久化并进入任务快照。解读任务的 `target_version` 与对应事项一致，可以为 1、2 或 3。

地点消歧及必去／避开冲突的选项由可信后端生成，`option_effects` 与展示选项逐项对应。`POST /decisions/{id}/consensus` 在原字段外增加 `selected_option_index`；有结构化效果的事项必须明确选择，缺少或越界返回 422 `option_required`。客户端不能提交任意 `option_effects`。选项随结论 revision 一起保存，修改后必须重新查看解读并确认。

只有已确认的选项效果用于后续规划和严格校验：模糊必去映射到具体目录 ID；地点冲突仅放宽该选项明确列出的必去或避开要求。原始成员需求与任务快照中的原始需求不改，预算、时间、步行等其他约束仍需校验。已发布版本的人工编辑沿用当时适用的已确认取舍。旧的无结构化效果的自由文本记录仍可读取，但不会自动取得约束豁免。

D 最终确认会先读取当前提醒预览，展示完整提醒并要求明确接受。接受后再次核对版本、人工修订、全员意见及预览；内容变化要求重新查看，取消不发送确认 POST，过期 token 不自动重试。修复及复测记录见 [ABCD 联调日志](ABCD_INTEGRATION_LOG.md)。

### 兼容 `/generate`

真实旅行上此接口进入同一业务层，保留同步 PlanResponse 返回格式。长任务建议改用 planning-runs。默认未配置 B 的规划器时返回 503；显式 `PLANNING_PROVIDER=mock` 使用固定四天模板，仍须通过旅行和成员条件校验。

旧 demo-trip 是独立展示样例：登录后可调用同步 generate/get plans，仍使用固定模板和内存数据。它不具备真实 membership，不用于反馈、协商或手工编辑测试。

## 9. 仍待集成的能力

- B 的真实 LLM 生成、修复、协商问题识别及解读。
- A已提供数据/存储与事实适配；地图预测的业务校验政策、真实模型及正式部署仍需共同集成。
- D 的反馈、协商、轮询、版本及手工编辑页面。
- 预算／时间等更广泛的结构化约束协商、手工历史读取/回滚、服务端通知；本轮已支持明确的地点消歧与必去／避开取舍。
- 生产级持久任务队列和多实例支持。
