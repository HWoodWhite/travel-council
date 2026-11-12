# A 模块：数据与数据库交接

本模块基于 C 的 `feat/c-business-api` 提交 `8f1e804` 开发，A 分支为 `feat/a-data-storage`。保留 C 的业务状态 JSON 和 `BusinessStore.transaction(trip_id)`，新增可重复升级、任务输入快照、地点/交通目录、导入查询及事实适配。代码不包含真实 AI；前端仍由 D 接入。

2026-11-13补充：当前是数据与存储基础增量，尚未形成通用Agent供数闭环。库外景点、名称歧义、无法匹配名称、日期营业事实、交通失败及剩余必做项见[A场景审计](A_SCENARIO_AUDIT.md)。

现已实际联网下载并导入5347条文旅部景区目录，不再依赖7条细化样本作为唯一数据。已实现六类城市采集、详情补全、步行/公交/驾车及1小时路线缓存；本机Key已通过广州/佛山/顺德六类受控采集（401条独立高德ID）、五个场馆详情及五条路线查询，包含两段跨城市标签的公交线路。A本机完成情况及提交步骤见[A完成清单](A_COMPLETION_CHECKLIST.md)。详情见[真实接口验收](A_LIVE_TEST_REPORT.md)、[数据源调研](A_DATA_SOURCES.md)和[Key申请配置](A_MAP_SETUP.md)。

## 1. 完成内容

- 地点和交通统一模型，包含稳定 ID、币种/时间单位、来源、核实日期、有效期及未知值。
- JSON 整批原子导入；地点 ID、路线起终点+方式为唯一键，重复导入更新已有记录。
- 按城市分页查询地点、读取单地点、查询有方向的交通路线。
- 供 B 使用的 Python 查询入口和供 D/C 使用的只读认证 HTTP 接口。
- 可选高德分页/六类地点采集及步行、驾车、公交地铁路线采集，限定请求超时、转换秒/分钟、保留预测属性并隐藏 Key。
- 供 C 使用的本地 `facts_provider`，不在规划校验时请求外部网络。
- 版本化数据库升级，兼容 E 的旧用户表和 C 的原始 `trip_business_state` JSON。
- 新任务的输入快照与任务、旅行状态在同一事务落库；worker 从快照获取输入。
- 存储修订号、按预期修订号写入、幂等记录查询、数据库错误整体回滚、嵌套写入保护。
- 测试与小范围真实样本。范围及缺失值见 [数据覆盖说明](A_DATA_COVERAGE.md)。

## 2. 本机运行

本次已在项目 `backend/.venv` 安装后端依赖，使用 Python 3.12；这是本机环境，不会提交到 Git。组员在自己的 Python 3.10+（建议和 C 一致使用 3.12）环境中安装 `backend/requirements.txt` 即可。以下命令从仓库根目录执行。

```bash
# 首次安装；已有 .venv 时跳过创建。python3 必须是 3.10+。
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt

# 初始化/升级数据库并导入样本；重复运行不会增加重复记录
backend/.venv/bin/python scripts/catalog.py import backend/data/catalog/guangfo_seed.json
backend/.venv/bin/python scripts/catalog.py import backend/data/catalog/official_mct.json.gz

# 查询实际覆盖，或联网更新官方目录
backend/.venv/bin/python scripts/catalog.py coverage
backend/.venv/bin/python scripts/catalog.py sync-official

# 查看广州地点
backend/.venv/bin/python scripts/catalog.py list --city 广州

# 启动后端，用浏览器访问 /docs
AUTH_DEV_MODE=1 PLANNING_PROVIDER=mock backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

启动后访问 <http://127.0.0.1:8000/docs>，用原有开发登录获取 token 并 Authorize，然后查找 `catalog` 分类。生成流程的操作样例仍参照 [C 的交接](C_BACKEND_HANDOFF.md)。Mock 的 2099 年测试日期不会被误认为已核实营业时间。

Windows 对应 Python 命令使用 `backend\.venv\Scripts\python.exe`，设置环境变量使用 PowerShell 的 `$env:AUTH_DEV_MODE="1"` 等写法。

数据库默认是 `backend/data/travel_council.db`。CLI支持`--database 路径`或继承`TRAVEL_COUNCIL_DB_PATH`，并自动读取`backend/.env`（不覆盖已有进程环境变量）。例如下述命令只操作独立演示库：

```bash
backend/.venv/bin/python scripts/catalog.py --database .cache/a-demo.db import backend/data/catalog/guangfo_seed.json
```

## 3. B：地点和交通查询

```python
from app.services.catalog_service import catalog_service

pois = catalog_service.catalog.list_pois("广州", limit=100, offset=0)
official = catalog_service.catalog.list_pois(province="广东", keyword="丹霞", limit=100)
poi = catalog_service.catalog.get_poi("sd-qinghui-garden")
routes = catalog_service.catalog.get_routes(
    "sd-daliang-station", "sd-qinghui-garden", mode="walking"
)
```

这些方法返回 Pydantic 对象；给模型的输入可用 `model_dump(mode="json")` 转换。B 必须主动获取候选地点和交通，现有 `PlanningInput` 不会自动携带整个目录。地点 ID 应写入输出节点的 `poi_id`，例如 `sd-qinghui-garden`，不要只用模型编造的名称关联事实。

城市查询采用精确标签匹配。地图返回的“广州市”规范为“广州”，顺德区沿用项目的“顺德”标签；官方目录中城市无法确认的保留null，可按地区和关键词搜索，不补造城市。查询按稳定ID排序；目录超过100条时按offset分页。

`city/address/ticket_cny=null`表示未知。`suggested_minutes`是项目建议，并非官方保证。路线方向、方式与出发日期须匹配；耗时分钟，费用CNY人均。实时查询所得地图预测不等于实测通行保证。

B可以显式使用`MapDataService(repository).refresh_city(city)`准备带坐标的候选，使用`.route(origin_id,destination_id,mode=...,service_date=...,departure_time=...)`查询/缓存交通。应在worker内执行外部请求，不能放进数据库事务。预算不足或Key未配置时明确失败，不自动编造坐标和时间。后端入口与CLI均读取本机`backend/.env`，不覆盖已有进程变量。

## 4. C：事实数据及存储

`main.py` 已注册：

```python
business_service.facts_provider = catalog_service.facts_for_plan
```

事实加载函数继续采用 `(trip, plan) -> ValidationFacts`。按实际日期解析周历和特殊日期；只向 Validator 提供有效期内的数据。样本时间窗口的有效期是项目维护策略，不是场馆对未来的承诺。日期未知、过期、城市或时区不匹配时保留未知；closed 使用空数组。

地点的 `walking_minutes` 未知时不填 0。交通只有存在唯一方式、质量 `verified`、并在有效期内才进入 `facts.legs`；`estimated/unknown` 可供 B 规划参考，但不会静默通过 C 的硬校验。当前 Plan 没有交通方式字段，多种方式并存时暂不自动选择。

`last_entry` 已保存在目录，但 C 现有 `PlaceFacts` 只支持营业窗口，尚不能独立校验停止入场时间；D 应显示提示，B 在排程时遵守，C 后续可扩展校验模型。馆内具体楼层、预约余量、临时关闭、饮食/无障碍等也不能由营业窗口证明。

存储 API：

```python
from app.services.business_service import business_store

trip, state, storage_revision = business_store.read(trip_id)
plan = business_store.get_plan_version(trip_id, version=1)  # 不传版本取当前
run = business_store.get_run_by_request_id(trip_id, request_id)
snapshot = business_store.get_input_snapshot(trip_id, run_id)

with business_store.transaction(trip_id, expected_revision=storage_revision) as (trip, state):
    # 由 C 决定哪些字段可以改变；退出时一次提交或回滚。
    ...
```

上述都是内部存储方法，不代替 HTTP 权限判断。输入快照包含成员原始需求，不得直接返回前端或公开展示。

存储修订号、AI version、manual_revision 是三个不同概念。C 的原有业务版本检查继续有效；存储 `expected_revision` 是可选的底层条件写入，冲突抛出 `StorageConflictError`，调用者刷新后再决策。一次事务里使用当前 connection 执行 SQL；调用 `save_trip/save_preference` 等另开事务的方法会立即报错，并整体回滚。

每个新 run 在创建时保存 `trip/preferences/previous_plan/feedback/decisions`、基础/目标版本和未提交成员 ID。首次强制生成的缺失需求有记录；V2/V3 只保存对应上一版成员反馈。原业务 JSON 保存的版本、反馈、协商、确认、人工历史及任务状态继续完整保留。

C 的 `BusinessService._context` 有一处必要适配：优先读取输入快照。升级前的旧任务没有可证明的历史输入，不回填虚构快照；原有重启中断处理及新 request_id 重试策略继续沿用。

## 5. D：HTTP 接口

均需 `Authorization: Bearer <token>`：

| 方法与路径 | 用途 |
|---|---|
| `GET /api/catalog/pois?city=广州&limit=100&offset=0` | 按城市分页查地点；limit 上限 200 |
| `GET /api/catalog/pois?province=广东&keyword=丹霞&category=attraction` | 地区、名称关键词和类型组合查询 |
| `GET /api/catalog/coverage` | 实际数量、地区分布、坐标完整度及地图配置状态；不返回Key |
| `GET /api/catalog/pois/{poi_id}` | 单地点；不存在为 404 |
| `GET /api/catalog/routes?from_poi_id=...&to_poi_id=...&mode=walking` | 查询路线；mode 可省略，空数组代表未收录 |

无公共写接口。页面显示 `sources/notes/quality` 和未知值；不要把 null 显示为 0 元或 0 分钟。D 的正式任务、反馈和确认接口不变。

## 6. 可选高德采集

需要团队自己申请有相应服务权限的 Web 服务 Key，放在本机环境变量 `AMAP_WEB_SERVICE_KEY` 或 `backend/.env`。不把 Key 写进小程序或提交到 Git。2026-11-12本机Key已实际通过三地六类地点采集、五个场馆POI详情及三种交通方式（含跨城公交）验收；其他组员仍需配置自己的环境并验证权限，结果见[真实接口验收](A_LIVE_TEST_REPORT.md)。

```bash
# 在已设置本机 AMAP_WEB_SERVICE_KEY 的终端执行
backend/.venv/bin/python scripts/catalog.py amap-search --city 广州 --keyword 博物馆

# 从查询结果中选两个实际返回且不同的 amap:ID，替换占位值
backend/.venv/bin/python scripts/catalog.py amap-walk --from-id 'amap:起点ID' --to-id 'amap:终点ID'
```

搜索分页每页25条，每关键词最多8页/200条，不能声称全城采全；供应商ID使用`amap:`命名空间。已扩展`sync-city`六类采集、POI2.0详情、步行/公交/驾车和有预算限制的小规模矩阵；具体命令见地图配置文档。地图路线默认缓存1小时，核对方式及出发日期，仍标为estimated。未知门票不由人均消费猜测。HTTP超时10秒，单次默认50请求预算和节流；城市批量采集失败不提交半批数据。

不同来源的同一地点可能拥有不同ID，需人工核对。`enrich`可在明确匹配后把地图字段补到原目录ID，保留已有门票等人工字段；城市重新采集也会保留精修字段。普通JSON整批导入仍是按ID整条替换，维护人员应先审阅差异。原始营业文字不会自动转为可严格校验的周历。

## 7. 升级与协作顺序

初始化在 `SQLiteRepository` 中执行现有基础表兼容处理，然后按 `schema_migrations` 升级 A/C 扩展。没有拆散或删除 C 的业务 JSON；旧版本/反馈仍按原契约读取。升级前执行`backend/.venv/bin/python scripts/backup_db.py`创建SQLite一致性备份；若采用手工复制，则先停止后端再复制，升级失败不删除数据库，保留报错定位。

升级后的库请搭配A代码使用。C旧分支的原始INSERT没有显式列名，无法向新增revision列后的表写入；如需切回未升级代码测试，请使用另一条 `TRAVEL_COUNCIL_DB_PATH`，不要将已升级库交给旧代码写入。

仍沿用课程本机单 worker 部署。SQLite 写事务和修订号已测试跨连接冲突，但 C 的任务调度、成员规则等尚未完成多进程协调，不能据此声称多实例生产部署已支持。

建议先审查合并 C 的 PR #1，再把 A 的分支提交到 main 的 PR 中审查。当前 A 分支包含 C 基线：若 C 使用普通 merge/保留原提交，合入后的 main 可直接作为 A PR 的比较基线；若 C 被 squash/rebase，需把 A 的提交 cherry-pick 到更新后的 main 新分支，避免把 C 的代码重复算作 A 的改动。A 的 PR 文字草稿见 [PR 描述](A_PR_DESCRIPTION.md)。

共享文件调整只有数据库层、`main.py` 装配和 `_context` 的快照读取。没有改前端、AI Agent、业务权限与 Validator 规则。B/C/D 可按各节入口分别对接；跨字段调整先在 PR 中说明。
