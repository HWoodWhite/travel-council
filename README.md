# 智游plan（Travel Council）

> **`integration/abcd` 当前联调版本（2026-11-17）**：上次推送后新增V1前需求修改、退出登录及本地测试账号切换、缺失必去地点的待核实草稿、费用状态显示及启动更新识别。新增功能、检查结果和尚未完成的AI／地点处理问题见 **[本次增量说明](docs/ABCD_UPDATE_2026-11-17.md)**。默认入口仍是离线流程测试，不能视为完整AI产品验收。以下ABC和模块状态表属于早期交接记录，当前ABCD状态以增量说明和[联调日志](docs/ABCD_INTEGRATION_LOG.md)为准。

> **A+B+C 联调分支 `integration/abc`**：已整合 A `309a376`、C `26bb10b`、B `215f85b`；合并后 169 项后端测试、59 个三人流程检查点通过。D 尚未合入，已知功能缺口仍需处理。启动方式、D 合并步骤和完整限制见 [ABC 整合交接](docs/ABC_INTEGRATION.md)。下面模块阶段性记录请结合该交接说明阅读。

A模块文档：[交付范围与技术契约](docs/A_DELIVERY.md)、[B/D接入说明](docs/A_INTEGRATION.md)、[地图服务配置](docs/A_MAP_SETUP.md)、[验证报告](docs/A_TEST_REPORT.md)。交付分支feat/a-data-storage包含业务后端基线8f1e804，变更入口为[PR #2](https://github.com/ljllynn126/travel-council/pull/2)。后端最近124项回归通过；真实模型、前端/真机及多人流程需联合验收。

面向 1–6 人、1–5 天、1–5 座城市短途旅行的微信小程序课程项目。

> 已有登录、旅行和需求收集页面。业务后端提供反馈、版本、协商、确认、编辑及持久化；A模块提供官方景区目录、地图适配和供数服务，已完成受控真实查询验证。真实规划器及正式页面仍需集成。业务接口见 [C模块交接](docs/C_BACKEND_HANDOFF.md)。

## 界面预览

<table>
  <tr>
    <td align="center">
      <img src="docs/test-evidence/wechat-two-fixes-20261117/04-about-fixed.png" width="240" alt="关于智游plan" /><br />
      <sub><b>产品概览</b></sub>
    </td>
    <td align="center">
      <img src="docs/test-evidence/wechat-two-fixes-20261117/03-final-create-form.png" width="240" alt="创建旅行" /><br />
      <sub><b>创建旅行（多城市与时间）</b></sub>
    </td>
    <td align="center">
      <img src="docs/test-evidence/usage-fixes-20261117/preferences-edit.png" width="240" alt="我的旅行需求" /><br />
      <sub><b>个人预算与偏好填报</b></sub>
    </td>
  </tr>
  <tr>
    <td align="center">
      <img src="docs/test-evidence/wechat-full-20261117/28-v1-ready.png" width="240" alt="旅行小队" /><br />
      <sub><b>多人小队房间与状态同步</b></sub>
    </td>
    <td align="center">
      <img src="docs/test-evidence/wechat-full-20261117/33-v3-unanimous-confirmed.png" width="240" alt="完整行程展示" /><br />
      <sub><b>多版本完整行程与时间轴</b></sub>
    </td>
    <td align="center">
      <img src="docs/test-evidence/wechat-full-20261117/35-manual-saved.png" width="240" alt="编辑行程" /><br />
      <sub><b>行程人工编辑</b></sub>
    </td>
  </tr>
</table>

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
| 行程生成 | 后端接口就绪 | 异步任务与校验已实现；真实 AI 待 B 接入，可显式启用固定模板 Mock |
| 行程展示 | 已实现（只读） | 评分、预算、节奏、Day 切换和时间轴 |
| AI 待决策、成员反馈 | 后端已实现 | 协商记录和反馈 API；问题生成/解读待 B，页面待 D |
| V2/V3、最终确认、人工编辑 | 后端已实现 | 状态、版本、权限和 Validator；真实 AI 修订及前端仍待接入 |

当前契约见 [API 文档](docs/API.md)、[数据字典扩展](docs/DATA_DICTIONARY.md) 和 [C 模块交接](docs/C_BACKEND_HANDOFF.md)；[技术架构](docs/ARCHITECTURE.md) 保留旧基线供参考。

## 2. 技术栈

- 前端：uni-app 3、Vue 3、TypeScript、Vite。
- 后端：FastAPI、Pydantic、Uvicorn。
- 数据：SQLite；头像保存在后端本机目录。
- 测试：pytest、FastAPI TestClient、`vue-tsc`、H5/微信小程序构建。

真实旅行的计划、反馈、版本、协商和运行记录存入 SQLite 的 trip_business_state 表；旧 demo-trip 的演示计划仍在内存。用户、会话、旅行、成员关系、需求和重入申请继续使用原有 SQLite 表。

## 3. 项目目录

```text
travel-council/
├── backend/                 FastAPI 后端
│   ├── app/routers/         API 路由
│   ├── app/services/        登录、旅行和规划流程
│   ├── app/repositories/    SQLite 身份/旅行存储、业务事务适配器
│   ├── app/schemas/         Pydantic 数据契约
│   ├── app/agents/          Mock Planning Agent、未接入的 Review Agent
│   ├── app/validators/      时间、费用、偏好及事实数据校验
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
- Python 3.10 或以上版本（本地测试使用 3.12）。
- 微信开发者工具。
- Git。

macOS/Linux首次安装可使用项目脚本：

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

Windows PowerShell从仓库根目录安装或更新后端环境：

```powershell
# 首次创建；已有backend/.venv时跳过。
py -3 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
backend/.venv/Scripts/python.exe -c "from zoneinfo import ZoneInfo; print(ZoneInfo('Asia/Shanghai'))"
```

预期输出Asia/Shanghai。requirements显式包含tzdata，用于Windows及缺少系统IANA数据库的环境；已有环境也需更新依赖并重启后端/校验进程。使用同一虚拟环境Python安装与启动，无需激活脚本。平台依据见[Python zoneinfo文档](https://docs.python.org/3/library/zoneinfo.html#data-sources)。

不要把 `node_modules/`、`backend/.venv/` 或本机 `.env` 提交到 Git。

## 5. 本地启动

Windows 本地测试可双击根目录的 **[启动测试环境.cmd](启动测试环境.cmd)**，按提示隐藏输入本次测试使用的 DeepSeek 和高德 Web 服务 Key，或按回车跳过。已输入的 Key 通过校验后，脚本会构建并打开微信小程序。结束 CMD 会话时会停止测试后端。首次依赖、工具设置和错误排查见 [Windows 一键启动说明](docs/WINDOWS_TEST_START.md)。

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

后端测试包含原有登录/旅行测试和新增的业务闭环、权限、持久化、并发及 Validator 测试。前端本次没有修改；之前的类型检查和构建结果不代替 D 对新接口的联调。

## 8. 主要运行流程

```text
静默登录
→ 前端检查昵称、头像、性别
→ 资料不完整时进入 onboarding
→ 创建旅行或通过邀请码加入
→ 各成员保存并正式提交自己的需求
→ 发起人启动生成（可确认忽略未提交成员）
→ 后端调用已配置的规划器并校验，成功后标记 reviewing
→ 成员查阅行程并反馈，发起人确认讨论结论后发起修订
→ 最终确认后保留只读反馈，发起人可手工修订
```

`PLANNING_PROVIDER=mock` 使用固定模板。`PLANNING_PROVIDER=b` 使用 B 规划器，由 `B_PLANNER_BACKEND` 选择 `deterministic` 或 `deepseek`。DeepSeek 和高德在线查询分别使用本机配置。不配置规划器时返回 503。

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

真实旅行在规划开始后冻结成员和原始需求；解散后拒绝新的生成，晚到的异步结果不会重新激活旅行。

## 10. 当前主要限制

- 目录与高德可提供地点、周边餐馆以及估算交通。广州、佛山、顺德的数据覆盖及交通接口检查见[真实接口验收](docs/A_TEST_REPORT.md)。天气和预约库存仍缺少接口，缺失字段保持未知。
- Mock 用于业务流程回归，真实模型联调使用 B 的 DeepSeek 模式。
- 缺少事实数据时营业时间、交通等返回“尚未验证”警告；饮食等自由文字条件不能自动证明满足。
- 协商暂不支持结构化撤销原始硬约束；仍会校验原始需求。
- 手工历史尚无回滚接口。
- 待办由前端派生，没有服务端待办或通知。
- 同步采用 3/5 秒轮询，没有 WebSocket。
- 需求模板只存当前设备，换设备不会同步。
- 当前业务事务适配器及 BackgroundTasks 仅支持单 worker 本地部署；重启中断任务需重试。

## 11. 文档索引

- [C 模块交接与 Swagger 测试指南](docs/C_BACKEND_HANDOFF.md)
- [C 模块本地测试记录](docs/C_LOCAL_TEST_REPORT.md)
- [产品需求与实现状态](docs/PRD.md)
- [技术架构](docs/ARCHITECTURE.md)
- [API 文档](docs/API.md)
- [数据字典](docs/DATA_DICTIONARY.md)
- [技术决策](docs/DECISIONS.md)
- [Git 协作流程](docs/GIT_WORKFLOW.md)
- [当前全流程原型](docs/prototype-v2.html)

## 12. 代码修改入口

C 模块逐项接口对应的 Router 文件、函数、业务函数和模型，以及 A/B/D 对接位置，见 [C 模块交接文档第 6–7 节](docs/C_BACKEND_HANDOFF.md)。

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
