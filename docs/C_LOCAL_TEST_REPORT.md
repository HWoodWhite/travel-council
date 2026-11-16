# C 模块本地测试记录

## 1. 测试结论与范围

2026 年 11 月 12 日，通过 Swagger 手动验证了 C 模块在本地 Mock 环境下的单人主要流程：创建旅行、保存与提交需求、生成 V1、提交反馈、生成 V2、接受并确认行程、手工修改。需求锁定、时间重叠拦截及后端重启后的数据保留均符合本轮预期。

本记录用于团队交接和后续联调。结论仅适用于本轮本地测试，不代表多人场景、真实 AI 规划、真实地图数据或小程序端已完成验收。

## 2. 测试环境与数据

| 项目 | 配置 |
|---|---|
| 测试日期 | 2026-11-12，北京时间 |
| 操作系统 | Windows，PowerShell 启动服务 |
| 后端 | Python 3.12.4、FastAPI、Uvicorn |
| 数据库 | 本地 SQLite |
| 操作入口 | Swagger：`http://127.0.0.1:8000/docs` |
| 登录模式 | `AUTH_DEV_MODE=1`，开发身份，不调用真实微信登录 |
| 规划模式 | `PLANNING_PROVIDER=mock`，任务返回 `provider: mock-template` |
| 本地分支 | `feat/c-business-api` |
| 代码范围 | 基于 `2f92aaf` 的本地未提交变更；该提交号不包含本次全部实现 |
| 参与人数 | 1 人，当前账号同时为成员和发起人 |
| 测试旅行 | `trip-8a33807c`，名称“C模块测试旅行” |
| 旅行日期 | 2099-01-01 08:00 至 2099-01-04 23:59，共四天 |
| 城市 | 广州、佛山、顺德，与固定 Mock 模板匹配 |
| 需求 | 预算 5000、节奏 balanced、步行上限 120 分钟，并填写兴趣、饮食和无障碍等文字要求 |

使用远期日期是为了避免测试旅行被判定为已结束，不表示已核实该日期的景点或交通情况。报告不保存登录 token、AppSecret 或其他登录凭证。

## 3. 手动测试结果

下表根据本轮 Swagger 返回结果、截图及操作者反馈整理。路径中的 `{trip_id}` 均使用上述测试旅行 ID。

| 编号 | 测试操作 | 预期结果 | 实际结果 | 结论 |
|---|---|---|---|---|
| M01 | GET `/health` | 服务正常响应 | 返回正确的健康检查结果，操作者确认 | 通过 |
| M02 | 开发登录、Authorize 后 GET `/api/users/me` | 能识别当前登录用户 | 返回 200 和用户资料 | 通过 |
| M03 | POST `/api/trips` 创建测试旅行 | 创建四天旅行，当前用户为发起人 | 返回旅行 ID；`days=4`、`status=collecting`、成员角色为 organizer | 通过 |
| M04 | PUT `/preferences/me`，`submitted=false`，再 GET 同一路径 | 保存并读回草稿 | PUT 返回 200；GET 返回 200，预算、时间、偏好等内容一致，submitted 为 false | 通过 |
| M05 | 将完整需求中的 submitted 改为 true 并提交 | 正式提交并锁定需求 | 后续 GET 确认 submitted 为 true | 通过 |
| M06 | 正式提交后再次 PUT 需求 | 拒绝修改已提交需求 | 返回 409：“旅行需求已经提交，不能再次修改” | 通过 |
| M07 | POST `/planning-runs`，expected_version=0；随后查询任务及 GET `/plans` | 受理任务，成功后发布 V1 | POST 返回 202；任务 completed、retry_count=0；计划 ID 为 `trip-8a33807c-v1` | 通过 |
| M08 | POST `/feedback`，对 V1 的 d2-3 提出 needs_changes | 保存当前版本的节点反馈 | 返回 V1 的反馈记录，内容及关联节点正确 | 通过 |
| M09 | 发起人已反馈后 GET `/feedback?version=1` | 能读取全员反馈 | 返回 200；包含刚才的意见，pending_member_ids 为空 | 通过 |
| M10 | POST `/revise`，expected_version=1；随后查询任务及当前计划 | 发布 V2，并作为当前计划 | 任务 completed；GET 返回 version=2、计划 ID `trip-8a33807c-v2` | 通过 |
| M11 | 对 V2 提交 accept，再 POST `/confirm`，direct_lock=false | 按全员接受流程确认 | 返回 V2 接受记录；确认结果 unanimous=true、direct_lock=false | 通过 |
| M12 | GET `/api/trips/{trip_id}` | 旅行状态与确认结果一致 | status=confirmed、current_version=2 | 通过 |
| M13 | PUT `/plans/current`，将陈家祠结束时间改为 11:15，expected_manual_revision=0 | 保存有效修改，手工修订号增加，AI 版本不变 | 返回结束时间 11:15、manual_revision=1、version=2 | 通过 |
| M14 | 再 PUT 完整计划，将陈家祠结束时间设为 12:00，expected_manual_revision=1 | 与 11:30 开始的永庆坊重叠，应拒绝保存 | 返回 422、validation_failed；含 severity=error 的 schedule_overlap，关联节点 d1-2 | 通过 |
| M15 | 校验失败后 GET `/plans` | 保留最后一次有效保存的数据 | 操作者确认陈家祠仍在 11:15 结束，manual_revision 仍为 1 | 通过 |
| M16 | 停止后端，在同一终端重新启动，再 GET `/plans` | 数据不因进程重启而丢失 | 操作者确认 V2、manual_revision=1 和结束时间 11:15 均未变化 | 通过 |

说明：表中 `/preferences/me`、`/planning-runs`、`/feedback`、`/revise`、`/confirm` 和 `/plans` 均位于 `/api/trips/{trip_id}` 下；任务查询路径为 `/planning-runs/{run_id}`。

M09 只验证了“已提交自身反馈后可以查看汇总”，没有在本轮手动测试中验证“未反馈时禁止查看”或普通成员越权访问。

## 4. 关键验证结果

### 4.1 AI 版本与手工修订分别记录

本轮 V1 通过反馈触发修订，成功发布 V2。之后手工修改只将 manual_revision 从 0 增至 1，AI version 保持 2。

手工修改响应中的 `confirmation_applies_to_original=true` 表示原先的全员确认针对修改前的行程，不表示成员已重新接受修改后的安排。

### 4.2 时间冲突会阻止保存

错误请求将陈家祠安排至 12:00，但下一节点永庆坊从 11:30 开始。后端返回：

```json
{
  "code": "schedule_overlap",
  "severity": "error",
  "message": "行程节点时间发生重叠",
  "node_id": "d1-2"
}
```

完整错误响应为 HTTP 422，外层 code 为 validation_failed，并提示“修改未通过校验，未保存”。随后读取和重启后读取均保留原来的 11:15，验证了失败请求没有覆盖有效数据。

### 4.3 未验证警告不等于约束满足

生成和手工修改返回了以下 warning：营业时间缺失、交通耗时未验证、步行量未完整验证、饮食及无障碍等文字要求待核实。当前规则允许带 warning 发布计划；存在 error 时拒绝发布或保存。

因此，本轮通过只说明业务流程和已执行的校验符合预期，不能据此认定路线的真实可行性或所有个人需求均已满足。

## 5. 自动化测试记录（与手动测试分开）

开发过程中已执行后端测试命令：

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
```

记录结果为 **34 passed，1 warning**。这属于此前开发阶段的自动化执行结果，本次编写测试记录未重新运行测试。

测试文件覆盖原有 API、业务版本与反馈、权限检查、重复请求和并发启动、协商流程、超时/重启恢复、持久化及 Validator 等。相关文件位于 `backend/tests/`，主要包括 `test_business_api.py`、`test_business_persistence.py` 和 `test_business_validator.py`。

warning 为 Starlette TestClient 对当前 httpx 用法的弃用提示，并非测试用例失败。自动化使用测试规划器、内存或临时数据库，不能代替真实服务和前端联调。

## 6. 已知限制与后续测试

| 项目 | 当前情况与后续工作 |
|---|---|
| Mock 内容 | V2 仍使用固定模板，不会根据修改意见取消珠江夜游；本轮只验证修订业务流程 |
| 模板冲突文案 | “珠江夜游与一名成员的离队时间冲突”来自模板，不是本次真实检测结果，后续应区分示例文案与实际校验问题 |
| 多人权限 | 本轮仅一个账号；需增加普通成员和非成员，手测反馈隐私、发起人权限及跨旅行访问隔离 |
| V3 与直接锁定 | 本轮在 V2 正常确认；V3 上限、manual_resolution、直接锁定及二次确认尚未手测 |
| 协商流程 | 尚未手测问题生成、提交协商原文、解读及确认；需要可产生问题的规划器场景 |
| 其他校验 | 预算超限、必去地点缺失、成员可用时间、营业时间、交通和步行限制等，需继续构造场景验证 |
| 重复与过期请求 | 本轮未单独手测生成请求幂等、旧版本反馈、过期手工修订号以及运行期间解散旅行 |
| A 数据对接 | 接入真实 POI、营业时间、交通事实，并核对数据库适配和费用口径 |
| B AI 对接 | 接入真实生成、修复和协商解读，检查需求及反馈是否实际影响路线 |
| D 前端联调 | 小程序实际页面中的提交、轮询、反馈、确认和手工编辑尚待联调 |

当前可交接结论：**C 核心后端初版的本地 Mock 单人主要流程已验证，可进入多人测试及 A/B/D 联调阶段。**

接口请求示例和接入说明见 [C 模块交接文档](C_BACKEND_HANDOFF.md)，接口总览见 [API 文档](API.md)。
