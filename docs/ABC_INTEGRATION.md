# A+B+C 后端整合交接

本分支用于 D 合入后开展 App 联调，不表示所有需求已验收完成。整合日期：2026-11-16。

## 1. 分支和来源

- 联调分支：`integration/abc`。
- 起点：`origin/main` 的 `2f92aaf`。
- A：`feat/a-data-storage`，`309a376`。
- C：`feat/c-business-api`，`26bb10b`。
- B：`feat/b-ai-planning`，`215f85b`。
- 合并顺序：A → C → B，保留原提交历史；三次合并均自动完成，无文本冲突。后端合并提交为 `ec18241`。
- 没有合入 `feat/d-miniapp`，没有更新 `main`。B 原分支携带的 `miniapp/src/manifest.json` AppID 配置随合并保留，D 合并时确认使用本组的小程序配置。

主要装配：`backend/app/main.py` 同时注册 A 的事实数据服务和 B 的规划提供者；`business_service.py` 保留 A 的任务快照与 C 的状态、版本、费用提醒和确认逻辑。

## 2. D 如何取得代码

联调分支推送后，D 先提交或妥善保存自己的改动，再在自己的前端分支执行：

```powershell
git fetch origin
git switch feat/d-miniapp
git merge origin/integration/abc
```

如本地尚无 D 分支，先用 `git switch --track origin/feat/d-miniapp` 创建。发生冲突时核对双方行为，不用整目录覆盖；对应模块负责人共同确认。D 的分支可能已有早期 A/B/C 代码，Git 会按共同祖先合并增量。

## 3. Windows 后端启动

以下命令在整合后的项目根目录执行。使用独立测试库，避免与已有开发数据混用。

```powershell
python -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Path .cache -Force | Out-Null
$env:TRAVEL_COUNCIL_DB_PATH = Join-Path (Get-Location).Path '.cache/abc-local.db'
.\backend\.venv\Scripts\python.exe scripts/check_a.py --database $env:TRAVEL_COUNCIL_DB_PATH --report .cache/abc-data-check.json
$env:AUTH_DEV_MODE = "1"
$env:PLANNING_PROVIDER = "b"
$env:B_PLANNER_BACKEND = "deterministic"
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

已有虚拟环境时更新 requirements 即可。Swagger：`http://127.0.0.1:8000/docs`。数据检查脚本默认离线，不请求地图接口。导入目录不等于票价、营业时间和交通数据全部已核实。

| 配置 | 用途 |
| --- | --- |
| `PLANNING_PROVIDER=mock` | C 固定模板回归 |
| `PLANNING_PROVIDER=b`，`B_PLANNER_BACKEND=deterministic` | 离线 A+B+C 流程联调 |
| `PLANNING_PROVIDER=b`，`B_PLANNER_BACKEND=deepseek` | 真实模型；需本地配置 `DEEPSEEK_API_KEY`，产生 API 用量 |
| `PLANNING_PROVIDER` 留空 | 未启用规划器，规划请求返回 503 |

真实模型配置可保存在被 Git 忽略的 `backend/.env` 中；已有进程环境变量优先，切换后重启服务。不要提交 Key、测试数据库或日志。前端 API 地址由 `VITE_API_BASE_URL` 配置，入口为 `miniapp/src/services/request.ts`；真机不能用手机自身的 `127.0.0.1` 访问电脑，需要可达的后端地址及对应监听、开发网络配置。

## 4. 本次整合验证

- 合并后的后端自动化测试：**169 项通过**，有一条 Starlette/httpx 弃用警告，未导致失败。
- 在合并后的实际服务上重跑三人流程及边界检查：**59 个检查点通过**。覆盖需求收集、V1/V2、重复请求、权限、旧版本拦截、费用提醒、最终确认、手工修改、失败修改不落库，以及重启后记录保留。
- A 离线数据初始化、重复导入和重新打开数据库的检查通过。
- 对后端、脚本及示例目录中 98 个受版本控制文件进行比较，与此前 A309a376+B215f85b+C26bb10b 测试副本一致（忽略换行差异）。
- 本次合并没有重新调用付费 AI。相同后端代码此前已做真实 DeepSeek 两人生成、反馈修订、确认，以及五组需求场景测试；成功与限制见下一节，不能将任务完成等同于全部用户要求满足。
- 本次不包含 D 页面构建、微信登录实测或真机验收。

重跑后端测试：

```powershell
$env:PYTHONPATH = Join-Path (Get-Location).Path 'backend'
$env:PYTHONUTF8 = "1"
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q -p no:cacheprovider --basetemp=.cache/pytest-abc
```

`--basetemp` 仅用于专用测试目录，pytest 会清理该目录，不要指向个人文件或数据库目录。

## 5. D 接入重点

- 接口与字段：[API](API.md)、[C 后端交接](C_BACKEND_HANDOFF.md)、[B 交付](B_DELIVERY.md)、[A 接入说明](A_INTEGRATION.md)。
- 任务返回 202 后轮询状态，区分完成、等待发起人决策和失败；不要把任务受理当成生成完成。
- 最终确认前读取 `GET /api/trips/{id}/confirmation-preview`。需要提醒时展示未核实项目；用户明确接受后，再提交 `acknowledged_warnings=true`、当前 `warnings_token` 和 `expected_manual_revision`。取消不发送确认请求；过期凭据需刷新预览。
- `cost_status=unverified`、`budget_status=undetermined` 时，不显示“整趟行程未超预算”，也不能仅凭费用为 0 就显示免费。确认后继续显示未核实提示。
- V3 后不得生成 V4；人工修改、权限和版本冲突按后端返回处理。
- 联调问题应附操作步骤、当前版本、HTTP 状态和响应错误；不要发送登录 token 或 API Key。

## 6. 已知限制和待完成项

这些是整合前已发现的行为，不属于本次合并已修复事项。

1. 成员硬要求互相冲突（例如同一地点一人必去、一人避开）时，实测两次修复后失败，尚未完整进入发起人协商流程。需要 B/C 完善“提出问题、确认取舍、将取舍用于后续规划”。
2. V1/V2 收齐反馈后可以直接修订，尚未强制要求先提交群聊结论并确认解读。现有待决策流程主要用于首次生成 V1 前，B/C/D 需按产品要求补齐修订阶段流程。
3. Review Agent 的整理/解读主要为原文条目与模板，尚未完整实现语义归纳和结构化限制。真实 AI 曾遗漏“第二天只逛一个景点”；明确指定删除节点的另一场景成功，不能据此保证所有表达均可靠。
4. C 当前步行校验使用单日已知累计步行量，与文档中的“连续步行上限”含义不同，需要统一定义并修正。
5. AI 文字说明仍可能出现“未知票价按 0 元估算”。结构化字段已保留未核实状态，建议 B 将文字统一为“价格未知，暂未计入合计”。
6. deterministic 的固定安排可能不满足中午出发等时间限制；实测 C 正确拦截并恢复可重试状态。该模式用于流程联调，不代表真实模型效果。
7. 数据缺失时只能生成带提示的草案；未知营业时间、交通时长、无障碍条件及步行量不代表已验证。此前低预算场景保留了费用不完整提示，不能据此认定实际费用符合预算。

以上事项和 D 的完整 App 联调应分别验收，再决定是否合入 main。
