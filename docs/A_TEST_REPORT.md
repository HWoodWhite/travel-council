# A模块验证报告

| 项目 | 记录 |
|---|---|
| 验证日期 | 本轮2026-11-17，Asia/Hong_Kong；历史记录保留于后文 |
| 验证实现 | feat/live-planning，基于integration/abcd @ 277e42e；本地ID在线补全及独立餐饮参考消费契约 |
| 环境 | macOS、Python3.12、tzdata 2026.6；另在独立进程禁用系统时区数据库验证回退 |
| 范围 | 本地ID补全、消歧、交通、餐馆消费解析、B生成/修复兼容、C费用事实隔离、既有后端回归及前端类型 |
| 结果 | 后端285 passed，1 warning；本轮新增38项；目录离线6项、供数离线4项通过；前端type-check通过；真实高德最终复测6次请求成功 |
| 未覆盖 | 本轮修改后的真实DeepSeek整链、微信真机、多人并发及多实例部署；其他成员先前测试不计为本轮复测 |

## 本轮增量验证（2026-11-17）

基线B的277e42e已通过GitHub Desktop获取。本轮运行`backend/.venv/bin/python -m pytest backend/tests -q`，285项通过；依赖弃用提示仍为Starlette TestClient/httpx。`npm run type-check`通过。离线目录6项、任务供数4项使用独立.cache数据库通过，外部请求均为0。

新增回归位于`backend/tests/test_a_online_completion.py`，覆盖38项：

- 传入本地ID和不传ID两种路径，补全两个地点后查询交通，保持本地ID与有效免费门票；重复请求命中缓存。
- 同名多实体返回候选，显式选择后继续；跨城市、区县、地址或名称冲突不自动关联；详情身份变化不写入本地记录。
- 地址中的导航提示可兼容，其他地址差异保持保守；离线模式不会联网补全。
- v3/v5人均消费解析；空值、数组、零、负值、布尔值、NaN/Infinity及非法字符串不会成为有效报价。
- 餐馆候选同样检查参考价格来源及24小时时效；新详情缺价格不错误延长旧价格有效期。
- B生成与repair读取独立消费字段，旧餐馆门票不回退成参考消费；更新或失效参考价会替换原描述中的参考说明；C不把餐馆门票误判为核实费用。
- 同一请求内搜索后补详情，采用新详情中的参考消费，不因详情采集时间晚于解析开始时间而误判为未来数据。

既有`test_required_place_drafts`的单项在线回归将非目标地点设为已有坐标，保持该用例只测试缺失必去地点的查询/回退；本地ID缺坐标的行为由新增用例直接覆盖。

2026-11-17 22:14（Asia/Hong_Kong）在独立测试库使用真实高德Key，输入为种子中的`gz-gd-museum`、`gz-library`，均显式传本地ID且初始无坐标；visit_date为查询当日，必需字段仅coordinates，路段为两地点间walking，单包max_requests=8，客户端总上限12次。

| 检查 | 实际观测 | 边界 |
|---|---|---|
| 本地ID在线补全与交通 | 2次搜索＋2次详情＋1次步行，共5次；两地点均补得坐标，ID保持不变；步行约4分钟 | 地图估算；ready只表示本次坐标及路段要求满足，仍有营业/入口/其他缺失提示 |
| 同条件再次请求 | 新增请求0次，路线缓存命中 | 同任务冻结重放另由既有回归覆盖；缓存命中不代表未接入高德 |
| 广州餐馆候选 | 1次搜索；返回8个候选，8个均有独立参考人均、采集时间和来源；ticket_cny均为null | 城市有界候选，不代表已选餐馆、就近最优、预约成功或确定账单 |
| 项目请求记录 | search/provider_ok 5次、lbs/provider_ok 1次 | 仅本轮独立库统计，不是高德账户账单 |

前置尝试曾出现网络失败；联网复测还暴露了本地地址与高德括号导航描述不兼容的问题，修正后以新独立库得到上述结果，并增加回归。原始报告及数据库仅保存在执行机器.cache目录，不上传密钥、缓存和个人业务库。本轮未配置DeepSeek Key，没有声称真实模型或微信端已验收。

复现时在独立库导入`backend/data/catalog/guangfo_seed.json`，按上述ID、日期与字段构造PlanningDataRequest，通过`PlanningDataService.prepare`或`scripts/prepare_data.py prepare --online`执行；第二次使用相同请求。餐馆请求使用query="餐厅"、categories=["meal"]、required_fields=[]。请求字段及CLI参数见[A_DELIVERY](A_DELIVERY.md)；不要用旧冻结任务包验证新采集逻辑。

以下第1–4节保留原始A交付的历史范围和结果，不能替代本轮条件或推定新增联合验收已完成。

## 1. 离线回归

```bash
backend/.venv/bin/python -m pytest backend/tests -q --junitxml=.cache/backend-test-results.xml
backend/.venv/bin/python scripts/check_a.py
backend/.venv/bin/python scripts/check_planning_data.py
```

pytest使用内存或临时库，CLI验收默认独立.cache数据库；不依赖地图Key。依赖提示为Starlette TestClient/httpx弃用提示，不是用例失败。

| 范围 | 检查内容 |
|---|---|
| 既有业务兼容 | 登录、旅行、需求、反馈、版本、确认、人工编辑及权限/校验回归 |
| 跨平台时区 | PYTHONTZPATH为空时仅依赖tzdata加载Asia/Shanghai，并调用事实适配；无实际Windows主机联调结论 |
| 官方目录 | 5347条快照、SHA、完整导入、重复导入、筛选分页、地名/省份规范及重连 |
| 数据模型 | 时间窗口、坐标系、负值/NaN、重复键、null与零值语义 |
| 存储 | 原子回滚、输入冻结、任务幂等、旧库升级1–5、DDL故障回滚、修订冲突及嵌套写保护 |
| 地图适配 | 分页、超时/权限/配额、有限重试、错误脱敏、缺字段、交通方案/分段及单位转换 |
| 规划供数 | 消歧、显式选择、字段要求、未知营业/关闭、缺耗时/空路线/网络错误、任务范围与证据重放 |
| 费用 | 有效0元、已知收费、未知、过期0元；必需/可选字段的blocking；未知路段费用不补0 |
| 数据一致性 | 营业原文不错误续期、导航坐标变化使缓存失效、关联冲突不覆盖原地点 |
| 用量与维护 | 双连接预算、跨月、请求间隔、重试计数、一致备份及WAL |
| HTTP | 认证、分页、404/422、只读边界及日期判断 |

模拟供应商响应验证适配边界，不作为账号在全国或任意日期具备相同能力的证明。

## 2. 关键回归用例

| 场景 | 对应测试 | 预期 |
|---|---|---|
| 无系统IANA数据库 | test_backend_facts_work_without_system_timezone_database | tzdata加载Asia/Shanghai为UTC+8，事实适配正常 |
| 票价0/null/过期 | test_planning_price_zero_unknown_and_expired_are_distinct | 仅有效核实金额可用；过期规划视图为null，目录历史不变 |
| 未知营业与闭馆 | test_opening_unknown_and_closed_have_distinct_blocking_rules | 未知按required_fields阻塞；闭馆始终阻塞 |
| 缺耗时、无路线、网络失败 | test_transport_missing_duration_no_result_and_network_failure_are_distinct | 三种code分开，均不宣称全局不可达 |
| 新详情未返回营业原文 | test_new_detail_without_hours_does_not_renew_old_opening | 旧供应商原文清空，人工票价/周历保留 |
| 地点导航入口变化 | test_route_cache_is_invalidated_when_navigation_point_changes | 离线不命中旧缓存，在线重查新坐标 |
| 高德ID已关联其他实体 | test_enrichment_rejects_conflicting_reviewed_link_before_writing | 联网/写入前拒绝，原地点不变 |
| 城市验收发生503重试 | test_city_check_budget_includes_transient_retry_attempts | 重试耗尽批次上限即停止，报告未完成 |
| 任务证据重放及重连 | test_run_bundle_is_scoped_idempotent_and_immutable | 同请求返回原包，其他旅行不能读取该绑定 |
| 规划provider调用数据服务 | test_c_task_context_can_bind_a_evidence_and_publish_mock_plan | 数据绑定业务run，测试计划由业务层校验发布 |

最后一项使用测试规划器，未调用真实语言模型。完整用例位于backend/tests。

Windows兼容性采用缺少系统数据库的独立进程验证：PYTHONTZPATH=""，确认TZPATH为空、tzdata可加载UTC+8，并执行CatalogService.facts_for_plan。另以PYTHONTZPATH为空运行全套后端回归，124项通过；目录离线6项、供数离线4项通过，无高德请求。该验证覆盖时区依赖回退，未替代Windows原机联调；接收环境仍应在实际解释器中安装requirements并复测校验服务。

## 3. 真实地图观测

受控验收使用独立数据库，原始输出在验收执行环境的.cache生成，不包含Key。2026-11-13供数验收共11次尝试：7次搜索类成功、3次路线成功、1次网络失败；失败后有限重试成功。7项合同/持久化检查通过。

| 输入条件 | 当次结果 | 数据限制 |
|---|---|---|
| 北京故宫博物院，2026-11-16，要求坐标/营业/票价 | resolved；有坐标和详情，整体needs_data | 原文含假日例外，日期营业与门票未核实 |
| 天安门广场，同日 | resolved；常规窗口05:00–20:30 | provider_reported，不证明预约或临时管制状态 |
| 广场→故宫，步行 | 20分钟、1474米；总/连续步行20分钟 | 地图估算，导航入口可用性未核实 |
| 同方向驾车 | 16分钟、2647米；费用及步行为null | 查询时估算，未来路况未知 |
| 同方向公交，2026-11-16 09:00 | 27分钟、2元；步行共17分钟、最长连续10分钟 | 2路/82路为可替代线路；不含全部安检及馆内走动 |
| 广州“长隆” | needs_clarification，多候选 | 未自动选择第一项 |
| 虚构长名称 | not_found | 无可靠匹配，不证明绝对不存在 |
| 已选地点500米餐饮 | 4条半径内候选，直线距离 | 非穷尽，饮食/过敏、余位及无障碍未知 |
| 同任务/同请求重放 | 相同bundle_id，新增请求0 | 返回原证据，不覆盖历史 |
| 关闭再连接SQLite | 原供数包一致可读 | 持久化验证，不代表分布式调度 |

2026-11-12另执行三地六类采集：每关键词1页，18次请求，取得401条独立高德ID；五个场馆详情及五条路线成功，含跨城公交。早期观测中省博→图书馆公交曾请求失败或无方案；11月13日初轮4次路线请求中2次成功、2次失败。上述失败与后续成功分别记录，不能以有限成功样本推导全范围可用。

复现命令：

```bash
backend/.venv/bin/python scripts/check_planning_data.py --online
```

执行需要后端Key，最多18次尝试。完整输入输出保存在各自.cache/a-planning-report.json。时长、票价和候选随服务数据变化，验收应判断语义、失败处理和证据，不要求固定数字一致。

## 4. 接收结论

本报告支持数据/存储模块在所列条件下的交付。接收方需记录使用提交、环境、检查结果及未解决问题。真实模型、前端和多人联合验收按[A_INTEGRATION](A_INTEGRATION.md)执行；默认事实校验读取目录而非冻结供数包、交通估算策略及额外校验字段仍属于集成事项。

接入说明1.2补充三种规划模式、费用小计与待核实草案规则，仅为集成要求。本报告的124项回归不包含B装配、deterministic/DeepSeek联合流程、草案业务字段、完整费用聚合及最终确认新策略的验收；这些项目须在对应实现接入后分别记录结果。
