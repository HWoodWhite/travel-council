# ABCD 第一轮整体测试报告

测试日期：2026-11-17，UTC+8。代码基线：`integration/abcd`，`3776c628cc831ea0de09a96efb438c45ba53dd72`。报告整理时间：2026-11-17T13:13:55+08:00。

后续四项修复与复测见 [ABCD 联调日志](ABCD_INTEGRATION_LOG.md)。本报告保留首轮基线的原始结果。

本轮现有自动化、数据离线检查和构建均通过，但完整用户流程未通过验收。实际 H5 页面的两种最终确认均被 409 拦截；协商后继续生成、硬冲突转协商和修订前群聊结论也有流程缺口。没有修改功能，没有提交或推送测试文档，没有合入 main。

## 1 测试范围与环境

本地已执行 `git fetch origin`、`git pull --ff-only origin integration/abcd`，结果为 Already up to date。本轮所有结果来自上述合并提交的新执行，不沿用 11 月 16 日的通过数。

| 项目 | 本轮实际使用 |
|---|---|
| ABC 来源 | `integration/abc@5858093`，含 A `309a376`、C `26bb10b`、B `215f85b` |
| D 来源 | `feat/d-miniapp@00bd0bf` |
| 系统及运行时 | Windows，Python 3.12.12，Node 24.15.0，npm 11.12.1 |
| 后端依赖 | pytest 8.4.2、FastAPI 0.163.1、Starlette 1.10.0、httpx 0.28.1、Pydantic 2.14.3 |
| 规划器 | `PLANNING_PROVIDER=b`，`B_PLANNER_BACKEND=deterministic`，正式产品 Provider，无测试 Provider 注入 |
| 身份及旅行 | `AUTH_DEV_MODE=1`；专用开发身份、三人旅行，另加非成员；旅行日期从 2026-11-20 起 |
| API 验收 | 实际 uvicorn HTTP 服务 `127.0.0.1:18017`；独立 `api-flow.db`；完成后停止 |
| H5 验收 | 本轮 H5 生产产物，Edge 无头浏览器、430×932 模拟移动视口、三个隔离浏览器上下文；独立 `ui-service.db`，后端 8000、静态服务 15173；完成后停止 |
| 数据隔离 | 文件型测试数据库位于 `.cache/abcd-round1-20261117/`；pytest 业务数据库为内存或专用临时库；没有使用既有开发旅行库 |
| 外部服务 | 未配置 DeepSeek／高德 Key；模型和地图外部调用均为 0 次 |

H5 的账号、头像、旅行、加入与原始需求通过正常 API 准备；页面实际验证生成 V1、成员反馈、两种确认、编辑保存、草稿及冲突保护。其他成员的接受反馈及确认失败后的后端对照通过正常 API 完成。H5 编辑用例以前述后端对照确认作为前置条件，不能据此称 D 的完整确认闭环已经走通。

## 2 本轮结果

| 检查层次 | 本轮结果 | 证据 |
|---|---|---|
| 后端 `pytest backend/tests` | 169 通过，0 失败／错误／跳过；1 条依赖弃用提示 | [日志](../.cache/abcd-round1-20261117/backend-pytest.log)、[结构化结果](../.cache/abcd-round1-20261117/backend-summary.json) |
| 前端 `npm run test:api` | 296 通过，0 失败／跳过 | [日志](../.cache/abcd-round1-20261117/frontend-test-api.stdout.log) |
| 前端类型检查 | 通过 | [日志](../.cache/abcd-round1-20261117/frontend-type-check.stdout.log) |
| H5 生产构建 | 通过 | [日志](../.cache/abcd-round1-20261117/frontend-build-h5.stdout.log) |
| 微信小程序生产构建 | 通过 | [日志](../.cache/abcd-round1-20261117/frontend-build-mp-weixin.stdout.log) |
| A 目录离线验收 | 6/6 通过，5,354 POI、3 条路线，重复导入和重连一致 | [JSON](../.cache/abcd-round1-20261117/a-catalog-offline.json) |
| A 供数离线验收 | 4/4 通过，任务证据绑定、幂等和持久化 | [JSON](../.cache/abcd-round1-20261117/a-planning-offline.json) |
| 实际 HTTP 主流程 | 60 项：55 通过、5 未达预期 | [JSON](../.cache/abcd-round1-20261117/api-flow-results.json) |
| 实际目录协商补充 | 11 项：10 通过、1 未达预期 | [JSON](../.cache/abcd-round1-20261117/api-decision-results.json) |
| H5 流程及配套对照 | 12 项：10 通过、2 未达预期；含 1 项后端合同对照，两项失败均指向同一确认问题 | [首轮](../.cache/abcd-round1-20261117/ui-summary.json)、[定向补测](../.cache/abcd-round1-20261117/ui-recheck-summary.json) |

统计按层次分开，不能把重复覆盖相加当作独立功能数。71 个 HTTP 检查点合计 65 通过、6 未达预期，其中 1 项是 deterministic 模式能力限制；两个确认失败检查对应同一接口差异。H5 相关 12 项中 UI07 为后端合同对照，其余 11 项为页面检查。现有自动化 465 项通过不等于整体业务已验收。

已通过的主要行为：独立三人身份、需求草稿和提交锁定、需求隐私、角色权限、V1/V2/V3、幂等请求、新版反馈隔离、旧版保护、禁止 V4、历史保留、后端提醒预览及显式接受后确认、人工修订、失败不落库、过期修订拒绝、已完成记录重启后保留、多城节点归属。H5 另验证了成员无生成／锁定入口、真实页面提交反馈、编辑保存只增加人工修订号、重新读取保留草稿、并发修改阻止覆盖。

预期中的 401/403/409/422 拒绝属于通过项；用户应能完成确认却被 409 拒绝属于未达预期。脚本退出码 0 只代表执行完整，应以用例状态判断结果。完整清单见 [逐项用例记录](ABCD_TEST_CASES_2026-11-17.md)。

## 3 需要组员核对的问题

### R1 01 最终确认与直接锁定被新提醒契约拦截

优先级 P1，初步归属 D 主接入、C 核对契约。本轮已通过 API 和实际 H5 复现；不是仅凭代码推测。用例：API-040、API-053、UI05、UI06。

复现：三名成员加入并提交需求 → 生成带待核实提醒的 V1 → 全员接受 → 发起人在页面点击“确认本版为最终行程”并确认；另一分支操作“直接锁定本版行程”并确认。

预期：展示本版未核实事项，用户明确接受后确认成功。实际：两种页面操作均 POST `/confirm` 返回 409 `warning_acknowledgement_required`，提示“请先查看行程提示，了解尚未核实的信息后再确认”，旅行仍为 `reviewing`。

对照：通过正常 GET `/confirmation-preview` 读取最新预览，再显式提交 `acknowledged_warnings=true`、当前 `warnings_token` 和 `expected_manual_revision`，两种后端确认均成功，提醒仍保留。D 当前未请求预览，也未发送两个提醒确认字段；直接锁定已有的 `acknowledged` 与提醒确认字段含义不同。

定位：[miniapp/src/services/confirmation-session.ts:146](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/services/confirmation-session.ts#L146)；[miniapp/src/types/business.ts:55](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/types/business.ts#L55)；[backend/app/services/business_service.py:345](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/backend/app/services/business_service.py#L345)。

![全员接受后最终确认仍显示错误](../.cache/abcd-round1-20261117/ui09-final-confirm-error-detail.png)

### R1 02 模糊必去地点确认具体候选后仍无法发布 V1

优先级 P1，初步归属 B/C。用例 NEG-011。本轮新增具体复现，根因仍需成员核对。

复现：必去填写“公园” → 实际目录返回多个候选 → 选择“广东省广州市越秀区越秀公园景区”，包含目录 ID `mct:6a021bdbf4e19eab4fa2a744` → 提交结论并重新解读到 revision 2 → 确认最新解读 → 显式继续生成。

预期：已确认的候选用于后续规划，V1 正常发布。实际：任务两次内部修复后 `failed`，唯一 error 级校验项为 `missing_required_place`。没有发布假成功计划。

候选、结论提交、revision 更新、拒绝旧解读、确认最新解读、确认后不自动生成均已通过。初步怀疑已确认具体候选与 C 对原始“公园”的完整名称／ID 校验没有统一；没有证实全部内部原因。定位：[backend/app/services/b_planning_provider.py:300](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/backend/app/services/b_planning_provider.py#L300)；[backend/app/validators/business_validator.py:113](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/backend/app/validators/business_validator.py#L113)。完整状态和输入见 [协商证据](../.cache/abcd-round1-20261117/api-decision-results.json)。

### R1 03 互斥硬要求未转入发起人协商

优先级 P1，初步归属 B/C；对应 ABC 交接中的已知缺口，本轮复现。用例 API-057。

复现：一名成员要求必去陈家祠，另一名成员要求避开陈家祠 → 发起生成。预期：进入待决策并向发起人提出可确认的取舍。实际：两次修复后任务 `failed`，`decisions=[]`，未进入协商。失败后没有发布行程，安全拒绝行为通过（API-058），但预期的人工取舍路径缺失。

### R1 04 修订可跳过群聊结论及确认解读

优先级 P1，初步归属 B/C/D；对应既有产品流程缺口，本轮复现。用例 API-030。

复现：V1 三人反馈收齐，其中有人要求修改 → 未提交群聊结论、未确认解读 → 直接 POST `/revise`。实际 V2 发布成功，协商记录为空。按约定产品流程，此阶段应先收集小队共同结论并确认解读。定位：[miniapp/src/pages/plan/plan.vue:500](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/pages/plan/plan.vue#L500)；[miniapp/src/services/revision-run.ts:164](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/services/revision-run.ts#L164)。这项是业务流程要求未落实，接口任务本身成功不代表用例通过。

### R1 05 离线模式没有落实删除节点的反馈

类型：已知模式能力限制，归属 B；不据此判断真实 DeepSeek 效果。用例 API-031。

反馈原文为“请删除第1天的陈家祠（节点 n1-1），其余行程保留”。V2 成功发布，但第1天仍保留同一 `gz-chen-clan` 节点及安排。该检查按产品效果记为未达预期，独立标明发生于 `b-deterministic`。真实模型反馈语义验收因缺 Key 尚未执行。

## 4 观察项与适用范围

| 编号 | 观察 | 本轮判断 |
|---|---|---|
| OBS-01 | H5 人均金额区显示 ¥0，节点显示约 ¥0；后端同时为 `cost_status=unverified`、`budget_status=undetermined` | D 金额区没有按新费用状态区分。页面摘要和独立 warnings 列表已有未核实说明，不能说完全没有提醒；建议 A/B/C/D 统一显示口径 |
| OBS-02 | 多城用例中同一天出现“佛山市祖庙博物馆”与“佛山市祖庙博物馆景区”，目录 ID 不同 | 疑似同一实体重复安排，待 A/B 核实，不计已证实缺陷 |
| OBS-03 | Starlette TestClient 使用 httpx 产生 1 条弃用提示 | 不影响本轮通过结果，没有升级或修改依赖 |

OBS-01 代码位置：[miniapp/src/pages/plan/plan.vue:31](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/pages/plan/plan.vue#L31)、[miniapp/src/pages/plan/plan.vue:42](https://github.com/ljllynn126/travel-council/blob/3776c628cc831ea0de09a96efb438c45ba53dd72/miniapp/src/pages/plan/plan.vue#L42)；当前 warnings 展示见同文件 45 行。OBS-02 具体目录 ID 为 `fs-ancestral-temple` 与 `mct:174c75b9df286796243a2459`，输入和完整计划保存在 API-060。

| 范围 | 状态 | 原因／本轮边界 |
|---|---|---|
| 真实 DeepSeek 生成、反馈语义与路线质量 | 阻塞 | 本机未发现 `backend/.env`，进程未配置 `DEEPSEEK_API_KEY`；未借用其他来源凭据 |
| 高德在线供数、真实交通／营业／票价 | 阻塞 | 未配置 `AMAP_WEB_SERVICE_KEY`；离线数据没有坐标，未知事实保留提醒 |
| 正式微信登录 | 未测 | 本轮使用稳定 device_id 开发身份，没有调用微信 jscode2session |
| 微信开发者工具界面与原生弹窗／picker | 未测 | 已构建通过；本轮交互使用 H5，不能替代微信运行时 |
| 两台或多台真实手机 | 未测 | 三个独立 H5 上下文及三人 API 身份均在同一台电脑 |
| 真正断网、丢失回包、认证失效恢复、后台切换 | 未测 | 本轮页面补测覆盖草稿及并发保护，未覆盖这些实际异常 |
| 任务运行中重启、取消或规划中解散 | 未追加实际 HTTP 验收 | 本轮重启验证的是已完成计划／确认记录保留；不等同运行中恢复 |
| 连续步行口径、天气、预约库存 | 未新增验收 | 保留 ABC 文档已有边界，不声明已核实 |

初次 H5 的 UI09 等待条件误用了不同文案，导致测试脚本超时；实际页面已经正确拒绝普通成员编辑。仅修正缓存中的测试定位后，UI09 定向复测通过，产品代码没有改动。原始日志保留；最终 12 项统计采用有效定向结果。首轮网络列表包含 OPTIONS 预检 200，不能作为确认成功；实际 POST 的两次 409 由 `ui-backend.log` 核对。

## 5 证据与后续复测入口

完整逐项预期／实际：[ABCD_TEST_CASES_2026-11-17.md](ABCD_TEST_CASES_2026-11-17.md)。原始本机证据目录：`.cache/abcd-round1-20261117/`，包括 API 请求响应、脚本、测试日志、JSON 与截图。凭据没有写入报告；原始数据库和浏览器资料不随转发包提供。

本次生成的 [可独立打开 HTML 报告](../.cache/abcd-round1-20261117/ABCD_Round1_2026-11-17.html) 包含用例和嵌入截图；[转发包](../.cache/abcd-round1-20261117/ABCD_Round1_2026-11-17.zip) 包含 HTML、两份 Markdown 和截图。它们无需依赖收件人的仓库目录。后续复测使用新的输出目录和测试库，保留本轮证据。

优先处理 R1 01，恢复小程序最终确认入口；同时由 B/C 核对 R1 02、R1 03，由 B/C/D 明确并补齐 R1 04。之后在新提交上重新验证对应失败用例和主流程。真实模型、地图及微信真机验收应另记结果，不能用本轮离线通过数替代。本轮没有实施这些修复。

## 6 可转发给组员的摘要

今天基于 integration/abcd 的 3776c62 做了第一轮整体测试。后端169项、前端296项及类型检查、H5和微信构建都通过；另跑了三人实际API流程和H5页面。实际HTTP共71点，65通过、6未达预期；H5相关12点（含1个后端对照），10通过、2未达预期，两项都对应最终确认问题。

目前最直接的阻塞是：D没有对接C新增的未核实事项确认字段，普通确认和直接锁定都会409。还复现了“公园”选定具体候选后仍生成失败、硬冲突没有转入协商、修订可跳过群聊结论。离线模式也没有实际落实删除节点的反馈，这项先作为模式限制，不能据此判断真实模型。具体步骤、错误码、模块初步归属和截图已记录。

本轮没有修改功能，也没有合到main。真实模型和地图因为本机没有Key，微信真机和多设备场景也还没测，暂时不能说整套已经验收通过。大家可以先看报告中R1 01到R1 04的对接和流程问题。
