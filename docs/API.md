# 智游plan API 文档（按当前代码核对）

> 核对基线：2026-11-11 当前工作区。接口以 `backend/app/routers/`、`services/` 和 `schemas/` 为准。本文同时标明已实现、固定 501 占位以及尚不存在的接口。

## 1. 基础约定

- 本地默认地址：`http://127.0.0.1:8000`
- Swagger UI：`GET /docs`
- JSON 字段：`snake_case`
- 日期：`YYYY-MM-DD`；时间：`HH:mm`（24 小时制）
- 日期时间响应：ISO 8601，SQLite 当前写入 UTC 偏移
- 通用错误：`{"detail":"错误原因"}`
- Pydantic 校验失败：HTTP 422，FastAPI 标准校验错误数组
- 除 `/health`、登录、静态头像以及两个 501 占位模块外，当前业务接口都要求 Bearer Token。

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
| POST | `/api/trips/{trip_id}/generate` | 是 | 已实现（Mock） | 生成固定模板计划 |
| GET | `/api/trips/{trip_id}/plans` | 是 | 已实现（内存） | 获取当前内存计划 |
| GET | `/api/trips/{trip_id}/decisions` | 否* | 固定 501 | 占位：待决策事项 |
| POST | `/api/trips/{trip_id}/decisions/{decision_id}/confirm` | 否* | 固定 501 | 占位：确认协商结论 |
| POST | `/api/trips/{trip_id}/feedback` | 否* | 固定 501 | 占位：成员反馈 |

\* 三个占位路由目前没有挂认证依赖，但总会返回 501，不代表允许匿名使用；实现时应补成员身份和权限校验。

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

当前接口没有校验旅行状态，因此 `dissolved` 旅行在仅调用 API 的情况下仍可能加入；个人归档但仍留在 `Trip.members` 的用户再次输入邀请码时，也可能被直接恢复 membership。这些是现有实现边界，不应当当作产品规则。

### DELETE `/api/trips/{trip_id}/members/{member_id}`

仅发起人可踢普通成员，且旅行必须为 `collecting` 或 `ready_to_plan`。成功会删除目标需求和 membership、从 `Trip.members` 移除、写入 `removed` 重入记录，并返回更新后的 `Trip`。

发起人不能踢自己。错误：不存在 404、非发起人 403、阶段/成员不合法 409。

### GET `/api/trips/{trip_id}/join-requests`

仅发起人读取当前 `pending` 申请：

```json
[{"user_id":"user-...","nickname":"小雨","requested_at":"2026-11-11T00:00:00+00:00"}]
```

非发起人返回 403。当前 Router 未显式转换该路径上的旅行不存在异常，应视为实现缺口，不要依赖稳定错误码。

### POST `/api/trips/{trip_id}/join-requests/{member_id}?approve=true|false`

仅发起人使用。批准时检查人数、从用户资料构造成员、恢复 membership 并标为 `approved`；拒绝标为 `rejected`。返回 `Trip`。

非发起人 403；申请不存在/已处理、满员、申请用户不存在为 409。旅行不存在异常同样尚未在该 Router 显式转换。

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
- 已存在正式提交记录不能再次更新，返回 409。
- 旅行不存在 404、不是成员 403。

响应为完整 `PreferenceRecord`。字段见 [DATA_DICTIONARY.md](./DATA_DICTIONARY.md)。

## 8. 计划（当前为 Mock）

### POST `/api/trips/{trip_id}/generate?force=false`

真实旅行仅发起人可调用；`demo-trip` 绕过发起人和未提交成员限制。有未提交成员且 `force=false` 时返回 409；`force=true` 可继续。

当前实现不读取成员需求，而从 `contracts/examples/plans.json` 取第一份有 days 的固定计划，由 Mock Agent 只替换 `trip_id`、`version` 和名称。基础校验通过后将计划存入进程内存，并把旅行状态设为 `reviewing`。

接口没有检查旅行当前状态，因此后端层面没有阻止对 `dissolved` 或其他非预期状态重复生成；每次生成会覆盖同一进程内的当前计划。

```json
{
  "trip_id": "trip-...",
  "version": 1,
  "plan": {
    "id": "plan-v1",
    "trip_id": "trip-...",
    "version": 1,
    "name": "AI 协调行程",
    "score": 92,
    "estimated_cost_per_member": 1280,
    "pace": "balanced",
    "summary": "...",
    "warnings": [],
    "days": []
  }
}
```

错误：旅行不存在 404；非成员或真实旅行非发起人由当前代码返回 403（文案统一为“你还没有加入这场旅行”）；未提交成员 409；模板/校验失败 422。

### GET `/api/trips/{trip_id}/plans`

成员获取当前进程内计划，响应同上。没有生成或后端重启后返回 404。真实旅行非成员返回 403；`demo-trip` 为登录用户演示例外。

## 9. 固定 501 占位接口

### GET `/api/trips/{trip_id}/decisions`

始终返回 501：`待决策事项接口等待 AI 与后端成员实现`。

### POST `/api/trips/{trip_id}/decisions/{decision_id}/confirm`

请求模型 `{"content":"..."}`，始终返回 501：`协商结论确认接口等待 AI 与后端成员实现`。

### POST `/api/trips/{trip_id}/feedback`

```json
{
  "plan_id": "plan-v1",
  "decision": "needs_changes",
  "content": "第二天下午希望更轻松",
  "node_id": "optional-node-id"
}
```

`decision` 仅允许 `accept` 或 `needs_changes`，但路径始终返回 501：`成员反馈接口等待后端负责人实现`。

## 10. 原型有设计、代码中尚不存在的接口

- 生成 V2/V3 的 `revise`。
- 最终确认/直接锁定的 `confirm`。
- 发起人查看全员反馈。
- 发起人手工新增、修改、删除或排序行程节点。
- 节点详情、备选方案或灵感内容的独立资源接口。
- 计划版本列表、历史版本、回滚。
- 服务端待办、通知和消息推送。
- 服务端旅行需求模板。

新增这些能力前，应先同步更新本文件和 [DATA_DICTIONARY.md](./DATA_DICTIONARY.md)，再实现后端与前端。
