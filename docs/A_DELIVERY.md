# A模块交付说明：数据服务与持久化

| 项目 | 内容 |
|---|---|
| 文档版本 | 1.3 |
| 更新日期 | 2026-11-17 |
| 交付分支 | `feat/live-planning`；目标集成分支 `integration/abcd` |
| 变更入口 | 本轮基于 B 的 `277e42e`；原始 A 交付见 [PR #2](https://github.com/ljllynn126/travel-council/pull/2) |
| 业务后端基线 | `integration/abcd` @ `277e42e` |
| 接口版本 | `PlanningDataRequest` / `PlanningDataBundle`：schema_version=1 |
| 数据库版本 | schema_migrations 1–5 |
| 接收对象 | B：规划服务；D：小程序前端；后端维护与集成人员 |
| 验证状态 | 后端回归及受控数据验收通过；真实模型、前端及多人业务联合验收待完成 |

## 1. 交付范围

本模块提供地点目录、地图数据适配、规划供数、数据证据与可靠存储能力，供规划服务和前端消费。

| 能力 | 交付内容 |
|---|---|
| 数据目录 | 官方景区快照、来源及校验记录、精修样本、筛选分页、稳定ID |
| 地图接入 | 高德关键词搜索、详情、周边检索、步行/驾车/公交地铁路线 |
| 规划供数 | 地点消歧、明确选择、日期营业判断、字段质量、交通分段、统一问题结果 |
| 数据维护 | 显式实体关联、字段独立核实日期、缓存、请求预算、单日营业复核 |
| 证据保存 | 按旅行/任务/请求冻结供数包，幂等重放及持久化读取 |
| 存储适配 | 原子事务、存储修订号、任务输入快照、旧库升级与一致性备份 |
| 对外接口 | 内部Python供数接口、已认证的只读HTTP目录接口 |

业务任务、反馈、版本、协商、确认和人工编辑沿用既有后端契约。该模块不承担语言模型生成、路线优化算法、预约交易或前端页面实现。接入顺序及B/D验收要求见 [A模块接入说明](A_INTEGRATION.md)。

## 2. 代码与数据清单

| 路径 | 职责 |
|---|---|
| backend/app/schemas/catalog.py | Poi、Evidence、日期规则、Route、方案与交通分段模型 |
| backend/app/schemas/planning_data.py | 请求、地点解析、路段结果、问题与供数包模型 |
| backend/app/services/planning_data_service.py | 统一供数、消歧、字段要求与任务绑定 |
| backend/app/services/amap_catalog.py | 供应商适配、超时、有限重试与错误脱敏 |
| backend/app/services/map_data_service.py | 查询/详情/路线缓存、精修字段保护和维护入口 |
| backend/app/services/opening_service.py | 指定日期的营业判断及保守原文解析 |
| backend/app/services/map_usage.py | 同库请求尝试账本、预算与请求间隔 |
| backend/app/services/catalog_service.py | 本地ValidationFacts适配，无外部请求 |
| backend/app/repositories/catalog_repository.py | 原子导入、规范ID读取、筛选及分页 |
| backend/app/repositories/planning_data_repository.py | 实体关联、采集缓存与不可变供数包 |
| backend/app/repositories/business_store.py | 业务聚合事务、修订号、输入快照与历史读取 |
| backend/app/repositories/migrations.py | 数据库版本1–5的事务升级 |
| backend/app/routers/catalog.py | 认证只读HTTP接口 |
| backend/data/catalog/official_mct.json.gz | 5347条官方目录快照 |
| backend/data/catalog/official_mct.manifest.json | 来源、采集时间、条数及SHA-256 |
| backend/data/catalog/region_names.json | 地名字符串匹配参考及资源来源 |
| backend/data/catalog/guangfo_seed.json | 7条逐场馆细化记录、3条交通样本及字段来源 |
| contracts/examples/planning-data-request.json | 请求示例，日期需按实际任务调整 |
| scripts/catalog.py、scripts/prepare_data.py | 数据导入、采集、供数、查询与维护CLI |
| scripts/check_a.py、scripts/check_planning_data.py | 目录和规划供数验收，默认离线独立库 |
| scripts/backup_db.py | SQLite一致性备份，包含已提交WAL |
| backend/tests/ | 数据、地图边界、存储、升级及既有业务回归 |

模型为接口定义的唯一来源。执行 `backend/.venv/bin/python scripts/prepare_data.py schema` 可生成当前供数JSON Schema；生成结果不重复入库。

## 3. 数据来源、覆盖与语义

### 3.1 随仓库交付的数据

| 数据 | 采集/核实日期 | 范围与限制 |
|---|---|---|
| [文化和旅游部目录](https://sjfw.mct.gov.cn/site/dataservice/base) | 2026-11-12 | 5349条原始记录去重为5347条；5A 359、4A 3646、3A 1342；3533条可匹配城市。未提供的地址、坐标、营业及价格保持未知 |
| 地名参考 | 参考文件为2025年数据整理副本 | 来自[dataxiv/data-district](https://github.com/dataxiv/data-district/tree/main/民政部/2025)，用于字符串匹配，不作为政府直接授权接口或实时行政区划证明 |
| 逐场馆细化样本 | 2026-11-12 | 来源逐项存于guangfo_seed.json；包括官网核实的常规周历、基础票价和交通锚点。游玩时长为项目建议 |

官方快照是采集日期对应的公开目录，不等于全国所有场所。未知城市的1814条记录不填造城市。样本中的免费仅指来源明确的基础服务，不包含收费特展、资格优惠或预约成功。

### 3.2 运行时地图数据

高德Web服务提供候选地点、GCJ-02坐标、地址、分类、可选营业原文/导航位置，以及交通预测。接入需要后端Key和对应权限。搜索有界、结果可能变化，不承诺全城穷尽或任意日期、方式均有结果。接口及账号配置见 [地图配置](A_MAP_SETUP.md)。

开发验收环境曾采集401条独立高德ID，并补全部分精修地点。个人SQLite、采集缓存及实体关联表不随Git分发；接收环境通过初始化及按需查询建立自己的数据库。离线初始化可重建官方目录加种子共5354条目录行和3条样本交通，不能将目录行数解释为完成跨来源去重的物理场所数。

### 3.3 字段约定

- 地点ID为稳定键；mct:、amap:及精修ID使用不同命名空间，provider_id保留供应商标识。名称不是主键。
- 城市去“市”后缀，顺德区使用项目标签“顺德”；本地佛山筛选不自动包含顺德。省份规范为简称。
- 坐标顺序为经度、纬度，必须同时标注坐标系；地图路径查询要求GCJ-02。
- 摘要耗时使用分钟，segments.duration_seconds使用秒；距离为米，费用为CNY人均。未知驾车成本不能由整车费用推成人均费用。
- null表示未知；0仅表示有依据的该项零值，不能用作未知价格占位。免费范围限对应基础门票或该路段费用；预测费用保留quality，不作为未来免费保证。营业窗口[]表示关闭，null或缺日期表示未知。
- observed_at是地点观察时间，details_observed_at是详情观察时间。ticket_checked_on和walking_checked_on分别约束票价及馆内步行证据。
- suggested_minutes为项目规划建议；地图路线quality=estimated，不标为实测或verified。

## 4. 内部规划供数契约

### 4.1 服务入口

```text
PlanningDataService(repository, client=None).prepare(request) -> PlanningDataBundle
PlanningDataService(repository, client=None).prepare_for_run(trip_id, run_id, request) -> PlanningDataBundle
```

`prepare`用于独立数据预览。正式规划使用`prepare_for_run`：先由业务服务创建任务及输入快照，再以同一repository、trip_id和run_id取证。请求中的城市与日期必须落在冻结旅行范围内。

外部请求应在worker中执行，不放入数据库写事务。供数服务返回数据，不发布计划版本或修改旅行业务状态。B的接线示例见 [接入说明第3节](A_INTEGRATION.md#3-b规划服务接入)。

### 4.2 请求模型

```json
{
  "schema_version": 1,
  "revision": 1,
  "visit_date": "2026-11-16",
  "allow_online": true,
  "max_requests": 12,
  "places": [
    {"key": "palace", "city": "北京", "query": "故宫博物院", "required_fields": ["coordinates", "opening", "ticket"]},
    {"key": "square", "city": "北京", "query": "天安门广场", "required_fields": ["coordinates"]}
  ],
  "legs": [
    {"from_key": "square", "to_key": "palace", "mode": "transit", "departure_time": "09:00"}
  ]
}
```

| 参数 | 约束 |
|---|---|
| schema_version / revision | 版本1；revision为1–100，显式重取证时递增 |
| visit_date | 默认游览日；地点可单独覆盖日期 |
| places | 1–10个，key唯一且符合字母/数字/下划线/中划线格式 |
| city / query | 城市必填，名称2–80字；支持已维护别名 |
| categories | 默认attraction/museum/park；餐饮、住宿、交通及other需按场景显式传入 |
| selected_poi_id | 已明确选择的目录ID；城市和类别必须匹配 |
| required_fields | 默认coordinates/opening；支持ticket、reference_cost、suggested_minutes、indoor_walking、accessibility、dietary、reservation |
| legs | 最多30条明确有向路段；端点引用不同key，相同条件不能重复 |
| mode | walking/driving/transit；rail返回unsupported |
| service_date / departure_time | 路段可覆盖日期；HH:mm仅支持公交查询。步行/驾车不支持指定未来出发时刻 |
| allow_online | 默认false，离线仅使用目录和有效路线缓存 |
| max_requests | 默认20、上限50；重试计数，同时受客户端和同库预算限制 |

required_fields应来自业务约束。删除必需字段以获得ready，不构成业务约束已满足的证明。

`selected_poi_id`只确定本地实体，不保证字段完整。在线模式下缺少GCJ-02坐标时，已有高德ID的记录按ID补详情；未关联高德的记录按名称查询。仅唯一的精确名称/已有别名、城市与类别一致，且已有省区和地址信息不冲突时自动补全；保留本地ID，记录高德关联及匹配依据。地址比较忽略括号内的地铁/步行导航提示，原文保留。同名多实体、地址冲突或仅模糊命中返回候选，不自动选第一项。详情身份与搜索结果不符时拒绝写入。离线模式不触发补全。

### 4.2.1 餐饮参考消费增量契约

Poi增加可空字段`reference_cost_cny`、`reference_cost_observed_at`、`reference_cost_source`，分别为CNY/人的参考消费、含时区的采集时间和Evidence来源。旧记录缺字段时默认null，JSON存储不需要新增数据库迁移。D的目录类型同步增加这些字段。

- 仅餐饮POI解析高德v3的`biz_ext.cost`或v5的`business.cost`；非正数、空值、非法值和非有限数均按未知处理。该值不写入`ticket_cny`。
- 规划供数视图只提供有来源且24小时内采集的餐饮参考消费，过期保持null；历史值保留在目录。新详情缺少价格时清除旧参考值，不使用新观察时间为旧价格续期。
- B的generate、repair及deterministic输入已改读独立字段；餐馆节点标为meal，参考金额标estimated，描述保留来源和查询时间。旧餐馆门票值不回退成参考消费，C事实适配也不将其当核实门票。
- 无价格或未选定餐馆时保留未知；参考消费不证明未来账单、预约、饮食或过敏要求得到满足。

搜索、周边和详情缓存键升级到v2，避免旧解析缓存遮蔽新增字段；原冻结任务证据不改写。同一任务重新取证仍须增加revision，已生成计划需重新生成或修订才会使用新数据。

### 4.3 返回模型

PlanningDataBundle包含schema_version、request_hash、request、created_at、status、places、legs、issues、external_requests和readiness_scope。任务绑定后增加bundle_id、trip_id、run_id。

| 包状态 | 语义 | 消费方动作 |
|---|---|---|
| ready | 本次显式必需数据齐备且无阻塞 | 进入规划与业务校验，保留质量及非阻塞提示 |
| needs_clarification | 地点存在歧义 | 显示候选并保存明确选择 |
| needs_data | 地点已选择但有必需字段缺失、关闭或交通不可用等阻塞 | 区分缺证据与冲突；可按接入规则试生成待核实草案，或补证/调整条件 |
| unavailable | 无可靠选定地点，或整体不可用 | 补充名称/地址、调整来源或按错误类型重试 |

地点结果状态为resolved/ambiguous/not_found/unavailable，包含最多8个候选、选定Poi、匹配依据、日期营业及field_quality。not_found仅表示本次有界检索无可靠匹配。

路段状态为available/unavailable/unresolved/unsupported。unavailable表示无法提供可用结果，不代表已确认不可达；缺交通耗时返回route_duration_missing并阻塞，空路线返回no_route并限定为该次查询条件。Route摘要保持供应商首个方案；alternatives最多5个，包含分段、总步行、可计算的最长连续步行及公交线路/站点。一个公交段内多条线路为可替代线路，不是依次换乘顺序；缺失时长保持null。

issues包含code、message、place_key、leg_index、field、blocking、retryable。blocking表示当前供数完整性，不直接决定待核实草案或最终确认的业务权限；调用方按类型处理问题，不将局部成功转为整体成功。常见问题类型包括missing_key、invalid_selection、no_reliable_match、missing_field、place_closed、no_route、network_error、permission_denied、quota_exceeded、project_budget、request_budget、route_duration_missing及offline_route_missing。

问题类型、blocking/retryable、费用及草案处理要求以[接入说明第3.3–3.5节](A_INTEGRATION.md#33-费用字段契约)为准。已知费用可单独求小计，但未知项目必须保留，不能据此证明整趟未超预算。费用、营业和交通状态不能互相替代；服务错误不能推导闭馆或全局不可达。A不返回整趟费用合计或业务草案/最终确认状态，B/C需按实际排程及费用范围完成聚合与流转。

### 4.4 幂等与证据边界

新规划视图中，核实日期无效的门票值归一化为null；目录中保留历史原值。已有供数包保持不可变，消费时仍须检查字段质量及问题。

供数包以(trip_id, run_id, request_hash)唯一，哈希覆盖规范化完整请求。相同请求重放返回原包；目录更新或首次结果不完整都不会覆盖已有证据。需要重取证时显式增加revision，并比较来源和时间。

external_requests记录首次取证的历史尝试数，重放时保持原值。新增调用应通过调用前后计数差或用量账本判断。并发保存采用首写结果；采集阶段不保证分布式网络调用恰好一次。

## 5. 数据质量与时效策略

### 5.1 地点匹配

仅唯一精确名称或已维护别名、且带坐标的实体可自动选定。部分匹配和未核对的跨来源同名保持候选。人工复核后可建立alias_id到canonical_id关联，保存说明、来源和时间，拒绝循环及地区冲突。已有关联冲突在详情请求和写入前拒绝，原地点保持不变。

### 5.2 营业规则

优先级为具体日期复核、有效维护周历/日期例外、近期供应商原文可无歧义解析的常规规则、unknown。

日期复核只覆盖单日；证据要求30天内核实，目标日距核实日不超过30天。维护周历遵循自身有效期。供应商原文要求详情观察日距当前不超过1个日历日，目标在未来30天内；假日、公告、分区域/延时等不明确表达返回unknown。

普通搜索不为营业原文续期。新详情缺营业字段时清空旧供应商原文；不改写人工维护周历。last_entry单独保留，不能用闭馆时间替代停止入场限制。

### 5.3 路径与缓存

| 数据 | 策略 |
|---|---|
| 搜索 | 非空缓存1小时，空结果5分钟；统一供数默认只取1页、最多25候选 |
| 维护搜索 | 每关键词最多8页/200条，不自动穷尽全城 |
| 详情 | 按查询键缓存24小时，营业证据独立检查观察日期 |
| 路线 | 1小时内、方向/方式/服务日期/时间及实际起终点导航坐标一致时复用 |
| 周边 | 半径1–5000米，一页最多25条，缓存1小时；距离为直线距离，非步行路径 |

路线优先使用供应商出口/入口导航位置，否则使用地点中心；导航点不证明游客入口、预约资格或无障碍可达性。入口/出口变化会使旧路线缓存失效。步行/驾车为查询时路网估算；公交可传日期/时间，但服务范围与返回由供应商决定。

最长连续步行仅对已知交通分段计算，不包含缺失的馆内走动、排队或安检。地图交通不能证明实际入场或未来必达。

### 5.4 请求控制

HTTP超时10秒、连接超时5秒；可重试短暂失败最多尝试2次，权限和配额拒绝不盲目重试。统一供数阶段间检查75秒时间预算，不承诺严格75秒响应上限。

同一SQLite中的默认预算为搜索每日100/月1000，LBS每日200/月5000，间隔0.55秒且不得低于0.5秒。单客户端默认最多50次尝试，重试计入预算。跨电脑、独立库及其他项目不共享此账本；它是项目尝试计数，不是供应商账单或账号费用封顶。配置见 [地图配置](A_MAP_SETUP.md)。

## 6. HTTP目录接口

所有接口沿用Bearer Token认证；不提供公共在线采集或供数包写接口。

| 方法与路径 | 返回 |
|---|---|
| GET /api/catalog/pois | Poi[]；支持city/province/category/keyword及limit/offset |
| GET /api/catalog/pois/{poi_id} | 单地点；关联旧ID返回规范实体；不存在404 |
| GET /api/catalog/resolve | PlaceResolution；city/keyword必填，category可选；仅查本地目录 |
| GET /api/catalog/pois/{poi_id}/visit | 指定date的OpeningAssessment；known/closed/unknown |
| GET /api/catalog/routes | 指定from_poi_id/to_poi_id及可选mode的Route[] |
| GET /api/catalog/coverage | 目录数量、地区/坐标覆盖及地图配置状态，不含Key |

以上接口不触发高德请求。路线列表可包含过期观察，使用前必须检查时效；规划服务取当前路线应使用统一供数或MapDataService。完整参数及前端约定见 [接入说明](A_INTEGRATION.md)和[API文档](API.md)。

## 7. 存储、升级与维护

| 版本 | 结构变化 |
|---|---|
| 1 | catalog_pois、catalog_routes；业务聚合增加存储revision |
| 2 | planning_input_snapshots，任务及请求唯一约束 |
| 3 | 省份/类别检索列和索引 |
| 4 | 省份标签规范化，JSON与索引同步 |
| 5 | poi_aliases、acquisition_cache、map_usage、map_rate_slot、planning_data_bundles |

BusinessStore保留完整计划版本、反馈、决策/结论、任务、确认及人工历史。新任务和输入快照在同一事务提交；旧任务无历史快照时不伪造回填。storage_revision、AI version与manual_revision分别管理，可选expected_revision冲突抛出StorageConflictError。写事务内禁止嵌套开启其他写事务。

升级元数据及待升级项在同一事务处理，失败整体回滚。升级前用scripts/backup_db.py创建SQLite一致快照；恢复时停止服务、保留故障库，并使用兼容代码读取已检查备份。旧后端写入语句可能不兼容新增revision列，旧分支测试应使用独立数据库。

维护入口：

```bash
backend/.venv/bin/python scripts/catalog.py coverage
backend/.venv/bin/python scripts/catalog.py sync-official
backend/.venv/bin/python scripts/prepare_data.py usage
backend/.venv/bin/python scripts/backup_db.py
```

review-opening只录入未来30天内的指定日期；link只用于已核实实体关系。普通JSON整条导入会替换同ID数据，应先比较和备份；官方同步采用保留补全字段模式。来源URL、日期及说明必须与实际核实内容一致。

## 8. 验证与已知限制

2026-11-17在277e42e基线上完成285项后端回归（新增38项）、目录离线6项、供数离线4项及前端类型检查。真实高德最终复测6次请求成功，包含本地ID补全、步行和餐馆参考消费；重复查询命中缓存。历史记录、失败过程与本轮验证范围见 [测试报告](A_TEST_REPORT.md)。

| 限制 | 集成要求 |
|---|---|
| 默认facts_provider读取本地目录，不自动读取冻结供数包 | 需要同包校验时，增加带run上下文的事实适配；禁止用全局变量跨任务传包 |
| Plan尚无明确交通方案字段，默认严格校验只接唯一且verified交通 | 约定选中方案及estimated使用政策；不得静默升级质量 |
| PlaceFacts/LegFacts不能完整表达停止入场、连续步行及预约状态 | 排程和展示保留这些约束；新增校验字段需同步契约和测试 |
| 铁路时刻/余票、天气、预约库存、饮食/过敏及无障碍缺独立可靠来源 | 必需时返回数据阻塞或进入业务协商，不由模型补造事实 |
| 当前任务调度按单worker运行 | 不将SQLite跨连接测试解释为多实例生产支持 |
| 真实模型、前端/真机及多人闭环未联合验收 | 按[A接入说明](A_INTEGRATION.md)完成接入与验收记录 |
