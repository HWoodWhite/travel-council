# 地图数据申请与配置：按步骤操作

全国官方景区目录不需要地图Key，已经真实下载并导入。坐标补全、餐饮/住宿搜索和公交/驾车路线需要你们自己的地图服务账号。以下选择当前已实现的高德Web服务。

2026-11-12，本机已完成Key配置，实际通过三地六类受控采集、五个场馆详情及步行/驾车/公交地铁查询（含跨城公交）。结果和复现命令见[真实接口验收记录](A_LIVE_TEST_REPORT.md)。每位组员的权限仍以自己的控制台和实际请求为准。

一键复现与备份：`backend/.venv/bin/python scripts/check_a.py`默认离线、独立验收库；加`--online`进行三地六类采集，默认最多18次请求；`scripts/backup_db.py`创建本机库一致性备份。具体使用见[A完成清单](A_COMPLETION_CHECKLIST.md)。

## 1. 申请Key

1. 打开[高德开放平台控制台](https://console.amap.com/)，注册或登录自己的开发者账号，按页面要求完成认证。
2. 进入“应用管理”，创建新应用，例如“智游plan课程项目”。
3. 在这个应用中添加Key，**服务平台选择“Web服务”**。这是Python后端使用的Key，与微信小程序AppID、前端JavaScript地图Key是不同配置。
4. 在控制台核对地点检索、POI详情和路径规划的服务权限及配额。不同账号、产品和套餐权限可能不同；如需开通或付费，先查看控制台当前说明再决定，不假定全部免费。
5. 复制Key，只保存在本机。官方步骤依据：[获取Key](https://lbs.amap.com/api/webservice/guide/create-project/get-key)。

## 2. 放进你电脑的项目

在VS Code打开项目根目录，展开backend目录。如果没有`.env`文件，可在终端执行下面一条；已有文件时会保留：

```bash
test -f backend/.env || cp backend/.env.example backend/.env
```

打开`backend/.env`，找到并填写这一项：

```dotenv
AMAP_WEB_SERVICE_KEY=这里替换成你自己的实际Key
```

保存即可。CLI会自动读取这份文件，无需把Key放进命令、群聊或截图。`.env`已经被Git忽略；`.env.example`保留空值。每位组员使用自己的本机配置，或按服务商账号权限约定使用团队配置。

## 3. 先验证一次地点查询

Mac在项目根目录执行：

```bash
backend/.venv/bin/python scripts/catalog.py map-check --city 广州
```

成功时输出`ok: true`和结果数量，不输出Key。这只验证一次实际地点查询，不代表其他产品权限也已通过。若提示缺Key，检查文件位置与变量名；若提示服务拒绝，检查账号权限、配额和控制台限制。本项目没有绕过授权的备用Key。

## 4. 采集实际城市数据

```bash
# 默认采景点、博物馆、公园、餐饮、酒店、地铁六类，每类最多8页
backend/.venv/bin/python scripts/catalog.py sync-city --city 广州

# 也可以先缩小到两类、两页，控制调用量
backend/.venv/bin/python scripts/catalog.py sync-city --city 广州 --categories attraction,meal --max-pages 2

# 查看有实际地图ID与坐标的结果；分页参数limit上限200
backend/.venv/bin/python scripts/catalog.py list --city 广州 --category meal --limit 20
```

单关键词最多200条是接口查询上限，不代表全城采全。需要更细覆盖时按区县或关键词分批，例如用实际行政区code限定范围；不同城市和账号的结果可能不同。六类各8页最多48次搜索请求；脚本有单次50请求预算和节流。

## 5. 查公交、驾车和步行路线

先从上一步结果选两个实际返回的地点ID，确认都有GCJ-02坐标，再替换下列占位值：

```bash
backend/.venv/bin/python scripts/catalog.py amap-route --from-id '实际起点ID' --to-id '实际终点ID' --mode transit
backend/.venv/bin/python scripts/catalog.py amap-route --from-id '实际起点ID' --to-id '实际终点ID' --mode driving
backend/.venv/bin/python scripts/catalog.py amap-route --from-id '实际起点ID' --to-id '实际终点ID' --mode walking
```

同一方式、出发日期及指定时间会优先读取1小时内的地图缓存；重查加`--refresh`。公交可加`--date YYYY-MM-DD --time HH:mm`，支持的范围以高德返回为准。步行/驾车只提供查询时路网估算，不承诺未来出发时段的实时路况。每条路线注明查询时间、数据提供方及预测性质，费用未知时不填0或用整车费用冒充人均费用。

对一天的若干地点，可按行程顺序查询相邻节点：

```bash
backend/.venv/bin/python scripts/catalog.py route-matrix --ids '实际ID1,实际ID2,实际ID3' --modes transit,walking
```

默认只查相邻节点；`--all-pairs`才查询所有有向点对，并受50次请求预算约束。不会对全国五千多个景区预生成两千多万条点对路线。

## 6. 把地图详情补到官方目录

从官方目录查询到`mct:...`，搜索地图后人工确认同一场所的`amap:...`，再执行：

```bash
backend/.venv/bin/python scripts/catalog.py enrich --poi-id '实际mct:ID' --amap-id '实际amap:ID'
```

这样保留原目录ID，补充坐标和营业原文。不会自动选择第一个同名搜索结果，也不会把地图的人均消费当门票。营业原文需按实际日期、假日及场馆公告核实后才能形成严格开放窗口。

## 7. 组员接入

B可使用`MapDataService(repository).refresh_city(...)`准备候选，使用`.route(...)`按实际行程查询与缓存；这些步骤放在规划worker中，不放进C的数据库事务。D通过现有只读目录接口看数据；C继续决定哪些预测可用于何种校验。不要直接把供应商Key传给小程序。

Windows把Python路径换为`backend\.venv\Scripts\python.exe`，其余CLI参数相同。更完整的接口与限制见[A交接](A_DATA_HANDOFF.md)和[数据源调研](A_DATA_SOURCES.md)。


## 8. 统一供数和调用预算（2026-11-13）

B优先使用PlanningDataService.prepare_for_run，传递C的context.run_id和冻结旅行范围内的请求；逐项处理歧义、缺失和失败，不能只取第一个结果。完整合同及代码见[A正式交付第4节](A_DELIVERY.md#4-b-的统一供数接口)。独立预览：

```bash
backend/.venv/bin/python scripts/prepare_data.py prepare contracts/examples/planning-data-request.json --online --output .cache/planning-preview.json
backend/.venv/bin/python scripts/prepare_data.py usage
backend/.venv/bin/python scripts/check_planning_data.py --online
```

先修改请求样例的日期。最后一条写独立验收库、最多18次尝试，验证两个库外地点、歧义、虚构景点、三种交通、周边、任务绑定及重连；供应商失败和缺失值保留在完整报告，不能把脚本检查通过当成预约/规划已经成功。

默认项目预算（backend/.env.example）：搜索每日100/月1000，LBS每日200/月5000，全局间隔0.55秒，最小0.5秒；最多2次尝试，重试计预算。仅共享同一SQLite的调用统一计数，独立电脑或独立验收库不共享此预算；不是高德账号账单或费用封顶，不会自动充值/购买。账号额度及收费以控制台、[官方定价](https://lbs.amap.com/upgrade)和[流量说明](https://lbs.amap.com/api/webservice/guide/tools/flowlevel)为准，不将个人学习减免等同于长期免费。

关键词非空缓存1小时、空结果5分钟，详情24小时，路线按方向/方式/服务日期/时间复用1小时，周边1小时。日期营业规则另有时效；同一任务相同请求的证据包不因缓存刷新而变化。需要重取证时显式增加revision。共享文件里不要保存Key或个人账号截图。
