# 旅伴议事厅 Travel Council

多人、多城市、1–5 天短途旅行协商规划微信小程序。

当前版本是团队协作骨架，已经跑通：

`小程序首页 → 演示房间 → 请求后端生成方案 → 展示多日时间轴`

目前使用 Mock 数据，不调用真实大模型和地图服务。这样每位成员都可以立即开发自己的模块。

视觉交互参考保存在 `docs/prototype.html`，可直接用浏览器打开。它不是小程序源码，不要在其中开发正式功能。

## 1. 项目目录

```text
travel-council/
├── miniapp/          # uni-app + Vue 3 + TypeScript 小程序前端
├── backend/          # FastAPI 后端和 Mock 规划接口
├── contracts/        # 前后端共同遵守的数据格式
├── docs/             # 协作文档
├── scripts/          # 给新手使用的启动脚本
└── README.md
```

产品范围、业务流程和开发任务以 `docs/PRD.md` 为准。

## 2. 第一次安装

确保电脑已安装：

- Node.js 18 或以上版本
- Python 3.9 或以上版本
- 微信开发者工具
- Git

在项目根目录运行：

```bash
./scripts/setup.sh
```

该命令会安装前端依赖，并在 `backend/.venv` 创建独立的 Python 环境。

## 3. 日常启动

打开两个终端窗口。

终端一，启动后端：

```bash
./scripts/dev-backend.sh
```

看到 `Uvicorn running on http://127.0.0.1:8000` 表示后端成功。

终端二，启动网页预览：

```bash
./scripts/dev-h5.sh
```

打开终端显示的网址，即可在浏览器查看小程序页面。

## 4. 运行微信小程序版本

在项目根目录运行：

```bash
./scripts/dev-weixin.sh
```

然后打开微信开发者工具，导入：

```text
miniapp/dist/dev/mp-weixin
```

第一次可以使用微信开发者工具提供的测试 AppID。团队真机测试前，需要换成团队自己的小程序 AppID。

## 5. 检查项目是否正常

后端启动后打开：

- 健康检查：http://127.0.0.1:8000/health
- 接口文档：http://127.0.0.1:8000/docs

也可以运行全部自动检查：

```bash
./scripts/check.sh
```

## 6. 团队协作规则

1. `main` 分支必须始终可以运行。
2. 每个人从 `main` 创建自己的功能分支。
3. 不允许私自改变接口字段。
4. 如果必须改字段，先修改 `contracts/` 和 `docs/DATA_DICTIONARY.md`。
5. 每天结束前至少合并一次已经完成的小功能。
6. 不要把 API Key、密码或 `.env` 文件提交到 Git。

详细步骤见 [docs/GIT_WORKFLOW.md](docs/GIT_WORKFLOW.md)。

## 7. 当前接口

| 方法 | 地址 | 作用 |
|---|---|---|
| GET | `/health` | 检查后端是否运行 |
| GET | `/api/trips/demo-trip` | 获取演示房间 |
| POST | `/api/trips/demo-trip/generate` | 生成 Mock 候选方案 |
| GET | `/api/trips/demo-trip/plans` | 获取候选方案 |

接口详细说明见 [docs/API.md](docs/API.md)。

## 8. 常见问题

### 页面提示“连接不到后端”

确认后端终端仍在运行，并打开 `http://127.0.0.1:8000/health` 检查。

### 微信开发者工具里请求失败

开发阶段先在微信开发者工具中关闭合法域名校验。真机测试时不能使用 `127.0.0.1`，需要改为电脑的局域网地址，正式上线则需要 HTTPS 域名。

### 不知道从哪里开始改

- 页面：`miniapp/src/pages/`
- 请求后端：`miniapp/src/services/api.ts`
- 数据类型：`miniapp/src/types/contracts.ts`
- 后端接口：`backend/app/main.py`
- Mock 数据：`contracts/examples/`

