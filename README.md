# 智游plan（Travel Council）

面向 1–6 人、1–5 天、1–5 座城市短途旅行的微信小程序课程项目。

> 当前版本已经完成登录、个人资料、旅行创建/加入、成员管理、需求收集、旅行列表、待办、回收站和 Mock 行程展示。规划结果仍来自固定 JSON 模板，没有接入真实大模型、地图或 POI 服务；反馈、多轮修订、最终锁定和人工编辑仍是后续设计。

## 1. 当前实现状态

| 模块 | 状态 | 当前实现 |
|---|---|---|
| 微信登录 | 已实现 | 正式配置时使用 `jscode2session`；本地开发使用稳定 `device_id` |
| 个人资料 | 已实现 | 昵称、头像、性别；前端要求三项完整后进入业务页 |
| 旅行 | 已实现 | 创建、列表、详情、邀请码加入、微信分享入口 |
| 成员管理 | 已实现 | 发起人踢人、被踢成员申请重入、发起人审批 |
| 旅行需求 | 已实现 | 草稿、正式提交、提交后锁定、成员完成状态 |
| 需求模板 | 已实现（仅本机） | “我的”页面自然语言模板，关键词解析后导入表单 |
| 待办 | 已实现（前端派生） | 待处理、等待中、已完成；包括重入审批 |
| 删除/回收站 | 已实现 | 已结束或已解散旅行可个人归档，14 天内恢复 |
| 数据同步 | 已实现（轮询） | 全局 3 秒成员关系同步，部分页面 5 秒业务刷新 |
| 行程生成 | Mock | 固定模板 + 基础程序校验，不读取成员需求 |
| 行程展示 | 已实现（只读） | 评分、预算、节奏、Day 切换和时间轴 |
| AI 待决策、成员反馈 | 占位 | 路由存在但固定返回 501 |
| V2/V3、最终确认、人工编辑 | 未实现 | 只在 PRD 和全流程原型中设计 |

完整现状见 [技术架构](docs/ARCHITECTURE.md)、[API 文档](docs/API.md) 和 [数据字典](docs/DATA_DICTIONARY.md)。

## 2. 技术栈

- 前端：uni-app 3、Vue 3、TypeScript、Vite。
- 后端：FastAPI、Pydantic、Uvicorn。
- 数据：SQLite；头像保存在后端本机目录。
- 测试：pytest、FastAPI TestClient、`vue-tsc`、H5/微信小程序构建。

计划和 Agent 运行上下文目前只保存在后端进程内存，重启后会丢失。用户、会话、旅行、成员关系、需求和重入申请保存在 SQLite。

## 3. 项目目录

```text
travel-council/
├── backend/                 FastAPI 后端
│   ├── app/routers/         API 路由
│   ├── app/services/        登录、旅行和规划流程
│   ├── app/repositories/    SQLite 与内存计划存储
│   ├── app/schemas/         Pydantic 数据契约
│   ├── app/agents/          Mock Planning Agent、未接入的 Review Agent
│   ├── app/validators/      基础计划校验
│   └── tests/               后端测试
├── miniapp/                 uni-app 小程序/H5 前端
│   └── src/
│       ├── pages/           13 个实际页面
│       ├── services/        请求封装与业务 API 模块
│       ├── types/           TypeScript 契约
│       └── components/      公共组件
├── contracts/examples/      demo-trip 与固定计划模板
├── docs/                    PRD、架构、接口、数据字典和原型
├── scripts/                 安装、启动和检查脚本
└── README.md
```

当前全流程交接原型是 [docs/prototype-v2.html](docs/prototype-v2.html)。它同时展示已实现页面和后续设计，页面中的“未实现”标记必须保留理解；HTML 原型不是正式小程序源码。`prototype-v1.html` 与 `prototype-v1.5.html` 是历史版本。

## 4. 环境要求与安装

建议安装：

- Node.js 18 或以上版本。
- Python 3.9 或以上版本。
- 微信开发者工具。
- Git。

首次安装推荐直接使用项目脚本：

```bash
./scripts/setup.sh
```

脚本会执行：

1. 在 `miniapp/` 安装 npm 依赖。
2. 创建 `backend/.venv`。
3. 安装 `backend/requirements.txt`。

团队成员拉取代码后通常只需要运行上面这一条命令。仓库提交了 `miniapp/package-lock.json`，前端依赖版本由 lock 文件记录；Python 依赖由根目录 `requirements.txt` 转发到 `backend/requirements.txt`。

如果不使用安装脚本，也可以手动安装：

```bash
# 在项目根目录创建并启用 Python 虚拟环境
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 安装前端依赖
cd miniapp
npm ci
```

Windows PowerShell 启用虚拟环境时使用：

```powershell
backend\.venv\Scripts\Activate.ps1
```

不要把 `node_modules/`、`backend/.venv/` 或本机 `.env` 提交到 Git。

## 5. 本地启动

### 5.1 后端

```bash
./scripts/dev-backend.sh
```

后端监听所有网卡的 `8000` 端口：

- 健康检查：<http://127.0.0.1:8000/health>
- Swagger：<http://127.0.0.1:8000/docs>

脚本会在存在 `backend/.env` 时加载它。开发环境可以复制：

```bash
cp backend/.env.example backend/.env
```

默认开发配置：

```dotenv
AUTH_DEV_MODE=1
WECHAT_APP_ID=
WECHAT_APP_SECRET=
TRAVEL_COUNCIL_DB_PATH=
```

`AUTH_DEV_MODE=1` 不访问微信服务器，身份来自每台设备本地保存的 `device_id`。换设备或清除小程序存储会成为另一个开发用户。

正式微信登录需要将 `AUTH_DEV_MODE=0`，并在本机填写 AppID 与 AppSecret。真实 AppSecret 和 `.env` 不得提交到 Git。

### 5.2 H5

```bash
./scripts/dev-h5.sh
```

浏览器访问终端输出的地址。前端 API 根地址来自 `VITE_API_BASE_URL`，未设置时为 `http://127.0.0.1:8000`。

### 5.3 微信小程序

```bash
./scripts/dev-weixin.sh
```

然后在微信开发者工具中导入：

```text
miniapp/dist/dev/mp-weixin
```

`miniapp/src/manifest.json` 当前配置了项目使用的微信 AppID，`urlCheck` 为 `false`。切换到其他小程序主体前应先确认并修改 AppID。

## 6. 真机调试网络配置

真机上的 `127.0.0.1` 指手机本身，不能访问电脑后端。开发时需要：

1. 手机与电脑连接同一局域网。
2. 查询电脑局域网 IP，例如 `192.168.x.x`。
3. 设置 `miniapp/.env.development`：

```dotenv
VITE_API_BASE_URL=http://电脑局域网IP:8000
```

4. 保持后端运行；`dev-backend.sh` 已使用 `--host 0.0.0.0`。
5. 重新编译小程序。

仓库当前 `.env.development` 含开发者机器的具体局域网地址，换网络后必须更新。正式发布需要 HTTPS 业务域名和微信合法域名配置，不能依赖关闭域名校验。

## 7. 自动检查

```bash
./scripts/check.sh
```

脚本依次执行：

1. 后端 pytest。
2. 前端 TypeScript 类型检查。
3. H5 生产构建。
4. 微信小程序生产构建。

本次文档核对时，7 个后端测试、前端类型检查、H5 构建和微信小程序构建均通过。

## 8. 主要运行流程

```text
静默登录
→ 前端检查昵称、头像、性别
→ 资料不完整时进入 onboarding
→ 创建旅行或通过邀请码加入
→ 各成员保存并正式提交自己的需求
→ 发起人启动生成（可确认忽略未提交成员）
→ 后端返回固定 Mock 计划并标记 reviewing
→ 只读时间轴展示
```

真实 AI 反馈闭环尚未接通。`about` 页面和交接原型中描述的 V2/V3、全员反馈和人工编辑属于产品目标，不是当前可操作功能。

## 9. 关键业务规则

- 旅行支持 1–5 个日历日、1–5 个城市、最多 6 名成员。
- 所有成员都能查看/复制邀请码和分享邀请。
- 发起人只能在 `collecting` 或 `ready_to_plan` 阶段踢普通成员。
- 被踢成员的需求和 membership 被删除；再次加入必须由发起人审批。
- 正式提交需求至少需要预算大于 0、已选旅行节奏；提交后不能修改。
- 当前 Mock 生成不使用已提交需求。
- 已结束或已解散旅行才能个人删除；删除只影响当前用户。
- 回收站保存 14 天，清理发生在读取回收站时。
- 发起人可以解散未结束旅行。

当前后端尚未在“加入”和“生成”入口阻止 `dissolved` 旅行，这是实现缺口，不应当作产品规则。

## 10. 当前主要限制

- 没有真实 LLM、POI、地图、天气、交通、开放时间和外部内容服务。
- 计划是固定模板，不读取成员需求；重启后计划丢失。
- Validator 只检查节点 ID、时间范围、相邻重叠和负费用。
- 决策与反馈接口固定返回 501。
- 没有多版本计划、最终锁定、节点详情弹层或发起人人工编辑。
- 待办由前端派生，没有服务端待办或通知。
- 同步采用 3/5 秒轮询，没有 WebSocket。
- 需求模板只存当前设备，换设备不会同步。
- SQLite 和头像是单机存储，不适合多实例生产部署。

## 11. 文档索引

- [产品需求与实现状态](docs/PRD.md)
- [技术架构](docs/ARCHITECTURE.md)
- [API 文档](docs/API.md)
- [数据字典](docs/DATA_DICTIONARY.md)
- [技术决策](docs/DECISIONS.md)
- [Git 协作流程](docs/GIT_WORKFLOW.md)
- [当前全流程原型](docs/prototype-v2.html)

## 12. 代码修改入口

- 页面：`miniapp/src/pages/`
- 前端业务接口：`miniapp/src/services/modules/`
- 通用请求：`miniapp/src/services/request.ts`
- 前端类型：`miniapp/src/types/`
- 后端路由：`backend/app/routers/`
- 后端业务规则：`backend/app/services/`
- 数据存取：`backend/app/repositories/sqlite_repository.py`
- API 模型：`backend/app/schemas/`
- Mock 模板：`contracts/examples/`

`backend/app/store.py`、`backend/app/repositories/mock_repository.py` 是旧分支残留，不属于当前 Router/Service 运行链路；不要在其中实现新功能。`miniapp/src/services/api.ts` 和 `backend/app/models.py` 只是兼容入口。

## 13. 协作约束

1. 不把 PRD/原型中的目标功能描述成已完成。
2. API 字段变化先同步 `docs/API.md` 与 `docs/DATA_DICTIONARY.md`。
3. 数据库或持久化边界变化同步 `docs/ARCHITECTURE.md`。
4. 不提交密钥、真实 AppSecret、个人 token 或 `.env`。
5. 合并前运行 `./scripts/check.sh`。
6. 详细分支与提交规则见 [docs/GIT_WORKFLOW.md](docs/GIT_WORKFLOW.md)。
