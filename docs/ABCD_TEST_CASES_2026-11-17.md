# ABCD 第一轮整体测试逐项记录

日期：2026-11-17，UTC+8。基线：`integration/abcd@3776c62`。所有产品结果均来自该提交，没有实施功能修复。

参见 [测试报告](ABCD_TEST_REPORT_2026-11-17.md)。HTTP 71项为65通过、6未达预期，H5 12项为10通过、2未达预期。正常的权限／状态拒绝计通过；失败检查按实际产品预期评定。

## 实际 HTTP 检查

| 编号 | 场景 | 预期 | 实际摘要 | 结果 |
|---|---|---|---|---|
| API-001 | 独立实际HTTP服务健康检查 | HTTP 200 | {"status":"ok","service":"travel-council-api"} | 通过 |
| API-002 | 四个开发登录身份相互独立 | 不同device_id对应不同用户 | {"owner":"user-f60e841a0d92","member1":"user-8c87d8491878","member2":"user-7460bd726e8c","outsider":"user-d39fe4923b66"} | 通过 |
| API-003 | 三人创建加入及角色 | 3名成员、1名发起人 | {"id":"trip-38b77a3c","title":"ABCD-R1-main","start_date":"2026-11-20","start_time":"09:00","end_date":"2026-11-21","end_time":"18:00","days":2,"status":"collecting","cur | 通过 |
| API-004 | 需求草稿保存读回 | 草稿读回一致且未正式提交 | {"budget":1200.0,"pace":"balanced","interests":[],"must_visit":[],"avoid":[],"available_from":null,"available_until":null,"walking_limit_minutes":null,"dietary_restrictio | 通过 |
| API-005 | owner正式提交需求 | HTTP200且submitted=true | {"budget":1000.0,"pace":"balanced","interests":["文化"],"must_visit":[],"avoid":[],"available_from":null,"available_until":null,"walking_limit_minutes":null,"dietary_restri | 通过 |
| API-006 | member1正式提交需求 | HTTP200且submitted=true | {"budget":1100.0,"pace":"balanced","interests":["文化"],"must_visit":[],"avoid":[],"available_from":null,"available_until":null,"walking_limit_minutes":null,"dietary_restri | 通过 |
| API-007 | member2正式提交需求 | HTTP200且submitted=true | {"budget":1200.0,"pace":"balanced","interests":["文化"],"must_visit":[],"avoid":[],"available_from":null,"available_until":null,"walking_limit_minutes":null,"dietary_restri | 通过 |
| API-008 | 正式提交后需求锁定 | HTTP409拒绝修改 | HTTP 409；旅行需求已经提交，不能再次修改 | 通过 |
| API-009 | 房间不泄露成员原始需求 | 只含成员与提交状态 | {"id":"trip-38b77a3c","title":"ABCD-R1-main","start_date":"2026-11-20","start_time":"09:00","end_date":"2026-11-21","end_time":"18:00","days":2,"status":"collecting","cur | 通过 |
| API-010 | 非成员不能查看计划 | HTTP403 | HTTP 403；not_member | 通过 |
| API-011 | 未登录不能查看计划 | HTTP401 | HTTP 401；请先登录 | 通过 |
| API-012 | 普通成员不能发起生成 | HTTP403 organizer_required | HTTP 403；organizer_required | 通过 |
| API-013 | V1异步任务真实供数后发布 | 202→completed，provider=b-deterministic | run=completed；provider=b-deterministic | 通过 |
| API-014 | V1三名成员均可读取同一计划 | 同一已发布V1 | {"plan_id":"trip-38b77a3c-v1","version":1} | 通过 |
| API-015 | 缺失费用事实保留未核实状态 | 费用unverified、预算undetermined、有明确提醒 | {"id":"trip-38b77a3c-v1","trip_id":"trip-38b77a3c","version":1,"name":"按成员需求生成的行程 V1（balanced）","score":80,"estimated_cost_per_member":0.0,"pace":"balanced","summary":"依据 | 通过 |
| API-016 | 相同request_id重放不新建任务 | 返回同一run_id | run=completed；provider=b-deterministic | 通过 |
| API-017 | 重复请求不重复发布V1 | 仅1个版本 | {"versions":[{"plan_id":"trip-38b77a3c-v1","version":1}],"manual_revision":0,"confirmation":null,"confirmation_applies_to_original":false} | 通过 |
| API-018 | 相同request_id不能换请求内容 | HTTP409 idempotency_conflict | HTTP 409；idempotency_conflict | 通过 |
| API-019 | 旧expected_version被拒绝 | HTTP409 stale_version | HTTP 409；stale_version | 通过 |
| API-020 | 规划后冻结原始需求 | HTTP409 | HTTP 409；开始规划后不能修改或补交原始需求 | 通过 |
| API-021 | 规划后冻结成员加入 | HTTP409 | HTTP 409；开始规划后不能加入新成员 | 通过 |
| API-022 | 发起人反馈前不能读取全员意见 | HTTP409 own_feedback_required | HTTP 409；own_feedback_required | 通过 |
| API-023 | 普通成员不能读取全员意见 | HTTP403 | HTTP 403；organizer_required | 通过 |
| API-024 | 修改反馈不能为空 | HTTP422 | HTTP 422；[{'type': 'value_error', 'loc': ['body'], 'msg': 'Value error, 提出修改意见时请填写具体原因', 'input': {'plan_id': 'trip-38b77a3c-v1', 'decision': 'needs_changes', 'content': '  '}, 'ctx': {'error': {}}}] | 通过 |
| API-025 | V1 member1反馈保存 | HTTP200 | {"plan_id":"trip-38b77a3c-v1","decision":"needs_changes","content":"请删除第1天的陈家祠（节点n1-1），其余行程保留。","node_id":null,"user_id":"user-8c87d8491878","version":1,"updated_at":"202 | 通过 |
| API-026 | V1 owner反馈保存 | HTTP200 | {"plan_id":"trip-38b77a3c-v1","decision":"accept","content":null,"node_id":null,"user_id":"user-f60e841a0d92","version":1,"updated_at":"2026-11-17T05:04:28.085107Z"} | 通过 |
| API-027 | V1 member2反馈保存 | HTTP200 | {"plan_id":"trip-38b77a3c-v1","decision":"accept","content":null,"node_id":null,"user_id":"user-7460bd726e8c","version":1,"updated_at":"2026-11-17T05:04:28.092259Z"} | 通过 |
| API-028 | 发起人反馈后读取全员及缺席名单 | 3条反馈、无人缺席 | {"version":1,"feedback":[{"plan_id":"trip-38b77a3c-v1","decision":"needs_changes","content":"请删除第1天的陈家祠（节点n1-1），其余行程保留。","node_id":null,"user_id":"user-8c87d8491878","ver | 通过 |
| API-029 | V2业务版本链路 | 202→completed且生成V2 | run=completed；provider=b-deterministic | 通过 |
| API-030 | 修订阶段按产品要求先确认群聊结论 | 需要修改时先组织结论与确认解读，再修订 | 未提交群聊结论；decisions=[]；V2 completed | 未达预期 |
| API-031 | 离线规划器反馈删除节点的实际效果 | 反馈明确要求删除的第1天节点在V2移除 | 明确要求删除陈家祠，V2仍保留同一节点 | 未达预期 |
| API-032 | 新版不继承旧版反馈 | V2本人反馈为null | null | 通过 |
| API-033 | 不能向旧版本提交反馈 | HTTP409 stale_version | HTTP 409；stale_version | 通过 |
| API-034 | V1历史内容保持原样 | 原V1完整保留 | {"trip_id":"trip-38b77a3c","version":1,"plan":{"id":"trip-38b77a3c-v1","trip_id":"trip-38b77a3c","version":1,"name":"按成员需求生成的行程 V1（balanced）","score":80,"estimated_cost_p | 通过 |
| API-035 | 不存在的节点不能关联反馈 | HTTP422 unknown_node | HTTP 422；unknown_node | 通过 |
| API-036 | 缺少成员反馈时阻止直接修订 | HTTP409 feedback_pending | HTTP 409；feedback_pending | 通过 |
| API-037 | V3业务版本链路 | 202→completed生成V3 | run=completed；provider=b-deterministic | 通过 |
| API-038 | V3有异议进入人工处理 | manual_resolution | {"id":"trip-38b77a3c","title":"ABCD-R1-main","start_date":"2026-11-20","start_time":"09:00","end_date":"2026-11-21","end_time":"18:00","days":2,"status":"manual_resolutio | 通过 |
| API-039 | 最多V3拒绝V4 | HTTP409 version_limit | HTTP 409；version_limit | 通过 |
| API-040 | D现有直接锁定请求兼容新版C | 用户完成D直接锁定后可成功确认 | HTTP 409；warning_acknowledgement_required | 未达预期 |
| API-041 | 最终确认预览返回全部未核实提醒 | 需要确认、有提醒、有当前token | {"plan_id":"trip-38b77a3c-v3","manual_revision":0,"warnings":["待核实｜离线目录中没有当前条件的有效路线","待核实｜缺少可靠数据，未填写0或由模型推断","待核实｜缺少近期营业原文或已维护日期规则","待核实｜尚无入口坐标；路线可能使用地点中心坐标","待核实｜费用待核实：2 | 通过 |
| API-042 | 过期提醒token不能确认 | HTTP409 warning_acknowledgement_required | HTTP 409；warning_acknowledgement_required | 通过 |
| API-043 | 显式接受提醒后后端直接锁定成功 | 200、direct_lock=true、unanimous=false、提醒快照保留 | {"plan_id":"trip-38b77a3c-v3","user_id":"user-f60e841a0d92","direct_lock":true,"unanimous":false,"manual_revision":0,"acknowledged_warnings":true,"warnings":["待核实｜离线目录中没有 | 通过 |
| API-044 | 确认后停止成员反馈 | HTTP409 invalid_state | HTTP 409；invalid_state | 通过 |
| API-045 | 普通成员不能人工修改 | HTTP403 organizer_required | HTTP 403；organizer_required | 通过 |
| API-046 | 确认后有效人工修改保存 | 200、manual_revision=1、AI版本仍3 | {"plan":{"id":"trip-38b77a3c-v3","trip_id":"trip-38b77a3c","version":3,"name":"按成员需求生成的行程 V3（balanced）-manual-r1","score":80,"estimated_cost_per_member":0.0,"pace":"balan | 通过 |
| API-047 | 过期人工修订号不能覆盖 | HTTP409 stale_revision | HTTP 409；stale_revision | 通过 |
| API-048 | 非法时间人工修改被校验拒绝 | HTTP422 validation_failed | HTTP 422；validation_failed | 通过 |
| API-049 | 失败修改不落库 | 保留上次成功保存计划及manual_revision=1 | {"trip_id":"trip-38b77a3c","version":3,"plan":{"id":"trip-38b77a3c-v3","trip_id":"trip-38b77a3c","version":3,"name":"按成员需求生成的行程 V3（balanced）-manual-r1","score":80,"estima | 通过 |
| API-050 | 三版历史及原确认适用范围 | 3版、人工修改后原确认适用范围有标记 | {"versions":[{"plan_id":"trip-38b77a3c-v1","version":1},{"plan_id":"trip-38b77a3c-v2","version":2},{"plan_id":"trip-38b77a3c-v3","version":3}],"manual_revision":1,"confir | 通过 |
| API-051 | 后端重启后计划及人工修订持久保留 | 计划完整一致且manual_revision=1 | {"trip_id":"trip-38b77a3c","version":3,"plan":{"id":"trip-38b77a3c-v3","trip_id":"trip-38b77a3c","version":3,"name":"按成员需求生成的行程 V3（balanced）-manual-r1","score":80,"estima | 通过 |
| API-052 | 重启后确认记录及版本历史保留 | 确认、三版历史完整保留 | {"versions":[{"plan_id":"trip-38b77a3c-v1","version":1},{"plan_id":"trip-38b77a3c-v2","version":2},{"plan_id":"trip-38b77a3c-v3","version":3}],"manual_revision":1,"confir | 通过 |
| API-053 | D现有全员接受确认请求兼容新版C | 全员接受后D可正常确认 | HTTP 409；warning_acknowledgement_required | 未达预期 |
| API-054 | 接受提醒后全员确认成功 | 200、direct_lock=false、unanimous=true | {"plan_id":"trip-ff4562a1-v1","user_id":"user-f60e841a0d92","direct_lock":false,"unanimous":true,"manual_revision":0,"acknowledged_warnings":true,"warnings":["待核实｜离线目录中没有 | 通过 |
| API-055 | 未交需求阻止普通生成 | HTTP409 preferences_pending | HTTP 409；preferences_pending | 通过 |
| API-056 | 明确忽略未交需求可生成 | force=true显式受理并完成 | run=completed；provider=b-deterministic | 通过 |
| API-057 | 互斥硬要求进入发起人协商 | 存在必须取舍的硬冲突时生成待决策事项 | run=failed；retry_count=2；missing_required_place | 未达预期 |
| API-058 | 硬冲突失败不发布假成功计划 | failed且无已发布计划 | run=failed；retry_count=2；missing_required_place | 通过 |
| API-059 | 离线固定安排违反出发时间时安全拒绝 | 不得发布9:30早于13:00的计划，失败后可重试 | run=failed；retry_count=2；outside_trip_window | 通过 |
| API-060 | 多城候选供数与节点城市 | 两城均有计划且地点城市与日城市一致 | {"id":"trip-cc3ac397-v1","trip_id":"trip-cc3ac397","version":1,"name":"按成员需求生成的行程 V1（balanced）","score":80,"estimated_cost_per_member":0.0,"pace":"balanced","summary":"依据 | 通过 |
| NEG-001 | 真实目录模糊地点触发协商 | waiting_for_organizer而非自动选择候选 | run=waiting_for_organizer；provider=b-deterministic | 通过 |
| NEG-002 | 发起人可读取具体候选及目录ID | 至少2个带目录ID候选 | [{"question":"「公园」匹配到多个候选地点，请确认本次安排哪一个？","options":["广东省广州市越秀区越秀公园景区〔目录ID:mct:6a021bdbf4e19eab4fa2a744〕","广州市黄花岗公园〔目录ID:mct:7ff1df569c410de869ae117a〕"],"id":"b649843e-e91 | 通过 |
| NEG-003 | 普通成员不能读取发起人协商问题 | HTTP403 organizer_required | HTTP 403；organizer_required | 通过 |
| NEG-004 | 发起人提交结论创建解读任务 | HTTP202 | run=pending；provider=b-deterministic | 通过 |
| NEG-005 | 真实provider解读任务完成 | completed | run=completed；provider=b-deterministic | 通过 |
| NEG-006 | 结论解读发布revision1 | interpreted、revision=1、有解读 | {"question":"「公园」匹配到多个候选地点，请确认本次安排哪一个？","options":["广东省广州市越秀区越秀公园景区〔目录ID:mct:6a021bdbf4e19eab4fa2a744〕","广州市黄花岗公园〔目录ID:mct:7ff1df569c410de869ae117a〕"],"id":"b649843e-e918 | 通过 |
| NEG-007 | 修改结论重新解读revision2 | interpreted、revision=2 | {"question":"「公园」匹配到多个候选地点，请确认本次安排哪一个？","options":["广东省广州市越秀区越秀公园景区〔目录ID:mct:6a021bdbf4e19eab4fa2a744〕","广州市黄花岗公园〔目录ID:mct:7ff1df569c410de869ae117a〕"],"id":"b649843e-e918 | 通过 |
| NEG-008 | 旧解读revision不能确认 | HTTP409 | HTTP 409；stale_decision | 通过 |
| NEG-009 | 确认已查看的最新解读 | 200且confirmed | {"question":"「公园」匹配到多个候选地点，请确认本次安排哪一个？","options":["广东省广州市越秀区越秀公园景区〔目录ID:mct:6a021bdbf4e19eab4fa2a744〕","广州市黄花岗公园〔目录ID:mct:7ff1df569c410de869ae117a〕"],"id":"b649843e-e918 | 通过 |
| NEG-010 | 确认解读不自动启动生成 | 无已发布计划、仍awaiting_decision | {"plan_http":404,"trip_status":"awaiting_decision"} | 通过 |
| NEG-011 | 明确继续生成后取舍真正用于V1 | 目录候选选择已确认，继续后V1 completed | run=failed；retry_count=2；missing_required_place | 未达预期 |

API-001至API-060的完整输入／实际结果在 `api-flow-results.json`，NEG-001至NEG-011在 `api-decision-results.json`，位于本机 `.cache/abcd-round1-20261117/`。主流程包含后端合同对照，不能把对照确认成功当作D页面确认通过。

## H5 页面检查

| 编号 | 场景 | 实际结果 | 状态 |
|---|---|---|---|
| UI01 | 发起人显示生成入口，普通成员不显示 | 发起人有生成入口；普通成员页面无生成按钮 | 通过 |
| UI02 | 实际房间按钮发起并发布V1 | 由房间实际按钮发布V1，返回9条待核实提醒 | 通过 |
| UI03 | 成员有反馈入口，无锁定和编辑入口 | 成员可反馈，无直接锁定和人工编辑入口 | 通过 |
| UI04 | 成员通过实际页面保存接受反馈 | 成员点击接受并提交；后端读回accept | 通过 |
| UI05 | 全员接受后的页面最终确认 | POST /confirm 409 warning_acknowledgement_required；trip=reviewing；页面未请求确认预览 | 未达预期 |
| UI06 | 发起人通过页面直接锁定 | POST /confirm 409；trip=reviewing | 未达预期 |
| UI07 | 按新版合同显式接受提醒的后端对照 | 正常API获取预览并接受提醒后确认成功；属于后端对照 | 通过 |
| UI08 | 确认后的发起人打开实际编辑页 | 后端对照确认后，发起人通过实际入口打开编辑页 | 通过 |
| UI09 | 普通成员直达编辑页被拒绝 | 显示“只有本次旅行的发起人可以手工编辑行程”；无编辑表单 | 通过 |
| UI10 | 实际编辑页保存，只增人工修订号 | 实际页面保存成功：AI版本仍V1，人工修订0→1 | 通过 |
| UI11 | 重新读取保留草稿，不写服务器 | 本页未保存名称保留；服务器人工修订仍为1 | 通过 |
| UI12 | 其他会话保存后，本页保留草稿并锁定覆盖 | 另一正常API写入后，页面保留脏草稿并禁用保存；非第二台物理设备 | 通过 |

UI01至UI08来自 `ui-summary.json`；UI09至UI12来自 `ui-recheck-summary.json`。UI09初次脚本等待文案不匹配，定向复测确认产品正确拒绝；保留原始执行记录。`ui-confirm-detail.json` 为同一确认失败的截图补充，不新增用例计数。

H5使用本轮生产构建、真实HTTP和三个隔离上下文。账号、旅行、需求由正常API准备；其他两人的接受反馈及后端对照通过API完成。未替代微信原生运行时或多台真机验收。
