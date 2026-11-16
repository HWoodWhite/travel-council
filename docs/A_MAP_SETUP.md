# 高德Web服务配置与运行说明

适用范围：后端地点检索、详情补全、周边及交通查询。数据服务契约见[A_DELIVERY](A_DELIVERY.md)，规划和前端接入见[A_INTEGRATION](A_INTEGRATION.md)。官方目录初始化和离线读取不依赖地图Key。

## 1. 服务依赖与凭据

后端使用高德Web服务类型Key。应用及Key由项目账号按[官方申请说明](https://lbs.amap.com/api/webservice/guide/create-project/get-key)创建，服务平台选择“Web服务”；需要确认搜索、POI详情和路径规划权限。该Key不同于微信AppID或前端JS地图Key。

凭据配置在backend/.env或部署环境，不写入小程序、仓库、来源URL或日志。backend/.env不存在时从backend/.env.example复制；已有环境配置不覆盖。字段格式：

```dotenv
AMAP_WEB_SERVICE_KEY=<Web服务Key>
```

CLI及后端启动读取backend/.env，不覆盖已有进程环境变量。共享测试后端可统一配置Key，前端通过业务后端调用数据能力。

## 2. 项目预算与缓存

| 配置 | 默认值 | 约束 |
|---|---:|---|
| AMAP_SEARCH_DAILY_LIMIT | 100 | 本库每日搜索类请求尝试上限 |
| AMAP_SEARCH_MONTHLY_LIMIT | 1000 | 本库当月搜索类请求尝试上限 |
| AMAP_ROUTE_DAILY_LIMIT | 200 | 本库每日LBS类请求尝试上限 |
| AMAP_ROUTE_MONTHLY_LIMIT | 5000 | 本库当月LBS类请求尝试上限 |
| AMAP_REQUEST_INTERVAL | 0.55秒 | 同库请求间隔，配置不得低于0.5秒 |

网络及部分短暂HTTP失败最多尝试2次，重试计入预算。单客户端默认最多50次尝试；统一供数另有请求级上限。独立数据库、不同电脑和其他项目不共享本账本，项目计数不等于供应商实际计费量或账号费用封顶。

非空搜索缓存1小时、空结果5分钟、详情24小时、周边1小时。路线缓存同时核对方向、方式、日期、指定时间、实际导航坐标及1小时有效期；营业数据另按证据日期判断，缓存命中不延长证据有效期。

服务权限、免费额度、超量计费及许可要求以控制台、[官方定价](https://lbs.amap.com/upgrade)和[流量说明](https://lbs.amap.com/api/webservice/guide/tools/flowlevel)为准。程序不执行充值或购买。

## 3. 权限与连通性验证

命令从仓库根目录执行。Windows将Python路径改为backend/.venv/Scripts/python.exe。

```bash
backend/.venv/bin/python scripts/catalog.py map-check --city 广州
backend/.venv/bin/python scripts/prepare_data.py usage
```

map-check发起一次地点查询，不保存地点结果，但调用及重试计入预算。成功不代表其他产品均有权限；错误按Key、IP限制、服务权限、账号配额和网络逐项核对，异常输出不含Key。

完整供数验收写入独立库：

```bash
backend/.venv/bin/python scripts/check_planning_data.py --online
```

最多18次请求尝试，结果含实际失败、重试及缺失字段。验收范围和历史观测见[A_TEST_REPORT](A_TEST_REPORT.md)。

## 4. 数据采集与维护

按需采集，避免全城无界检索。示例参数应替换为实际城市、关键词和已确认ID。

```bash
backend/.venv/bin/python scripts/catalog.py amap-search --city 广州 --keyword 博物馆 --max-pages 1
backend/.venv/bin/python scripts/catalog.py sync-city --city 广州 --categories attraction,meal --max-pages 2
backend/.venv/bin/python scripts/catalog.py list --city 广州 --limit 20
backend/.venv/bin/python scripts/catalog.py enrich --poi-id '<目录ID>' --amap-id '<已核实高德ID>'
```

分页每页25条、每关键词最多8页/200条，不代表全城穷尽。sync-city支持attraction/museum/park/meal/hotel/transport六类，全部搜索成功后原子导入。详情补全要求显式核对相同场所，保留人工字段和原目录ID；不能将供应商人均消费当门票。

城市验收 `scripts/check_a.py --online` 默认三地六类、一页共最多18次尝试，含重试；预算耗尽时报告未完成，不宣称全部采集成功。--database位于子命令前，可指定独立数据库。

## 5. 交通查询

起终点必须为已有GCJ-02坐标的目录地点。支持walking、driving、transit；rail不提供独立列车时刻或余票。

```bash
backend/.venv/bin/python scripts/catalog.py amap-route --from-id '<起点ID>' --to-id '<终点ID>' --mode transit
backend/.venv/bin/python scripts/catalog.py route-matrix --ids '<ID1>,<ID2>,<ID3>' --modes transit,walking
```

公交可附--date YYYY-MM-DD和--time HH:mm；结果受城市、供应商数据及服务能力限制。步行/驾车仅提供查询时路网估算，不支持指定未来出发时刻。--refresh显式重查。

route-matrix默认查询相邻节点，--all-pairs查询全部有向点对，均受请求预算约束。使用预测时保留quality、observed_at、service_date、departure_time及实际导航位置；导航点不证明游客可入场。官方依据：[搜索](https://lbs.amap.com/api/webservice/guide/api-advanced/search)、[详情](https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch)、[路径规划](https://lbs.amap.com/api/webservice/guide/api/direction)。
