# A模块接入说明（B/D）

| 项目 | 内容 |
|---|---|
| 文档版本 / 日期 | 1.0 / 2026-11-13 |
| 适用对象 | 规划服务开发、前端开发、后端集成人员 |
| 交付分支 / 变更入口 | feat/a-data-storage / [PR #2](https://github.com/ljllynn126/travel-council/pull/2) |
| 业务后端基线 | 已包含8f1e804；既有接口参考[C_BACKEND_HANDOFF](C_BACKEND_HANDOFF.md) |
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

Windows使用 `py -3 -m venv backend/.venv`，后续Python路径改为 `backend/.venv/Scripts/python.exe`。

backend/.env不存在时从backend/.env.example复制；保留已有配置。开发登录使用AUTH_DEV_MODE=1。AMAP_WEB_SERVICE_KEY仅用于后端在线采集；PLANNING_PROVIDER留空时未配置规划器，真实生成返回503；mock仅用于固定模板业务联调。

数据库默认backend/data/travel_council.db。自定义TRAVEL_COUNCIL_DB_PATH建议采用绝对路径，使CLI与后端指向同一文件。

### 2.2 独立环境验证

```bash
backend/.venv/bin/python scripts/check_a.py
backend/.venv/bin/python scripts/check_planning_data.py
backend/.venv/bin/python -m pytest backend/tests -q
```

前两项默认使用.cache独立库，预期目录6项、供数4项检查通过。最近后端回归为109项通过，1项依赖弃用提示；详见测试报告。这些命令不要求地图Key。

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
- needs_data或unavailable保留问题归属；不可用模型编造值清除阻塞。ready仅表示本次必需数据齐备，仍须业务校验。
- 将实际地点ID写入Plan.nodes的poi_id，保留sources、quality、日期及缺失提示。给模型的结构化数据可用model_dump(mode="json")。
- 同任务同请求返回原包；显式重新取证增加revision。业务版本、存储修订号和取证revision分别管理。

完整参数、限制与issues定义见[A_DELIVERY第4节](A_DELIVERY.md#4-内部规划供数契约)。请求样例位于contracts/examples/planning-data-request.json，日期需匹配实际任务。

### 3.3 事实校验边界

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
| null价格/耗时/城市/地址 | 显示“尚未核实”，不转换为0，不填造文字 |
| 营业[] / unknown | 区分明确关闭与未核实；显示适用日期 |
| quality=estimated / provider_reported | 明确标识预测或供应商报告，显示来源及观察日期 |
| 无坐标 | 不生成地图标记或假导航位置 |
| 地点歧义 | 使用名称、城市/区县、地址和类别区分；明确选择后按业务决策链路提交 |
| 周边distance_meters | 标注直线距离；不能作为步行路径或无障碍证明 |
| 原始公交start_time/end_time | 可能为供应商HHmm字符串，缺失为null；不直接当实际班次保证 |
| issues | blocking项要求处理；非阻塞项保留提示，不隐藏局部失败 |

鉴权失败401按现有登录处理；参数错误422、地点不存在404保留接口语义。成员隐私需求、planning_input_snapshots与planning_data_bundles不作为公开前端接口返回。

## 5. 联调与接收标准

| 阶段 | 操作 | 通过条件 |
|---|---|---|
| 环境 | 独立库初始化、离线检查、服务启动及认证 | 记录所用提交、Python版本、检查输出；目录可读且无密钥暴露 |
| 数据 | 已知地点、库外地点、歧义名、虚构名及缺字段 | 状态与问题准确，明确选择后使用真实ID，不编造空字段 |
| 规划 | 合法任务内取证、同请求重放、Plan返回及校验 | 包绑定正确，无重复取证覆盖；poi_id可查；状态和版本由业务层管理 |
| 前端 | 分页、候选、未知值、营业关闭、预测与请求失败 | 页面与字段语义一致，业务权限不被绕过 |
| 业务 | 至少3位测试成员加入、提交需求、V1、反馈、V2、确认、重启读取 | 计划、反馈、历史和确认可读；Mock与真实模型分别记录结果 |

在线验收须配置后端Key，执行 `backend/.venv/bin/python scripts/check_planning_data.py --online`，最多18次尝试。结果按查询日期及供应商实际返回判断，不要求复现固定分钟数。真实模型、正式小程序/真机及多人联合验收未包含在现有109项后端回归结论中。

集成提交需附所用基线、接口变更、验证结果及未解决问题。数据或存储问题定位到对应服务/仓库层；规划输出、前端展示与共享业务契约分别由对应模块维护者处理。
