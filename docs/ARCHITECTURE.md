# 智游plan 技术架构（2026-11-11 基线快照）

> 本文保留 2026-11-11 的架构快照，以下“当前”均指该日期。2026-11-12 新增的 C 业务层、持久化、版本与反馈流程以 [C 模块交接](C_BACKEND_HANDOFF.md)、[API](API.md) 和代码为准；本文中的内存计划/501/未实现描述已不适用于真实旅行的新业务接口。

## 1. 当前系统边界

```text
微信小程序 / H5（uni-app + Vue 3 + TypeScript）
  ├─ 页面与交互状态
  ├─ 本地登录令牌、用户缓存、需求模板
  └─ 定时拉取旅行、成员和待办状态
                │ HTTP + JSON / Bearer Token
                ▼
FastAPI 单体后端
  ├─ routers       参数、认证依赖、HTTP 状态码
  ├─ services      旅行、成员、登录和规划流程
  ├─ repositories  SQLite 与内存计划存储
  ├─ agents        当前为固定数据 Mock Agent
  ├─ validators    基础确定性计划校验
  └─ schemas       Pydantic 请求/响应模型
                │
                ├─ SQLite：用户、会话、旅行、成员、需求、入队申请
                ├─ 本机文件：上传头像
                ├─ 进程内存：当前计划、Agent 运行上下文
                └─ contracts/examples：演示旅行和固定计划模板
```

当前没有独立 AI 服务、消息推送服务、对象存储、Redis、任务队列或线上数据库。前后端通过轮询获得近实时效果，不是 WebSocket 或服务端推送。

## 2. 技术栈与入口

| 层 | 当前技术 | 关键入口 |
|---|---|---|
| 小程序/H5 | uni-app 3、Vue 3、TypeScript、Vite | `miniapp/src/main.ts`、`miniapp/src/App.vue` |
| 页面注册 | uni-app pages 与原生 tabBar | `miniapp/src/pages.json` |
| 前端请求 | `uni.request`，15 秒超时 | `miniapp/src/services/request.ts` |
| 后端 | FastAPI、Pydantic、Uvicorn | `backend/app/main.py` |
| 数据库 | Python `sqlite3` | `backend/app/repositories/sqlite_repository.py` |
| 外部登录 | 微信 `jscode2session`（仅正式配置时） | `backend/app/services/auth_service.py` |
| 自动测试 | pytest + FastAPI TestClient | `backend/tests/` |

后端 OpenAPI 文档由 FastAPI 自动提供：启动后访问 `/docs`。应用显示名已改为“智游plan”，但 FastAPI 元数据中的标题仍为“一路合拍 API”；这是当前代码事实，不影响接口路径。

## 3. 仓库模块划分

```text
backend/
  app/
    main.py                 FastAPI、CORS、静态头像目录、Router 挂载
    dependencies.py         Bearer Token 解析与当前用户依赖
    routers/                auth/users/trips/members/preferences/plans/...
    services/               AuthService、TripService、WorkflowService
    repositories/           SQLiteRepository；兼容名 mock_repository 指向同一实例
    agents/                 MockPlanningAgent、尚未接入的 ReviewAgent
    validators/             当前只有 plan_validator.py
    schemas/                API 数据契约
  data/
    travel_council.db       默认 SQLite 文件
    avatars/                本机上传头像

miniapp/src/
  App.vue                   启动登录、资料完整性跳转、全局成员关系同步
  pages/                    13 个页面
  services/request.ts       API 根地址、令牌、通用错误处理
  services/modules/         按 auth/user/trip/member/preference/plan 拆分
  types/                    与后端对应的 TypeScript 类型
  static/                   tabBar 等静态资源

contracts/examples/
  trip.json                 demo-trip 种子
  plans.json                Mock 计划模板

docs/
  prototype.html            产品/交互原型，不是生产前端源码
```

`backend/app/repositories/__init__.py` 将 `mock_repository` 别名绑定到 `sqlite_repository`。因此服务代码虽然仍导入旧名字，用户、旅行等数据实际写入 SQLite；只有计划仍保存在内存。

仓库还保留了兼容/旧分支文件：`backend/app/repositories/mock_repository.py`、`backend/app/store.py`、`backend/app/models.py` 和 `miniapp/src/services/api.ts`。当前 Router/Service 运行链路没有使用前两个旧数据仓库；`models.py` 只转出 schemas，`api.ts` 只转发到模块化 service。维护时应先沿 `main.py → routers → services → repositories/__init__.py` 判断真实运行路径，不能根据旧文件内容推断现状。

## 4. 请求、认证与用户资料流程

1. 小程序调用 `uni.login`；H5 开发模式使用固定占位 code。
2. 前端同时发送本地持久化的 `device_id` 到 `POST /api/auth/wechat`。
3. 后端选择身份来源：
   - 配置了 `WECHAT_APP_ID`、`WECHAT_APP_SECRET` 且 `AUTH_DEV_MODE != 1`：向微信换取 OpenID。
   - 否则：对 `device_id` 做 SHA-256，生成稳定的开发 OpenID；此时 `code` 不参与身份计算。
4. 后端创建 30 天随机访问令牌；SQLite 只保存令牌 SHA-256 摘要。
5. 前端把原始令牌保存为 `authToken`，以后通过 `Authorization: Bearer ...` 发送。
6. 首次用户默认昵称为“微信用户”，头像和性别为空。前端只有在昵称已修改、头像存在、性别为男女之一时才认为资料完整，并引导进入 onboarding。

OpenID 不会返回客户端。当前没有刷新令牌、主动登出、吊销全部会话或权限角色表。

真实微信模式下，同一微信用户在同一小程序的 OpenID 可用于跨设备找回后端记录；开发模式身份来自各设备本地保存的 `device_id`，换设备或清空本地存储会被视为新用户。资料完整性只由前端守卫检查，后端目前不会阻止资料未完成的用户创建或加入旅行。

## 5. 数据持久化边界

| 数据 | 当前存储 | 重启后是否保留 | 说明 |
|---|---|---:|---|
| 用户、OpenID、资料 | SQLite `users` | 是 | OpenID 仅服务端保存 |
| 登录会话 | SQLite `sessions` | 是 | 保存 token 摘要和过期时间 |
| 旅行主体 | SQLite `trips.payload` JSON | 是 | 成员列表也嵌在 JSON 中 |
| 用户与旅行关系 | SQLite `trip_memberships` | 是 | 含角色和个人归档时间 |
| 旅行需求 | SQLite `trip_preferences` | 是 | payload JSON + submitted 列 |
| 被踢后重新加入申请 | SQLite `trip_join_requests` | 是 | 状态由业务写入 |
| 上传头像 | `backend/data/avatars/` | 是（同一磁盘） | 没有对象存储与清理任务 |
| 当前计划 | Python 字典 `SQLiteRepository.plans` | 否 | 后端进程重启即丢失 |
| Agent 运行记录 | Python 字典 `WorkflowService.runs` | 否 | 没有查询接口 |
| 需求模板 | 前端本地存储 | 仅当前设备 | 未上传后端，换设备不会同步 |

数据库路径默认为 `backend/data/travel_council.db`，可用 `TRAVEL_COUNCIL_DB_PATH` 覆盖；测试使用 `:memory:`。Repository 在模块导入时创建单例连接，并通过 `RLock` 保护写操作。

旅行数据存在两份相关表示：`trips.payload` 中的 `members`，以及 `trip_memberships` 关系表。服务层负责同步二者；以后修改成员逻辑时必须同时检查这两个位置。

## 6. 已实现的核心业务流

### 6.1 创建、邀请与加入

- 登录用户创建旅行后自动成为发起人。
- 旅行 ID 为随机 `trip-xxxxxxxx`，邀请码为 6 位大写十六进制字符。
- 标题 1–30 字符，1–5 个城市；服务会去空、去重。
- 开始与结束时间必须符合 `YYYY-MM-DD HH:mm`，结束晚于开始，跨越日历天数最多 5 天。
- 首次使用邀请码直接加入；最多 6 人。
- 曾被踢出的用户再次输入邀请码时只生成 `pending` 申请，发起人审批后才能恢复成员关系。
- 邀请码和分享入口由前端对所有当前成员展示，不只限发起人。

### 6.2 成员与需求

- 发起人只能在 `collecting` 或 `ready_to_plan` 阶段踢普通成员，不能踢自己。
- 踢出会删除该用户的需求与成员关系，并从旅行 JSON 的成员列表移除。
- 需求可保存草稿；正式提交至少要求预算大于 0、已选择旅行节奏。
- 一旦 `submitted=true`，后端拒绝后续修改（409）。
- 房间中的 `member.submitted` 每次读取时根据需求表动态补全。
- 发起人只能看到成员是否提交；当前没有读取其他成员需求详情的 API。

### 6.3 删除、解散与回收站

- “删除旅行”实际是把当前用户自己的 membership 设置 `archived_at`，不删除旅行本体，也不影响其他成员。
- 只有已经结束或 `dissolved` 的旅行允许个人删除。
- 回收站保留 14 天；列出回收站时会物理删除超过期限的个人 membership。
- 14 天内可恢复个人 membership。
- 解散仅发起人可执行；未结束旅行可解散，状态改为 `dissolved`。已经解散时重复调用是幂等的。

当前服务没有在“加入旅行”和“生成计划”入口检查 `dissolved` 等状态，因此仅靠后端 API 仍可能对已解散旅行执行这些动作；这是现有实现缺口，不是产品规则。

### 6.4 计划生成

当前流程为：

```text
发起人调用 generate
  → 检查成员身份与未提交人数
  → 从 contracts/examples/plans.json 取第一份固定模板
  → MockPlanningAgent 替换 trip_id/version/name
  → 基础 Validator 校验
  → 计划写入进程内存
  → 旅行状态写为 reviewing
```

- 非发起人不能为真实旅行生成计划；`demo-trip` 是演示例外。
- 有未提交成员时返回 409；`force=true` 可强制继续。
- 当前生成器不读取 `trip_preferences`，也不调用大模型、地图、POI、开放时间或内容平台。
- 当前 Validator 只检查：节点 ID 重复、结束不晚于开始、同日相邻节点时间重叠、负费用。
- `PlanningAgent.repair()` 与 `ReviewAgent` 虽有类定义，但没有接入运行流程。
- 计划没有写入 SQLite，重启后 `/plans` 会返回未找到。

## 7. 状态模型的实际使用

`TripStatus` 契约保留：`collecting`、`ready_to_plan`、`planning`、`awaiting_decision`、`reviewing`、`revising`、`manual_resolution`、`confirmed`、`dissolved`。

当前服务主动写入的只有：

| 状态 | 何时写入 |
|---|---|
| `collecting` | 创建旅行 |
| `reviewing` | Mock 计划生成并通过基础校验 |
| `dissolved` | 发起人解散旅行 |

其余状态是为后续流程预留的契约值，当前没有完整状态迁移实现。不要仅凭枚举存在就认为相应功能已经可用。

## 8. 前端运行与同步机制

- 生产页面共 13 个：首页、创建、加入、资料完善、需求、旅行、待办、我的、房间、计划、回收站、常见问题、关于。
- 首页、旅行、待办、房间页面在可见时每 5 秒拉取数据。
- `App.vue` 在应用可见时每 3 秒刷新当前用户的旅行列表，并发送 `membership-trips-updated` 事件。
- 如果用户停留在房间/需求/计划页时被踢出，全局同步发现旅行消失后会提示并切回旅行页。
- 待办列表由前端根据旅行、成员提交状态和入队申请组合计算，不是后端独立的待办资源。
- 需求模板由前端本地文本和关键词解析生成，不是 AI，也没有服务端模板接口。
- 头像展示通过 `resolveAssetUrl` 处理绝对 URL、data URL、`wxfile:` 和后端相对路径。

这套同步是轮询，最坏延迟由 3/5 秒周期和网络请求决定。应用在后台时轮询停止。

## 9. 头像处理

- 上传接口接收 PNG/JPEG/WebP 的 Base64 Data URL，解码后写入本机文件，限制 2 MB。
- SQLite 保存 `/static/avatars/<filename>` 相对路径。
- 正式模式由 FastAPI `/static/avatars` 提供静态文件。
- 用户和成员资料的头像转换代码把 `AUTH_DEV_MODE` 的缺省值视为 `1`；因此该变量未设置或显式为 `1` 时，会把本机头像重新编码成 data URL，目的是让真机能显示开发电脑上的图片。

当前没有文件内容签名校验、旧头像清理、CDN、对象存储或图片压缩。正式部署必须确保后端静态域名能被微信访问并加入合法域名，或改用对象存储。

## 10. 配置与安全现状

| 环境变量 | 用途 | 当前默认行为 |
|---|---|---|
| `TRAVEL_COUNCIL_DB_PATH` | SQLite 路径 | `backend/data/travel_council.db` |
| `AUTH_DEV_MODE` | 登录逻辑中，`1` 强制开发身份；头像逻辑中，未设置也按 `1` 处理并内联头像 | 登录逻辑未配置 AppID/Secret 时会走开发身份 |
| `WECHAT_APP_ID` | 微信小程序 AppID | 空 |
| `WECHAT_APP_SECRET` | 微信小程序 AppSecret | 空 |
| `VITE_API_BASE_URL` | 前端后端根地址 | `http://127.0.0.1:8000` |

当前 CORS 允许任意来源、任意方法和请求头，且不带凭证 Cookie；适合课程开发，不是生产安全配置。访问令牌有效期 30 天，当前没有撤销/刷新接口。头像和 SQLite 都位于单机文件系统，不具备多实例一致性。

## 11. 测试与构建现状

`scripts/check.sh` 执行后端 pytest 与前端类型检查。当前测试覆盖：健康检查、开发登录、资料更新、创建/加入、踢出与审批重入、个人归档与恢复、需求提交、demo 计划生成、基础计划校验。

本次文档核对时：后端 7 个测试通过，前端 TypeScript 类型检查通过，H5 与微信小程序构建通过。

未覆盖的风险包括真实微信 `jscode2session`、真机网络域名、头像静态服务、并发写入、14 天定时清理、多实例部署和未实现的反馈流程。

## 12. 明确未实现的能力

以下内容可能已经出现在 PRD 或 `prototype.html`，但当前生产代码没有完成：

- 真正读取成员需求并生成个性化计划的 AI/LLM。
- POI、地图、交通、开放时间、天气或小红书等外部数据接入。
- AI 遇到冲突时的发起人问询与待决策事项。
- 成员接受/要求修改的反馈持久化与全员反馈汇总。
- V2/V3 多版本修订、三版后人工处理。
- 最终锁定/确认、发起人手工编辑、节点详情编辑。
- 计划与版本的数据库持久化。
- 服务端待办、通知或消息推送。

另外，邀请码没有数据库唯一约束，创建时也没有碰撞重试；发生概率低，但当前实现不能保证绝对唯一。

`decisions` 与 `feedback` 路由目前固定返回 501；`revise`、`confirm`、手工编辑等接口尚不存在。完整接口事实见 [API.md](./API.md)，模型与表结构见 [DATA_DICTIONARY.md](./DATA_DICTIONARY.md)。
