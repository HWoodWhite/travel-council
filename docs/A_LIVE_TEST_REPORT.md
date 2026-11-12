# A模块真实接口验收记录

日期：2026-11-12，Asia/Shanghai。分支：`feat/a-data-storage`。使用本机`backend/.env`中的高德Web服务Key；报告、命令输出和浏览器页面不包含Key或登录令牌。

## 实际结果

真实地图和存储检查共**10/10通过**，自动测试为**74 passed、1 warning**，浏览器执行的本机HTTP检查为**4/4通过**。这些是后端数据能力的小范围验收，正式微信小程序页面和多人联调仍由小组继续完成。

| 真实检查 | 观察到的结果 |
|---|---|
| Key与地点搜索 | `map-check --city 广州`成功，单次请求返回25条地点 |
| 官方目录导入 | 独立测试库导入5347条文旅部目录 |
| 地图地点保存 | 广东省博物馆、广州图书馆真实坐标和供应商ID保存成功；随后补入陈家祠堂 |
| 重复导入 | 初始阶段记录数5349→5349，没有增加重复记录 |
| 步行：广东省博物馆→广州图书馆 | 345米，5分钟，0元/人 |
| 驾车：广东省博物馆→广州图书馆 | 469米，3分钟，费用未知 |
| 公交地铁：广东省博物馆→陈家祠堂 | 10654米，47分钟，返回票价4元/人，其中步行27分钟 |
| 路线缓存 | 再查相同步行路线，新增外部请求0次 |
| POI 2.0详情 | 成功获得省博营业时间原文；没有将人均消费当作门票 |
| 持久化 | 关闭连接后重新读取地点与已保存路线成功 |

路线是高德在查询时返回的首个方案，`quality=estimated`，不保证未来交通、最终票价或到达时间。营业时间原文也需结合场馆公告核实。查询窗口约为19:26–19:30。

首次查询省博→图书馆公交时发生请求/响应失败；随后检查返回成功状态但无公交方案。保留此情况，再选距离更远的陈家祠堂验证公交成功，没有用自编路线补空。真实验收没有覆盖六类城市批量采集、全国所有景区、跨城市公交或指定未来日期和时间的账号支持。

## 浏览器中亲自运行的检查

本机临时测试页：<http://127.0.0.1:8010/local-tests>，接口文档：<http://127.0.0.1:8010/docs>。测试页在本机演示服务运行期间可访问，没有发布到外网。左侧显示本次真实地图检查记录；“运行这4组小测试／再运行一次”按钮重新调用本机后端，不会再次请求高德：

1. `GET /health`检查服务状态。
2. `POST /api/auth/wechat`执行开发模式登录；这不代表真实微信登录已验收。
3. 带认证查询广东“丹霞”景区，显示“韶关市仁化县丹霞山景区”、5A及官方来源。
4. 创建“A模块可见测试”旅行，再按ID读取，确认保存结果一致。

浏览器实际点击后显示4/4通过。每次重跑会向独立测试库新增一条测试旅行。测试日期2099年仅用于存储流程，不代表已查询该日期的场馆开放或交通。

地图与页面演示均使用`.cache/map-verification.db`；最终有5347条官方目录、3条地图地点及3条地图路线。没有向默认旅行库导入本次地图测试记录。临时页面、数据库、原始检查JSON及JUnit结果均位于Git忽略的`.cache`，不会随代码推送；本报告可交给组员审阅。演示服务关闭后，按下面命令可重新验证核心能力。

## 可复现的小测试

在项目根目录执行，确保本机环境已经按[A_MAP_SETUP](A_MAP_SETUP.md)安装依赖、配置Key。`--database`必须写在子命令前面；下面使用新的独立测试路径。

```bash
# 不依赖地图Key的全部后端测试
backend/.venv/bin/python -m pytest backend/tests -q

# 只用一次高德请求检查Key，不打印Key
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db map-check --city 广州

# 导入已保存的官方快照，不会重新下载全国目录
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db import backend/data/catalog/official_mct.json.gz

# 真实搜索并保存候选，每个关键词最多查一页
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-search --city 广州 --keyword 广东省博物馆 --max-pages 1
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-search --city 广州 --keyword 广州图书馆 --max-pages 1
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-search --city 广州 --keyword 陈家祠 --max-pages 1
```

本次确认的真实ID：省博`amap:B00140U6L3`，图书馆`amap:B00141JGVW`，陈家祠堂`amap:B00140H88E`。未来搜索结果可能变化，先核对实际名称、地址与ID，再查路线：

```bash
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-route --from-id amap:B00140U6L3 --to-id amap:B00141JGVW --mode walking
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-route --from-id amap:B00140U6L3 --to-id amap:B00141JGVW --mode driving
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-route --from-id amap:B00140U6L3 --to-id amap:B00140H88E --mode transit

# 立刻再查相同步行路线会优先读1小时内缓存；--refresh才强制重查
backend/.venv/bin/python scripts/catalog.py --database .cache/recheck.db amap-route --from-id amap:B00140U6L3 --to-id amap:B00141JGVW --mode walking
```

对B：可对照真实候选及路线返回接入规划worker，保留未知值和预测性质。对C：目录存储、缓存和现有业务接口已做回归，但地图估算不会自动作为严格校验通过的证据。对D：用只读目录API接页面；本机测试页用于验收，正式小程序页面尚需对接。
