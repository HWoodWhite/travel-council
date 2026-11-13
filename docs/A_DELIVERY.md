# A 部分交付说明：真实数据、规划供数与持久化

| 项目 | 说明 |
|---|---|
| 交付日期 | 2026-11-13，Asia/Hong_Kong |
| 开发分支 | `feat/a-data-storage` |
| 依赖基线 | E 的用户/旅行/需求实现，以及 C 的业务后端提交 `8f1e804`（PR #1） |
| 数据库版本 | `schema_migrations` 1–5，自动逐版本升级 |
| 供数契约 | `PlanningDataRequest` / `PlanningDataBundle`，`schema_version=1` |
| 本机验收 | 后端 109 项通过；官方目录离线检查 6 项；统一供数离线检查 4 项、真实联网检查 7 项通过 |
| 阅读对象 | A 维护数据和存储；B 接规划器；C 审核业务接线和事实校验；D 接页面与只读接口 |

## 1. 交付结论与责任范围

A已实现数据获取、规范化、查询、规划供数、任务证据保存、业务持久化适配、升级和备份，并通过下文列出的本机验收。库外搜索、歧义选择、日期营业判断、交通分段、错误、缓存和预算均有可运行入口；真实模型及全组业务集成仍待接收成员共同验证。

这项完成结论对应 A 的开发范围。**它不表示任意地点的所有事实都存在，也不表示真实 AI、小程序和多人流程已经由全组联调完成。** 能可靠获得的字段给值、来源和日期；不能可靠获得的字段返回未知或阻塞项。需要这些字段的规划不能被标成数据齐全。B 负责自然语言理解及生成/修订，C 负责权限、状态与校验规则，D 负责界面；A 没有代替这些成员发布业务结果。

E/C 已有的功能保留原归属：用户、旅行、需求、反馈/版本/确认等业务规则不是 A 新开发的功能。A 在它们之上补充可靠存储、升级、输入冻结及数据查询。

本地验收、分支发布和PR合并分别确认。远端状态以GitHub页面为准；已发布A分支后的后续提交使用Push origin更新同一PR。

## 2. 交付物及入口

路径均相对仓库根目录；不要在旧的 `mock_repository.py` 或 `store.py` 中新增功能。

| 文件/目录 | 职责 |
|---|---|
| `backend/app/schemas/catalog.py` | Poi、来源、日期规则、交通摘要/候选/分段、坐标与单位约束 |
| `backend/app/schemas/planning_data.py` | A→B 统一供数的请求、结果和问题模型 |
| `backend/app/services/planning_data_service.py` | 地点消歧、按要求补数据、路线收集、结果状态及任务绑定 |
| `backend/app/services/amap_catalog.py` | 高德 v3 搜索/周边/路线，v5 详情适配；超时、错误、重试、脱敏 |
| `backend/app/services/map_data_service.py` | 导入、精修字段保护、详情补全、缓存、周边、小规模路段查询 |
| `backend/app/services/opening_service.py` | 按日期判断营业状态，保留假日、临时公告及复杂原文的不确定性 |
| `backend/app/services/map_usage.py` | 同一项目数据库内的调用尝试记录、每日/月预算及请求间隔 |
| `backend/app/services/catalog_service.py` | A→C 的本地 `ValidationFacts` 适配，不联网 |
| `backend/app/repositories/catalog_repository.py` | 地点/路线的原子导入与分页查询 |
| `backend/app/repositories/planning_data_repository.py` | 显式实体关联、采集缓存及不可变任务证据 |
| `backend/app/repositories/business_store.py` | C 业务聚合、事务、修订号、历史版本及输入快照 |
| `backend/app/repositories/migrations.py` | 版本 1–5，兼容旧库并在失败时回滚 |
| `backend/app/routers/catalog.py` | 已认证的只读目录、消歧及日期营业 HTTP 查询 |
| `backend/data/catalog/` | 5347 条官方目录、资源清单和 7 条精修种子/3 条交通样本 |
| `scripts/catalog.py` | 导入、目录查询、官方同步、地图采集/补全/路线维护 |
| `scripts/prepare_data.py` | 统一供数、用量查询、实体关联、单日营业复核、周边查询 |
| `scripts/check_a.py` | 官方快照、导入幂等和重连验收，可选择真实城市采集 |
| `scripts/check_planning_data.py` | 独立库的 A/C 任务绑定及真实供数验收，联网须显式启用 |
| `scripts/backup_db.py` | SQLite 一致性备份，包含已提交 WAL，不覆盖已有文件 |
| `contracts/examples/planning-data-request.json` | 可直接运行的请求样例，运行时应修改日期 |
| `backend/tests/` | 离线回归、故障、升级、存储和 A/B/C 接口集成测试 |

## 3. 数据从哪里来、覆盖多少

### 3.1 官方目录与地图数据分工

文化和旅游部公开目录提供景区名称、等级及地区标签。实际取得 5349 条原始记录，去重为 **5347 条**：5A 359、4A 3646、3A 1342；其中 3533 条可从原文匹配城市。快照及资源 URL、抓取时间、SHA-256 随代码交付。目录没有的街道、坐标、营业或门票保持未知。它不是全国所有场所的完整库，目录等级也可能随时间变化。官方入口为[文化和旅游部数据服务](https://sjfw.mct.gov.cn/site/dataservice/base)，本快照采集于2026-11-12；解析公开页面及其引用的数据脚本，不执行远程JavaScript。

高德用于按城市/名称获取当前候选、地址、GCJ-02 坐标、分类、可选营业原文/导航坐标及交通预测。调用需要本机 Key。已进行广州/佛山/顺德六类受控采集，取得 401 条独立供应商 ID；动态搜索也支持库外城市和地点。搜索有结果上限，不能据此声称全城采全。[高德搜索说明](https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch)。

逐场馆官网等可靠公开页面用于维护基本票价、开放周历和停止入场等事实。种子只有 7 个地点，用来演示字段维护，并非生产查询的唯一来源；来源逐字段保存在 `backend/data/catalog/guangfo_seed.json` 的 sources 中，包括[广东省博物馆](https://www.gdmuseum.org.cn/col88/index)、[广州图书馆](https://www.gzlib.org.cn/opentime/index.jhtml)、[陈家祠](https://www.gzcjc.com.cn/)、[祖庙博物馆参观信息](https://www.prdculture.org.cn/ygawlzxw/bwgk/202406/cb17525b38e14e35a978608ec7428b4e.shtml)和[清晖园票务/交通](https://www.sdqinghuiyuan.cn/list/foldId/24/tid/26.html)。种子核实日为2026-11-12；0元仅指已注明的基础参观/公共服务，不能代表特展、预约或全部消费免费。

补充来源与信任范围：`region_names.json`是[dataxiv/data-district的2025年民政数据整理副本](https://github.com/dataxiv/data-district/tree/main/民政部/2025)，保留原资源SHA，用于地名字符串匹配；不是本项目直接取得的政府全量行政区划，不能证明坐标或实时区划。1814条无法确定城市的官方目录仍保留null。

此前参考了[TravelPal](https://github.com/xiaojiune/TravelPal)、[trip_agent](https://github.com/Yangjon1/trip_agent)、[TripCheck](https://github.com/lalityadavv22/TripCheck)的公开资料：地点/交通由地图或开放地理服务提供，再交规划器使用。本项目没有运行验收或复制这些项目，其功能宣传不作为本项目事实来源。国家文物局查询页含验证码，广东博物馆目录附件曾下载失败，均没有将其全部条目计入导入数量。

### 3.2 本机库与可复现库的区别

本机开发库截至本次升级：**5755 条目录行、406 条带坐标行、8 条路线缓存、7 条已复核实体关联**。包含跨来源重复条目，不是 5755 个已消歧的物理场所。原有旅行业务状态在本次数据维护前后比对一致。

其他成员只拉代码不会得到本机 SQLite、Key 或这 401 条本机地图采集记录。离线运行 `check_a.py` 可重建官方目录加种子，共 5354 条目录、3 条样本交通；需要地图坐标时配置自己的 Key 后按需查询。不要把包含成员需求的整库发到群里作为数据包。

### 3.3 标识、单位与未知值

- `mct:…`、`amap:…` 和精修 ID 是来源命名空间；供应商 ID 另存在 `provider_id`。不以名称作为主键。
- 城市去掉“市”，顺德区使用项目的“顺德”标签；“佛山”的本地筛选不自动包含“顺德”。省份采用规范简称。
- 坐标顺序为经度、纬度；提供坐标必须同时提供坐标系。地图路线要求 GCJ-02。
- 地点/路线耗时使用分钟；`segments.duration_seconds` 使用秒；距离使用米；费用使用 CNY 人均。驾车整车费用不能直接当人均费用。
- `null` 为未知，0 必须有明确含义。营业窗口 `[]` 为关闭，`null` 或缺少日期为未知。
- `observed_at` 是地点搜索时间，`details_observed_at` 是详情时间；搜索刷新不会给旧营业原文续期。门票/馆内步行各有独立核实日期。
- `suggested_minutes` 是项目建议，不能标为官方事实；地图交通始终标为 `estimated`。

接口模型以 `backend/app/schemas/planning_data.py` 和 `catalog.py` 为准。需要JSON Schema时执行 `backend/.venv/bin/python scripts/prepare_data.py schema`，它从当前模型生成、不联网且不打开数据库。生成文件不再重复提交，避免模型修改后静态副本过期。真实返回的核心字段与失败摘要见 [测试报告](A_TEST_REPORT.md)，完整在线结果由验收脚本在各自.cache生成。

## 4. B 的统一供数接口

### 4.1 调用顺序

1. C 创建合法规划任务并冻结原始旅行、正式需求、上一版计划、反馈及协商。
2. B 在 `generate(context)` 或 `repair(context, …)` 中，从冻结的 `context` 提取所需城市、日期、地点和明确路段。
3. B 调用 `PlanningDataService(repository).prepare_for_run(context.trip.id, context.run_id, request)`。
4. A 返回并保存供数包；B 依据状态询问、补充、更换安排或生成计划。
5. 计划节点填入实际选定的 `poi_id`。C 继续决定校验与发布，D 展示业务结果。

外部请求在 worker 中执行，**不要放进 `BusinessStore.transaction` 或 SQLite 写事务**。真实 LLM 的实现、提示词和优化算法由 B 提供。

### 4.2 请求定义

```json
{
  "schema_version": 1,
  "revision": 1,
  "visit_date": "2026-11-16",
  "allow_online": true,
  "max_requests": 12,
  "places": [
    {"key": "palace", "city": "北京", "query": "故宫博物院",
     "required_fields": ["coordinates", "opening", "ticket"]},
    {"key": "square", "city": "北京", "query": "天安门广场",
     "required_fields": ["coordinates"]}
  ],
  "legs": [
    {"from_key": "square", "to_key": "palace", "mode": "transit", "departure_time": "09:00"}
  ]
}
```

| 参数 | 约定 |
|---|---|
| `visit_date` | 默认游览日；任务绑定时必须在冻结旅行范围内 |
| `places` | 1–10 个；每个 `key` 唯一、1–40 位字母/数字/下划线/中划线 |
| `city/query` | 城市必填；名称 2–80 字，支持已维护别名 |
| `categories` | 默认 attraction/museum/park；餐厅、酒店、交通、图书馆等按实际类别显式指定 |
| `selected_poi_id` | 用户或维护人员已确认的候选 ID；必须存在且城市/类别相符，不能由模型任意选第一个 |
| 单地点 `visit_date` | 可覆盖默认游览日，仍须在冻结旅行日期内 |
| `required_fields` | 默认 coordinates/opening；可加 ticket、suggested_minutes、indoor_walking、accessibility、dietary、reservation |
| `legs` | 至多 30 条明确有向路段；起终点必须引用不同 `key`；相同条件不得重复 |
| `mode` | walking/driving/transit；rail 会返回 unsupported，不假装提供车次和余票 |
| `service_date/departure_time` | 默认日期来自请求；HH:mm 仅支持公交查询。步行/驾车指定时间会明确失败 |
| `allow_online` | 默认 false；离线只用本地目录及有效缓存 |
| `max_requests` | 默认 20、上限 50；**重试也计数**，还受客户端累计预算及数据库每日/月预算约束 |
| `revision` | 默认 1；显式重新取证/修改选择时递增。相同任务、相同请求返回原包 |

“字段必需”由真实业务需要决定；不能为了得到 ready 删掉用户的硬约束。即便只要求坐标得到 ready，也不代表门票、营业、预约等已经核实。

### 4.3 返回与处理

| 包状态 | 含义 | B 的处理 |
|---|---|---|
| `ready` | 本次显式必需字段齐备且无阻塞 | 可用于下一步规划；仍要遵守 quality、issues 和 C 校验 |
| `needs_clarification` | 地点有歧义 | 展示可区分的名称、地址、类别，让用户明确选择 |
| `needs_data` | 有选定地点，但必需字段缺失、地点关闭或交通不可用等 | 补可靠数据、改变日期/路线或与成员协商 |
| `unavailable` | 没有可靠选定地点，或缺 Key 等整体不可用 | 请求补充信息、离线使用已有数据或稍后重试 |

`places` 包含逐地点的 `resolved/ambiguous/not_found/unavailable`、最多 8 个候选、`selected`、匹配依据、日期营业判断及逐字段质量。`not_found` 只表示本次有界检索无可靠匹配，不证明场所不存在。

`legs` 返回逐段的 `available/unavailable/unresolved/unsupported`。有路线时，旧字段仍是供应商首个方案摘要；`alternatives` 最多保留前 5 个方案，含分段、公交线路/站点、原始首末班字符串、总步行及可算出的最长连续步行。一个公交段的多条线路是可替代线路，不是依次换乘列表。无法确定的步行量为 null。

`issues` 每项包含 `code/message/place_key/leg_index/field/blocking/retryable`。应保留问题归属，不要把局部失败显示成全部成功。`external_requests` 为该包首次采集时的请求尝试数；重放包时这个历史数字保持原值，是否新增调用看调用前后的计数或用量账。

### 4.4 B 接入示例

```python
from app.repositories import sqlite_repository
from app.schemas.planning_data import PlanningDataRequest
from app.services.planning_data_service import PlanningDataService

# 在 PlanningProvider.generate/repair 内，request_payload 由冻结需求构建。
def load_data(context, request_payload):
    if not context.run_id:
        raise ValueError("缺少任务ID，请使用C的规划任务入口")
    data_port = PlanningDataService(sqlite_repository)  # 每次任务建立客户端，共享数据库预算和缓存。
    request = PlanningDataRequest.model_validate(request_payload)
    bundle = data_port.prepare_for_run(context.trip.id, context.run_id, request)
    return bundle  # 先处理状态/阻塞项，再把公开必要事实交给模型。
```

只做独立数据预览时可调用 `prepare(request)`；它不绑定任务。正式规划使用 `prepare_for_run`。不得把所有成员的私密原始需求或整个输入快照返回前端。

C 的 `DecisionQuestion` 当前支持 2–6 个文字选项，而 A 候选最多 8 个。B 需要选择有区分度的至多 6 项，并在服务端保留候选 ID 对应关系；成员确认后再设置 `selected_poi_id`。A 没有新增前端写接口绕过 C 的协商/权限流程。

## 5. 名称、营业和交通的可靠性规则

### 5.1 消歧和实体关联

仅唯一、精确名称/已维护别名、带坐标的实体可自动确定。部分匹配返回候选；“长隆”不会自动变成酒店、公司或某个游乐设施。全国目录与地图同名也不自动视为同一实体。

维护人员用 `link` 建立已核实的别名 ID→规范 ID，保存来源、说明和时间，不删除原地点记录。拒绝循环和地区冲突。关联后的旧 ID 可继续读取；旧路线可按规范 ID 查询，新路线导入使用规范 ID。关联名称保留为规范地点别名。尚未核实的相似名称仍可能需要用户选择。

本机已建立：五个精修场馆与各自已核对高德 ID 的关系，以及清晖园、祖庙博物馆的官方目录关系。不是全库自动实体归并。

### 5.2 指定日期的营业判断

按以下优先级：近期维护的具体日期复核 → 有效周历/日期例外 → 近期详情原文中可无歧义解析的常规规则 → unknown。

日期复核只覆盖指定一天，不会顺便给旧周历续期。具体日期证据要求 30 天内核实，且目标日距核实日不超过 30 天；维护周历使用自己的有效期。新详情没有营业原文时清空旧供应商原文，不用新详情日期给它续期；已维护周历和单日复核不受此影响。供应商营业原文要求详情日期距今天不超过 1 个日历日，目标在未来 30 天内；解析出的常规周历标为 provider_reported。节假日、临时公告、分区域/延时等无法无歧义确定时明确返回 unknown。

**故宫 2026-11-16 的本次返回为 unknown，而不是“确定开放”**：原文有假日例外，尚未按具体日期复核。任何场馆都可能临时调整；“常规周历”不证明预约成功或实际当日可入场。

### 5.3 交通范围

支持步行、驾车和公交地铁预测，可按供应商返回保留跨城公交结果。公交传递所需日期/时间，但未来范围和具体城市能力由供应商决定。[路径规划文档](https://lbs.amap.com/api/webservice/guide/api/direction)。

路线优先使用供应商出口/入口导航坐标，否则使用地点中心，并返回实际使用的坐标。入口/出口坐标变化后，旧路线缓存不会继续复用。导航入口可能不是可供游客入场的门，更不证明无障碍通行；对应提示保留在 issues。步行/驾车是查询时路网估算，即使请求写了未来日期，也不是对该日实时路况的预测。

最长连续步行按已返回的步行段累加、乘车段分隔；不包括缺失的馆内走动、排队、安检等。公交费用为供应商估算；驾车未知费用保持 null。高铁余票、列车时刻、天气、景区预约库存、过敏/饮食、无障碍设施目前没有独立可靠数据源；必需时会阻塞，不能承诺所有情况都能返回具体数值。

## 6. C 的接口对齐与持久化

### 6.1 保持的业务边界

`PlanningInput` 仅新增可选 `run_id`，其余字段保留。C 的 `_context` 从持久化输入快照读取并填充它。业务权限、状态机、版本及 Validator 规则没有由 A 改写。

`main.py` 继续注册 `business_service.facts_provider = catalog_service.facts_for_plan`。签名保持 `(trip, plan) -> ValidationFacts`；该函数只读本地数据。有效的日期营业窗口按计划里的 `poi_id` 提供；未知/过期不填；关闭填空窗口。馆内步行只在维护依据有效时提供。

**现有严格校验与规划参考分开处理：**C 的 Plan 还没有明确交通方式/方案字段，`facts_for_plan` 只提供唯一且 verified 的交通事实。高德 estimated 路线不会被偷偷升级为 verified。停止入场、选定交通方案、连续步行及预约状态也不能由现有 `PlaceFacts/LegFacts` 完整表达。A 已返回所需元数据；若产品要把地图预测纳入硬校验，需要 B/C/D 一起明确方案字段、风险策略和校验模型。

`planning_data_bundles` 冻结的是本次 A 供数证据；**C 当前默认事实校验仍读取本地目录，不自动读取该包**。若要求校验全过程精确使用同一包，C 应扩展 FactsProvider 接线或让 B/C 加入带 run 上下文的事实适配；不要使用全局变量在并发任务间传包。现有测试验证了 B 可在 C 任务中取证并发布受校验的测试计划，未将其说成真实模型全流程。

### 6.2 可直接使用的存储方法

```python
from app.services.business_service import business_store

trip, state, storage_revision = business_store.read(trip_id)
plan = business_store.get_plan_version(trip_id, version=1)
run = business_store.get_run_by_request_id(trip_id, request_id)
snapshot = business_store.get_input_snapshot(trip_id, run_id)

with business_store.transaction(trip_id, expected_revision=storage_revision) as (trip, state):
    # C按业务权限决定变更，退出时整体提交，异常时整体回滚。
    pass
```

`storage_revision`、AI `version`、`manual_revision` 是不同概念。可选预期修订号冲突抛出 `StorageConflictError`，刷新后按业务决定。事务中不要调用另开写事务的方法；嵌套写入会被拒绝。

业务聚合保留计划各版本、反馈、决策/结论、运行、确认及人工历史。新任务与输入快照在同一事务落库；旧任务没有快照时不伪造历史输入。重启读取、回滚、请求幂等和跨连接冲突均有测试。

### 6.3 不可变供数包

唯一键为 `(trip_id, run_id, request_hash)`。哈希覆盖规范化后的完整请求，包括 revision、日期、选择、在线开关及预算。必须先存在 C 创建的输入快照；城市及日期要在冻结旅行范围内。

相同请求重复执行返回原包，即使目录后来变化、首次只得到部分数据，也不覆盖原证据。确需重新取证时递增 revision，并比较两包来源/时间。并发保存采用首写结果，但并发采集阶段仍可能产生重复外部请求；它不保证分布式网络调用恰好一次。课程部署沿用 C 的单 worker，本次未声明多实例生产支持。

## 7. D 的 HTTP 接口与展示

以下全部要求原有 `Authorization: Bearer <token>`；没有新的登录方式。

| 方法与路径 | 返回 | 是否访问高德 |
|---|---|---|
| GET `/api/catalog/pois?city=广州&limit=100&offset=0` | `Poi[]`；limit 1–200；支持 province/category/keyword | 否 |
| GET `/api/catalog/pois/{poi_id}` | `Poi`，不存在 404；已关联旧 ID 返回规范实体 | 否 |
| GET `/api/catalog/resolve?city=北京&keyword=故宫博物院` | `PlaceResolution`；可选 category | 否，本地目录 |
| GET `/api/catalog/pois/{poi_id}/visit?date=2026-11-16` | `OpeningAssessment`；非法日期 422 | 否 |
| GET `/api/catalog/routes?from_poi_id=…&to_poi_id=…&mode=transit` | `Route[]`；没有记录为 `[]` | 否 |
| GET `/api/catalog/coverage` | 实际行数、地区/坐标覆盖及是否配置地图，不返回 Key | 否 |

目录接口返回已有观察值；**路线列表可能有过期记录**，D 展示前应判断 `observed_at`、有效期及服务日期/时间。B 要取当前条件的路线应使用 MapDataService 或统一供数口，它们会检查缓存条件。目录查询没有自动外网兜底。

界面约定：未知显示“尚未核实”，不显示成 0 元/0 分钟；预测显示“地图估算”；保留来源及日期；歧义展示名称、地区和地址。没有坐标不要渲染假地图标记。A 没有新增可公开调用的在线采集/数据包写接口；需要触发在线规划或成员选择时沿用 B/C 业务链路。

## 8. 调用量、缓存与费用

Key 只在 `backend/.env` / 后端环境中，不进小程序、Git、来源 URL 或异常消息。申请及配置见 [地图配置](A_MAP_SETUP.md)。

| 对象 | 项目策略 |
|---|---|
| 关键词搜索 | 非空结果缓存 1 小时；空结果 5 分钟；统一供数默认只取 1 页、至多 25 候选 |
| 维护批量搜索 | 每关键词最多 8 页/200 条；不会自动分区无限采集 |
| POI 详情 | 按供应商 ID 缓存 24 小时；原文仍按详情观察日期判断可用性 |
| 路线 | 最近方向+方式缓存；只复用 1 小时内、服务日期/时间及实际起终点坐标相同且仍有效的记录 |
| 周边 | 指定位置/类别/半径缓存 1 小时；半径 1–5000 米，一页上限 25 条，非穷尽 |
| 重试 | 网络/部分 HTTP/非法 JSON 短暂失败最多尝试 2 次；权限/配额拒绝不盲目重试 |
| 节流 | 默认同库统一间隔 0.55 秒，配置不得低于 0.5 秒 |
| 时间 | HTTP 超时 10 秒、连接超时 5 秒；供数阶段之间检查 75 秒时间预算，不承诺严格 75 秒完成 |

默认项目预算：搜索每日 100/月 1000，LBS 每日 200/月 5000，单客户端最多 50 尝试；测试脚本统一供数最多 18 尝试。变量见 `.env.example`。这些是**项目尝试次数上限，不是高德收费设置**。网络失败可能未计入高德账单，但项目仍保守计数。

只有共享同一后端 SQLite 的调用共享本账本。不同同学电脑、独立验收库、其他项目的 Key 使用不由同一账本约束；账号总量与金额看高德控制台。本机预算不构成账号费用封顶，不会自动充值或购买。现阶段按地点和相邻路段查询，避免全城市全量抓取或所有地点两两三种交通组合。

高德服务权限、免费额度、超量计费和许可要求以账号控制台及[官方服务定价](https://lbs.amap.com/upgrade)、[流量限制](https://lbs.amap.com/api/webservice/guide/tools/flowlevel)为准。团队正式上线或扩大使用前由账号负责人核对；不把本次个人学习减免解释为永久免费。共享文档不记录个人账号身份或账单截图。

## 9. 维护、重建和操作命令

以下在仓库根目录执行。已有环境不用重新创建，也不要覆盖已经填好的 `.env`。Windows 把 Python 路径改为 `backend\.venv\Scripts\python.exe`。

```bash
# 不需要Key：验证官方快照、导入及重连，写独立库。
backend/.venv/bin/python scripts/check_a.py

# 不需要Key：验证任务绑定、离线未知、幂等及证据重连。
backend/.venv/bin/python scripts/check_planning_data.py

# 明确联网：独立验收库，最多18次尝试，原始结果保存在.cache。
backend/.venv/bin/python scripts/check_planning_data.py --online

# 一次统一供数预览：先修改请求中的日期；不加--online绝不联网。
backend/.venv/bin/python scripts/prepare_data.py prepare contracts/examples/planning-data-request.json --online --output .cache/planning-preview.json

# 查看本库当月尝试次数及项目预算。
backend/.venv/bin/python scripts/prepare_data.py usage

# 查看已有地图地点周边餐厅。返回直线距离，不证明步行可达或饮食安全。
backend/.venv/bin/python scripts/prepare_data.py nearby --poi-id gz-gd-museum --category meal --radius 500 --online

# 升级或批量维护前备份；读取一致快照，不触发升级。
backend/.venv/bin/python scripts/backup_db.py

# 完整后端回归。
backend/.venv/bin/python -m pytest backend/tests -q
```

命令的 `--database` 放在子命令前，例如 `scripts/prepare_data.py --database .cache/demo.db prepare request.json`。统一供数 CLI 的 `--online` 才允许联网，输入文件的 allow_online 不会单独打开网络。正式任务绑定还需同时提供 `--trip-id` 和 `--run-id`；ID 必须来自合法 C 任务，不能自造空快照。

**核实之后才能执行的数据维护示例**：以下 ID、日期、来源及说明都需替换成真正核对的内容，示例不是现成事实。

```bash
backend/.venv/bin/python scripts/prepare_data.py link --alias 'mct:已核实ID' --canonical 'amap:已核实ID' --source 'https://场馆官网/对应页面' --note '名称、地址及场馆范围已核对'

backend/.venv/bin/python scripts/prepare_data.py review-opening --poi-id '已存在地点ID' --date '2026-11-16' --windows '09:00-12:00,14:00-17:00' --last-entry '16:00' --source 'https://场馆官网/具体日期公告' --note '按具体日期核实，只覆盖该日'
```

`--windows closed` 表示已核实当天关闭；维护只允许未来 30 天。CLI 校验格式并保存来源，不替维护人员证明链接内容。门票、馆内步行等可通过审阅后的 JSON 导入，必须同时填写对应核实日期和来源说明。普通整条 JSON 导入会替换同 ID，应先备份/比较；官方同步使用保留补全字段模式。

## 10. 数据库结构、升级与恢复

| 版本 | 主要内容 |
|---|---|
| 1 | catalog_pois、catalog_routes；C 业务聚合增加 storage revision |
| 2 | planning_input_snapshots；任务/请求唯一约束 |
| 3 | 地点 province/category 检索列与索引 |
| 4 | 旧省份简称规范化，JSON 与检索列一致 |
| 5 | poi_aliases、acquisition_cache、map_usage、map_rate_slot、planning_data_bundles |

版本 5 中：实体关联保存审查依据；采集缓存保存过期时间；用量只存接口类别、端点、时间及结果，不存 Key；供数包以旅行+任务+请求哈希唯一。快照和数据包可能包含私密需求/规划意图，只能服务端内部使用。

初始化应用所有待升级项，同一事务失败时升级元数据和变更一起回滚。升级前一致性备份已执行，本机第 5 版也已落地；备份在 `.cache/backups/`，不进 Git。恢复应先停止后端、保留故障库，选择已通过 quick_check 的备份，并用与该库兼容的代码启动。

**不要让未合入 A 的旧 C 代码写入升级库**：旧 INSERT 未声明列名，新增 revision 后可能不兼容。切换旧分支用另一个 `TRAVEL_COUNCIL_DB_PATH`。本项目仍是课程单 worker SQLite 部署，未交付分布式任务队列或多实例业务协调。

## 11. 实际验收与输入输出

### 11.1 离线自动化

2026-11-13 实际执行全后端测试：**109 passed，1 warning**。warning 为依赖库的 TestClient/httpx 弃用提示。范围包含原有 E/C 回归、目录与来源、原子回滚、升级、幂等、输入冻结、存储冲突、HTTP 鉴权、地图空字段/失败、日期规则、实体别名、跨来源路线和统一供数。网络 Mock 测试是适配边界测试，不当作真实账号已支持所有场景。本次清理新增了详情字段缺失、导航坐标变更、已有实体关联冲突和城市验收重试预算四项回归，未重新消耗地图配额；上述真实联网结果来自清理前同日的受控验收。

`check_a.py` 离线 6 项通过；`check_planning_data.py` 离线 4 项通过。B/C 接口集成测试在真实 C 任务内调用 A 取证、保存并发布测试计划，明确使用测试规划器，没有真实 LLM。

### 11.2 本次真实联网

独立验收库 `.cache/a-delivery-final.db`；完整入参与原始结果 `.cache/a-delivery-final.json`。7 项合同/持久化检查通过；**11 次请求尝试 = 7 次搜索类成功 + 3 次路线成功 + 1 次网络失败**。网络失败后有限重试成功，原记录保留。

| 真实输入 | 本次结果 | 仍需处理 |
|---|---|---|
| 北京，故宫博物院，2026-11-16，要求坐标/营业/门票 | 唯一名称解析成功，返回地址、坐标、详情原文/导航位置 | 营业有假日例外，门票未核实；整包 needs_data |
| 北京，天安门广场，同日，只要求坐标 | 解析成功；常规营业原文可解析为 05:00–20:30，quality=provider_reported | 预约/安检/当日临时管制仍未知，不当作实际入场许可 |
| 天安门广场→故宫，步行 | 约 20 分钟，1474 米，总/连续步行 20 分钟 | 地图估算，导航门不能证明游客可入场 |
| 同方向，驾车 | 约 16 分钟，2647 米，费用和步行为 null | 查询时路网估算，不保证未来路况或可停靠 |
| 同方向，公交，2026-11-16 09:00 | 约 27 分钟、2 元；步行共17分钟，最长连续10分钟；包含2路/82路的可替代线路及站点 | 地图预测，不含全部安检、候车变化、馆内步行 |
| 广州，“长隆” | needs_clarification，返回多个景区/场所候选，未选第一项 | 用户明确场馆后提交 selected_poi_id |
| 广州，虚构的长名称 | not_found；无相关公司冒充景点 | 补充名称、地址或更换地点，不证明绝对不存在 |
| 已确认地点500米内餐厅 | 返回4条半径内候选，明确为直线距离与非穷尽结果 | 饮食/过敏、实时价格余位、无障碍仍未知 |
| 同任务、同请求再次取证 | 相同 bundle_id、相同原证据，新增外部请求0次 | 真要重取证应递增 revision |
| 关闭再连接 SQLite | 相同包仍可读回 | 不等于任务队列支持分布式恢复 |

上述数字只对应本次时间、坐标、参数和供应商结果；以后重查可能不同。历史审计中的真实失败、适配修正及回归结果统一保留于 [测试报告](A_TEST_REPORT.md)；完整历史原件可从Git历史恢复。本次成功没有覆盖失败事实。

### 11.3 尚未作为 A 验收结论的事项

真实 LLM 生成、D 正式页面/微信真机、全组多用户流程、生产部署与远端合并均未在本次完成。也未承诺所有城市/所有地点、所有未来日期或全部交通方式都受供应商支持。

## 12. 小组协作与提交步骤

1. A 的本机代码、合同、测试和数据维护已准备好；只交源码、官方公开快照和文档。`.env`、数据库、账单截图、日志、成员原始需求不入库。
2. 请 C 确认 PR #1 是否合入及方式。A 当前包含 C 基线；普通 merge 保留 C 原提交时可在其合入后向 main 提 PR。若 C squash/rebase，需要把 A 的提交移植到更新后的 main，避免重复包含 C 的实现。
3. GitHub Desktop 选择该仓库及 `feat/a-data-storage`，检查没有 `.env`/数据库，点击 Publish branch 或 Push origin。再 Preview/Create Pull Request，先选 Draft；正文和群消息可用 [交付指南](A_SUBMIT_GUIDE.md)。不要直接覆盖 main。
4. B 先接第4节供数口和 run_id；C 审核第6节共享接线、估算事实政策及迁移；D 同步第7节可空类型、鉴权、候选及来源展示。
5. 小组共同验收：至少3名测试成员加入→提交需求→真实候选与歧义确认→生成V1→反馈→V2→确认→重启后读取计划/反馈/历史。模型未接入时先用明确标识的 Mock 检查业务与存储，再补真实模型验收。

A 后续负责数据源变化、实体匹配、缺字段维护及存储问题。B/C/D 的功能联调由对应负责人完成，A 配合定位数据与接口问题。你无需为本次 A 本机开发再申请账号或购买套餐；现在需要的是上传分支、组员审查与集成。
