# A模块接入说明（B/D）

| 项目 | 内容 |
|---|---|
| 文档版本 / 日期 | 1.3 / 2026-11-17 |
| 适用对象 | 规划服务开发、前端开发、后端集成人员 |
| 交付分支 / 变更入口 | feat/live-planning；原始交付见[PR #2](https://github.com/ljllynn126/travel-council/pull/2) |
| 业务后端基线 | integration/abcd @ 277e42e；既有接口参考[C_BACKEND_HANDOFF](C_BACKEND_HANDOFF.md) |
| 契约来源 | schemas/catalog.py、schemas/planning_data.py、Swagger /docs |
| 技术设计 / 验证 | [A_DELIVERY](A_DELIVERY.md) / [A_TEST_REPORT](A_TEST_REPORT.md) |

## 1. 接入前提与接收范围

以交付分支作为集成基线，在独立功能分支开发；已有功能分支通过合并纳入依赖并保留原工作。提交记录应明确所用版本，后续更新按[分支管理规范](GIT_WORKFLOW.md)集成。

仓库包含官方目录快照、来源清单、种子样本、适配器、CLI与测试。个人数据库、Key、在线采集缓存及原始验收输出不分发，接收环境需独立初始化。目录和HTTP读取可离线运行，实时地图须由后端配置Key，详见[A_MAP_SETUP](A_MAP_SETUP.md)。

## 2. 环境准备与数据初始化

### 2.1 安装与配置

Python要求3.10以上，建议3.12。命令从仓库根目录执行；已有虚拟环境无需重新创建。

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
```

Windows PowerShell：

```powershell
# 首次创建环境；已有环境跳过这一行。
py -3 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
backend/.venv/Scripts/python.exe -c "from zoneinfo import ZoneInfo; print(ZoneInfo('Asia/Shanghai'))"
```

时区验证预期输出Asia/Shanghai。依赖清单已包含tzdata；Windows或精简环境缺少系统IANA数据库时，由该包提供时区数据。已有环境需要重新安装更新后的requirements，并重启后端/校验进程。应使用同一个虚拟环境解释器安装和启动，不能只向系统Python安装依赖。依据见[Python zoneinfo文档](https://docs.python.org/3/library/zoneinfo.html#data-sources)。

backend/.env不存在时从backend/.env.example复制；保留已有配置。开发登录使用AUTH_DEV_MODE=1。AMAP_WEB_SERVICE_KEY仅用于后端在线采集；PLANNING_PROVIDER留空时未配置规划器，真实生成返回503；当前集成基线已支持mock和b，B内部支持deterministic/deepseek。在线供数还须设置B_PLANNER_ALLOW_ONLINE=1，模型模式不自动开启地图查询。配置约定见第3.1节。

数据库默认backend/data/travel_council.db。自定义TRAVEL_COUNCIL_DB_PATH建议采用绝对路径，使CLI与后端指向同一文件。

### 2.2 独立环境验证

```bash
backend/.venv/bin/python scripts/check_a.py
backend/.venv/bin/python scripts/check_planning_data.py
backend/.venv/bin/python -m pytest backend/tests -q
```

前两项默认使用.cache独立库，预期目录6项、供数4项检查通过。最新回归结果与条件见测试报告。这些命令不要求地图Key。

### 2.3 开发库初始化与服务启动

已有数据库先备份：

```bash
backend/.venv/bin/python scripts/backup_db.py
```

首次无库可直接初始化。以下针对默认路径；自定义库应将--database改为与环境配置相同的实际路径。

```bash
backend/.venv/bin/python scripts/check_a.py --database backend/data/travel_council.db --report .cache/a-local-init.json
backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

访问GET /health检查服务，/docs查看契约并通过既有登录接口获取Token。独立验收库不会自动成为后端开发库；新库初始化后有5354条目录行、3条样本交通，未自动取得地图坐标。

前端启动、微信编译及真机网络见[README](../README.md)。真机通过可达的后端地址访问，不能将电脑的127.0.0.1直接作为手机后端地址。

## 3. B：规划服务接入

### 3.1 调用链与接线位置

业务任务创建并冻结输入 → PlanningProvider.generate/repair → A.prepare_for_run → 处理状态和问题 → 规划器返回Plan或DecisionQuestion → 业务后端校验/发布。

PlanningProvider定义在services/planning_port.py，包含generate、repair、interpret。实现后在应用装配阶段注册到business_service.provider。上下文包含trip、run_id、preferences、previous_plan、feedback和decisions；正式规划使用这些冻结输入，避免重新读取可变用户需求。

规划器切换采用以下集成约定：

| 使用范围 | PLANNING_PROVIDER | B_PLANNER_BACKEND | 功能及适用条件 |
|---|---|---|---|
| C业务独立回归 | mock | 不读取 | 保留LegacyMockProvider固定模板；不验证需求或反馈影响规划 |
| A+B+C确定性联调 | b | deterministic | 由B规划器执行确定性生成；用于验证供数、生成、反馈、修订、确认链路 |
| 模型规划效果验收 | b | deepseek | 同一B适配器调用模型；需另行完成B要求的密钥与环境配置 |

当前集成基线已实现上述装配。修改环境配置后重启后端/worker；未配置或不支持的规划器显式失败，不得以Mock冒充B或真实模型结果。B负责外层装配和内部后端切换，A保持数据接口与数据来源规则一致，不按规划模式切换成演示数据。

```python
from app.repositories import sqlite_repository
from app.schemas.planning_data import PlanningDataRequest
from app.services.planning_data_service import PlanningDataService


def prepare_planning_data(context, payload):
    if not context.run_id:
        raise ValueError("规划上下文缺少run_id")
    request = PlanningDataRequest.model_validate(payload)
    service = PlanningDataService(sqlite_repository)
    return service.prepare_for_run(context.trip.id, context.run_id, request)
```

该函数在provider内调用。自定义BusinessService使用其他repository时，数据服务必须注入同一repository。每次规划任务创建数据服务实例，同库缓存/预算保留共享；外部请求不能进入写事务。

### 3.2 请求构造与结果消费

- 从冻结旅行生成城市、日期及地点列表；每个地点使用唯一key。
- required_fields反映实际业务约束，默认需要坐标和营业规则；票价、馆内步行等按约束显式要求。
- 先取得可靠地点，再指定有向路段与方式，最多30条，不进行无界两两查询。
- 有歧义时保存候选到业务决策上下文；明确选择后使用selected_poi_id再次取证。DecisionQuestion支持2–6个文字选项，而A最多8个候选，服务端需维护选项与ID映射。
- needs_data或unavailable保留问题归属；不可用模型编造值清除阻塞。needs_data须区分缺证据与已发现冲突，满足第3.5节条件时可供B试生成待核实草案；ready仅表示本次必需数据齐备，仍须业务校验。
- 将实际地点ID写入Plan.nodes的poi_id，保留sources、quality、日期及缺失提示。给模型的结构化数据可用model_dump(mode="json")。
- 同任务同请求返回原包；显式重新取证增加revision。业务版本、存储修订号和取证revision分别管理。

本地ID缺坐标也会在线补全，B无需移除ID来触发查询。仅精确身份且地区/地址兼容的唯一候选自动关联；其他结果返回ambiguous/not_found。已有高德关联优先按ID查询。使用有效缓存时external_requests可以为0；验证联网链路应使用独立库的无坐标输入，并检查查询记录、输出坐标及交通结果。

餐馆查询使用 `categories=["meal"]`。可用 `nearby_place_keys` 引用同城且排在该餐馆查询之前的 1–3 个地点。A 对有坐标的已明确地点查询直线 1.8 km 内的餐馆候选，缺少可用周边结果时回退到城市级搜索。B 将候选的实际地点 ID 传给规划器，查不到具体餐馆时保留待选安排。餐馆的 `reference_cost_cny` 为有时效和来源的参考人均消费，`ticket_cny` 保留景点门票语义。兼容规则见 [A_DELIVERY 4.2.1](A_DELIVERY.md#421-餐饮参考消费增量契约)。

B 根据旅行各日的共同可用时间和节奏计算建议游览站数。候选来自本地目录及有坐标地点周边的高德搜索。按游览区域分别保留景点和餐馆候选。区域查询将 `local_area_only` 设为 true，避免回退到全城餐馆。已知关闭的景点跳过，价格未知保留待核实，最终行程中同一景点仅安排一次。

B 按当天实际停靠顺序比较步行、公交地铁和驾车。每轮交通比较最多 12 个地点对、36 次外部路线请求；首次生成和修正共用任务时限及项目用量上限。缓存可用时优先复用，达到时限后继续读取有效缓存。`PlanDay.transfers` 记录各模式的可用性、估算时间和费用、推荐方式及调整分钟数。间隔不足时，B 尝试顺延后续安排，校验已知营业窗口、停止入场时间、行程结束及已识别的每日结束时限；无法排入时保留待核实提示。交通估算仍需结合第 3.6 节的校验边界使用。

后端回归测试通过 `backend/tests/conftest.py` 固定离线规划、内存数据库并清空进程内的真实地图和模型密钥。接口测试使用显式模拟客户端。真实联网验收需单独运行应用并在本机配置服务密钥，普通 `pytest` 测试不读取个人密钥调用外部服务。

完整参数、限制与issues定义见[A_DELIVERY第4节](A_DELIVERY.md#4-内部规划供数契约)。请求样例位于contracts/examples/planning-data-request.json，日期需匹配实际任务。

### 3.3 费用字段契约

| 数据 | 0 | null | 有效性与使用要求 |
|---|---|---|---|
| Poi.ticket_cny | 有依据的该项基础门票免费 | 未知或在当前规划视图中过期 | 仅field_quality.ticket=maintained时作为当前核实票价；收费特展/优惠/预约不在基础票价内 |
| Poi.reference_cost_cny | 不能作为免费用餐证明；供应商0值不采作报价 | 无参考价、无来源或已过期 | CNY/人，须保留reference_cost_observed_at及reference_cost_source；仅参考，B标estimated，不能作为确定账单 |
| Route.cost_cny / alternatives.cost_cny | 数据源明确的该路段零费用 | 未获得费用 | 保留quality；estimated只显示预计费用，不作为未来免费保证 |
| 步行路段cost_cny | 不收公共交通票价 | 不用0补其他未知成本 | 不包含景点门票、接驳、停车、排队等其他费用 |

金额判断必须使用`value is None`（前端`value === null`），不能用真假值区分：合法0不是缺失。禁止`price or 0`、`price ?? 0`，或用省略字段触发默认0来形成完整预算。允许单独求已知费用小计，但必须同时保留未知费用清单，不能过滤null后将小计标为整趟总价。请求/问题的门票字段标识为ticket，实际金额字段为ticket_cny，两者不能混写。

费用汇总保留 CNY 人均口径。交通小计只计入所选方案的有来源参考费用，由 `transport_cost_per_member` 返回。步行交通费为 0，公交地铁采用高德返回的参考票价。驾车列表展示打车估价，预算按每车最多 4 人、按小队人数均摊。停车等未取得的支出保留为待核实；有部分金额时预算结论仍待核实。

预算判断规则：

| 数据条件 | 展示与判断 |
|---|---|
| 有未知项目，已核实小计未超过预算 | “已知费用合计X元＋部分费用待核实”；预算结论未确定，不能判定整趟未超预算 |
| 有未知项目，已核实且不可避免的小计已超过预算 | 可判断当前方案至少已超预算；未知部分仍需保留，不能等待补齐费用才报告已知超支 |
| 费用范围完整、证据可用且在预算内 | 仅在该核算范围和证据时点内通过预算检查，不保证实际最终支出 |
| 费用包含地图估算 | 明确展示预计费用及来源；“预计超预算”与已核实超支分开，不能将estimated金额升级为已确认支出 |

基础示例（全部非空金额均假定已核实、适用且口径一致；变量为B/C聚合示意，不是A新增返回字段）：

```python
from decimal import Decimal

prices = [Decimal("0"), None, Decimal("15")]
budget = Decimal("100")
known_subtotal = sum((p for p in prices if p is not None), Decimal("0"))
unknown_count = sum(p is None for p in prices)
total = None if unknown_count else known_subtotal
if known_subtotal > budget:
    budget_status = "known_items_over_budget"
elif unknown_count:
    budget_status = "undetermined"
else:
    budget_status = "within_checked_scope"
```

该示例输出已知小计15元、未知1项、总价未知、预算结论未确定；若预算改为10元，则仅已核实部分已超支。页面应列出未知项目及归属，而非只给一个缺失数量。

既有Plan/TimelineNode的estimated_cost仍为数值，必须结合cost_status读取；unknown不能展示为免费。C按事实重新归类费用并保留费用不完整和估算提示；餐饮参考消费不会成为核实门票。可选费用缺失不一定阻塞A供数，但仍不构成预算满足的证明。A继续返回逐项金额、质量与问题，不新增一个脱离实际排程和费用范围的“整趟总价”。

目录HTTP接口可保留历史票价及ticket_checked_on，不能仅凭数字判断是否仍有效。新的统一供数结果会将不可用票价归一化为null，原始目录不被改写。既有冻结包维持原证据，消费时仍需检查field_quality和issues；重取证增加revision。

### 3.4 数据问题与处理规则

问题按`code + field + place_key/leg_index`定位。blocking和retryable分别表示接受条件与重试属性，不能互相替代。code为可扩展字符串；未识别的新code仍按blocking处理并保留原值，不得直接吞掉问题。

- blocking=true：当前原样请求存在未解决项，阻止将数据包判为ready；不直接表示禁止生成待核实草案。能否生成草案须按问题类型及第3.5节判断，不能仅按这个布尔值一律放行或拒绝。补证、明确选择、换日期/地点/方式等仍须处理。
- blocking=false：保留提示，可继续处理；不表示相关事实已核实，也不能覆盖业务硬约束。required_fields必须反映实际约束。
- retryable=true：允许在预算内有限重试的短暂失败。不得忽略blocking，也不得无限重试。
- retryable=false：不自动重试；可能仍可通过补数据、修改条件或配置解决，不等于永久无解。

| 类别/条件 | 实际返回 | blocking | B的处理 |
|---|---|---|---|
| 营业未查到、过期或含未核实例外 | opening.status=unknown，windows=null；missing_field，field=opening | opening在required_fields中为true，否则false | 补具体日期证据；可供待核实草案，不得认定开放或关闭 |
| 规则明确该日关闭 | opening.status=closed，windows=[]；place_closed | 始终true | 更换日期/场馆或修改计划，不继续安排该日进入；保留quality及来源 |
| 门票未知/过期 | selected.ticket_cny=null；missing_field，field=ticket | ticket在required_fields中为true，否则false | 不按免费计算，按预算要求补证或协商 |
| 交通有记录但缺耗时 | leg.status=unavailable；route_duration_missing，field=duration_minutes | true | 可供待核实草案，但不得填0分钟或宣称时序可行；继续补耗时或改路线 |
| 供应商未给该条件下方案 | leg.status=unavailable；no_route | true | 调整方式/日期/时间或进一步核实，只针对本次查询条件 |
| 离线没有有效路线缓存 | leg.status=unavailable；offline_route_missing | true | 配置在线查询或补可靠记录，不判断停运 |
| 当前未支持的铁路数据 | leg.status=unsupported；unsupported_mode | true | 更换受支持的方式或接入铁路数据源 |
| 端点尚未明确 | leg.status=unresolved；unresolved_endpoint | true | 先解决地点候选，再查交通 |
| 地点歧义 | ambiguous_place | true | 先明确选择，不自动挑第一项，不以含糊实体生成可执行路线 |
| 无可靠地点匹配或选定ID无效 | no_reliable_match / invalid_selection | true | 补名称/地址、选择有效实体或替换地点，不能编造坐标 |
| 地点/路线请求失败 | network_error、permission_denied、quota_exceeded等 | true | 按retryable及配置/额度原因处理，不当作闭馆或不可达 |
| 可选详情补全失败 | 同类服务错误，但field=details | false | 已有可靠必需字段可继续；必需字段仍缺失时会另有blocking missing_field |
| 路线费用未知 | missing_field，field=cost_cny，leg_index明确 | false | 保留未知费用；硬预算未解决时仍不能认定预算满足 |
| 地图预测/导航入口未核实 | transport_estimate、entrance_unverified、entrance_access_unverified | false | 展示估算及入口提示；无障碍等硬要求仍单独核实 |

`unavailable`表示结果未能提供，不表示“已确认无法到达”。当前数据源没有输出全局不可达断言；`no_route`不能升级为`unreachable`。明确停运/禁行结论需要限定日期、方式及可靠来源，后续扩展时另行对齐契约。

包状态聚合优先级为needs_clarification（有歧义）→unavailable（无选定地点）→needs_data（有阻塞）→ready。一个包可能同时有歧义、关闭和其他问题，必须遍历全部issues，不能只读顶层status。ready仅覆盖显式数据要求，不表示计划已通过业务校验或所有价格已确认。

### 3.5 待核实草案与确认边界

集成版本已支持待核实提醒和确认前展示/二次知情流程；该业务行为不将未知事实升级为已核实。以下区分供数结果、规划展示和业务确认，不能把A.status改名为业务计划状态，或通过将blocking改为false来取得ready。

| 问题组 | 规划阶段处理 | 核实要求 |
|---|---|---|
| 缺图片、介绍等展示内容 | 可继续；D使用空态，B不虚构图文 | A当前不将图片/介绍列为required_fields，不新增阻塞 |
| 地点已明确，仅缺票价、营业时间或交通耗时 | 可由B试生成明确标记的待核实草案，保留逐项问题与影响范围 | 不能将未知票价计0、未知营业当开放，或未知耗时当0分钟；不能宣布相关预算/时序已通过 |
| 地点有歧义 | 先通过DecisionQuestion选择实体，再用selected_poi_id取证 | 用户选项须映射实际ID，保留选择上下文 |
| 查不到具体地点、无有效坐标或端点未明确 | 补地址/坐标或替换实体；其他已明确部分可继续采集 | 不以虚构地点或中心坐标假冒已确认入口 |
| 日期规则判定关闭 | 改日期/地点或调整活动，不继续安排原条件下入场 | 保留适用日期、quality和来源；与unknown分开 |
| 本次无路线、离线缺缓存或不支持方式 | 补查询、改方式或调整路线，不直接标注全局不可达 | no_route不自动归入“仅缺耗时”；无方案的原因需要进一步核实 |
| 有可靠来源明确某日期/方式停运或禁行 | 在该范围内按冲突处理，替换路线或调整条件 | A当前没有独立的confirmed-unreachable状态，不能从查询失败推导该结论 |
| 账户配置、配额或网络失败 | 按错误及retryable有限重试/修复配置，已有可用事实继续保留 | 不能仅凭网络错误生成关闭或停运结论 |

同一数据包包含多类问题时逐项处理；例如票价未知但另有place_closed，不能仅因“允许待核实草案”就保留当天入场安排。无障碍、预约或成员其他硬约束另行核实，不能因为缺字段不在上述示例中就自动放行。

草案至少应向D暴露“待核实”标记、问题列表、影响地点/路段/日期、费用范围与完整性，并保留bundle_id、run_id和revision等证据引用。具体Plan字段、存储和HTTP返回由B/C/D共同对齐；上述为消费要求，不是当前A或业务API已新增字段。补证后重新生成/修订并校验，不覆盖原冻结包。

当前Plan仍要求数值费用，必须结合节点cost_status、计划cost_warnings/budget_status读取；未知项的数值占位不能展示为免费。最终确认沿用C的提醒确认与业务权限流程，正式微信登录、多人同时操作和真机访问仍需联合验收；确认成功不代表预约、未来营业或交通预测已获保证。

### 3.6 事实校验边界

当前facts_provider只读目录，默认不自动消费PlanningDataBundle；estimated地图路线不会进入verified严格交通事实。需在集成中确定所选交通方案、估算使用策略以及带run上下文的事实适配方式。last_entry、导航入口、最长连续步行及预约缺失信息不得在排程时丢弃。

数据服务不修改旅行状态、发布计划或绕过权限。API状态及版本流转沿用既有业务层，详见[C后端接口契约](C_BACKEND_HANDOFF.md)。

## 4. D：前端接入

### 4.1 API与认证

沿用miniapp/src/services/request.ts及现有Token管理，调用以下只读接口。统一添加Authorization: Bearer <token>，不得在小程序保存地图Web服务Key。

| 接口 | 输入 | 输出与处理 |
|---|---|---|
| GET /api/catalog/pois | city/province/category/keyword；limit 1–200、offset>=0 | Poi[]；按offset分页，不能把第一页作为全集 |
| GET /api/catalog/pois/{poi_id} | 真实地点ID | Poi；不存在404，旧关联ID可能返回规范ID |
| GET /api/catalog/resolve | city、keyword；category可选 | PlaceResolution；resolved显示实体，ambiguous提供候选，not_found显示无可靠匹配 |
| GET /api/catalog/pois/{poi_id}/visit | date=YYYY-MM-DD | OpeningAssessment；显示状态、窗口、last_entry、quality、原因 |
| GET /api/catalog/routes | from_poi_id、to_poi_id；mode可选 | Route[]；检查方向、方式、日期、时间、观察时间及有效期 |
| GET /api/catalog/coverage | 无 | 行数、地区/坐标覆盖、online_maps_configured；不含Key |

接口均不触发高德请求。在线取证由规划服务内部执行；前端读取与成员决策通过既有业务接口衔接，不调用维护CLI或私有快照表。

### 4.2 字段展示规则

| 数据 | 展示及交互约定 |
|---|---|
| 0价格 | 有依据的该项零费用，按quality显示“免费”或“预计0元”，不代表全部项目免费 |
| null价格/耗时/城市/地址 | 显示“尚未核实”，不转换为0，不填造文字 |
| 营业[] / unknown | 区分明确关闭与未核实；显示适用日期 |
| quality=estimated / provider_reported | 明确标识预测或供应商报告，显示来源及观察日期 |
| 无坐标 | 不生成地图标记或假导航位置 |
| 地点歧义 | 使用名称、城市/区县、地址和类别区分；明确选择后按业务决策链路提交 |
| 周边distance_meters | 标注直线距离；不能作为步行路径或无障碍证明 |
| 原始公交start_time/end_time | 可能为供应商HHmm字符串，缺失为null；不直接当实际班次保证 |
| issues | blocking按问题类型进入澄清、调整或待核实草案；非阻塞项仍保留提示，不隐藏局部失败 |
| 待核实草案与费用小计 | 草案字段由B/C对齐后接入；显示未核实项及影响，不把小计显示成总价或“预算通过”，不由前端自行解锁最终确认 |

鉴权失败401按现有登录处理；参数错误422、地点不存在404保留接口语义。成员隐私需求、planning_input_snapshots与planning_data_bundles不作为公开前端接口返回。

## 5. 联调与接收标准

| 阶段 | 操作 | 通过条件 |
|---|---|---|
| 环境 | 独立库初始化、离线检查、服务启动及认证 | 记录所用提交、Python版本、检查输出；目录可读且无密钥暴露 |
| 数据 | 已知地点、库外地点、歧义名、虚构名及缺字段 | 状态与问题准确，明确选择后使用真实ID，不编造空字段 |
| 规划 | 合法任务内取证、同请求重放、Plan返回及校验 | 包绑定正确，无重复取证覆盖；poi_id可查；状态和版本由业务层管理 |
| 前端 | 分页、候选、未知值、营业关闭、预测与请求失败 | 页面与字段语义一致，业务权限不被绕过 |
| 业务 | 至少3位测试成员加入、提交需求、V1、反馈、V2、确认、重启读取 | 计划、反馈、历史和确认可读；按下表分别记录三种规划模式，草案确认策略另验收 |

### 5.1 规划模式分阶段验收

| 阶段 | 配置与验证重点 | 不能替代的结论 |
|---|---|---|
| 业务回归 | PLANNING_PROVIDER=mock；验证权限、状态、幂等、版本和历史，保留原Mock测试 | 不证明A被调用、B接通或成员需求影响结果 |
| 确定性联调 | B装配接入后用b + deterministic；检查真实run输入、A取证绑定、生成、反馈、修订和正常确认；有未知项时验证草案处理 | 不调用模型不代表无需地图Key；A联网取决于allow_online和有效缓存；不证明DeepSeek效果 |
| 模型效果 | b + deepseek；在同一数据证据条件下改变成员需求或反馈，验证路线发生相关调整或明确解释冲突，保存前后版本 | 仅模型请求成功或生成文案变化，不能证明满足成员约束 |

每种模式记录实际provider/backend、提交、环境、测试日期、request_id/run_id、bundle_id及revision、输入/反馈、输出版本与失败复现步骤。确定性模式若覆盖反馈修订，还须确认B实现实际读取反馈；固定输出不能代替这项验证。多人测试输入仅使用专用测试账号，密钥和真实成员隐私不进入共享报告。

### 5.2 缺数据与费用验收矩阵

| 输入/条件 | 必须观察到的结果 |
|---|---|
| 票价0、未知、过期各一项 | 仅有效0显示该项免费；未知/过期保留null，不能形成完整总价 |
| 已核实15元＋未知1项；预算100元/10元 | 分别为预算未确定/已知部分已超支；未知项目始终保留，估算金额单列质量 |
| 缺营业时间 vs 已判定当天关闭 | 前者显示待核实；后者调整日期/地点，不能仅给警告后继续原入场安排 |
| 缺交通耗时 vs 空路线 vs 网络失败 | 分别保留route_duration_missing/no_route/network_error，不相互替换，也不声称全局不可达 |
| “长隆”等歧义、虚构地点、无坐标 | 选择实体/补地址/替换；不能自动选第一项或虚构导航点 |
| 缺图片或介绍 | 页面可继续展示基础行程并有空态，不编造图文 |
| 多问题共存、草案修订及重取证 | 遍历所有issues；保留原冻结包，新revision明确；最终确认按后续对齐的策略单独验证 |

在线验收须配置后端Key，执行 `backend/.venv/bin/python scripts/check_planning_data.py --online`，最多18次尝试。结果按查询日期及供应商实际返回判断，不要求复现固定分钟数。真实模型、正式小程序/真机及多人联合验收不能由后端回归通过推定。

集成提交需附所用基线、接口变更、验证结果及未解决问题。数据或存储问题定位到对应服务/仓库层；规划输出、前端展示与共享业务契约分别由对应模块维护者处理。
