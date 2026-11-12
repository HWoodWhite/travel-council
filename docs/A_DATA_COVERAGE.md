# A 数据覆盖与来源

当前已真实联网同步并导入文化和旅游部目录：5349条原始记录，去重为5347条，包含359条5A、3646条4A、1342条3A，覆盖32个地区标签（含兵团），广东225条。3533条可从官方文字匹配城市，其余城市保持未知。目录没有坐标、街道和营业时间，未虚构补齐。数据与资源校验记录在 `official_mct.json.gz` 和 `official_mct.manifest.json`。

另保留下面7条逐场馆细化样本及3条交通样本。默认本机库共5354条目录记录；不同来源的同一实体仍需人工对齐ID，因此不能把5354解释为5354个已完成跨来源实体消歧的场所。完整来源、类似项目调研和地图接入见 [数据源调研](A_DATA_SOURCES.md)，Key申请见 [地图配置](A_MAP_SETUP.md)。

## 逐场馆细化样本

核实日期：2026-11-12。样本文件：`backend/data/catalog/guangfo_seed.json`。手工核对官方页面后整理为事实字段，不复制网页全文或图片。

以下只是细化样本，不是完整数据源。餐饮、住宿和实时交通由已实现的地图接口按需查询；本机Key已在独立测试库验证广州三个地点和三条地图路线，见[真实接口验收](A_LIVE_TEST_REPORT.md)。默认开发库尚未批量填充餐饮、住宿等供应商数据。目录为空或关键值未知时，应由B/C提示缺数据或更换安排。

| ID | 内容 | 已核对及缺失 |
|---|---|---|
| `gz-gd-museum` | 广东省博物馆 | 地址、基本参观免费、周一闭馆、开放09:00–17:00、16:00停止入场；需预约，特展另收费 |
| `gz-chen-clan` | 陈家祠 | 官方名称、街道地址、09:00–17:30及17:00停止售票/入场；现行票价、完整周历未知，未自动填入周历 |
| `gz-library` | 广州图书馆 | 地址、基础服务免费、通常开放楼层09:00–21:00、周三闭馆；其他楼层/假日另行安排 |
| `fs-ancestral-temple` | 佛山市祖庙博物馆 | 地址、周一至周日08:30–18:00、17:30停止售票；现行票价未知 |
| `sd-qinghui-garden` | 清晖园博物馆 | 地址、常规票15元、09:00–17:30、17:00停止进园；优惠须核实个人资格 |
| `sd-daliang-station` | 大良钟楼站E口 | 馆方交通指南中的换乘/步行锚点；首末班车、票价未知 |
| `sd-beijiao-park-station` | 北滘公园站 | 馆方确认的换乘锚点；运营时间、站内步行未知 |

数据来源：

- [广东省博物馆官网](https://www.gdmuseum.org.cn/)及[预约须知](https://www.gdmuseum.org.cn/col88/index)。
- [广东民间工艺博物馆官网](https://www.gzcjc.com.cn/)。
- [广州图书馆楼层开放表](https://www.gzlib.org.cn/opentime/index.jhtml)、[地址与服务简介](https://www.gzlib.org.cn/dfservprofile/index.jhtml)、[周三闭馆说明](https://www.gzlib.org.cn/bunotice/222066.jhtml)、[免费服务承诺](https://www.gzlib.org.cn/index/comContent.jspx?channelId=5161&contentId=215064&page=adimension_)。
- [祖庙博物馆参观信息，粤港澳文旅资讯网](https://www.prdculture.org.cn/ygawlzxw/bwgk/202406/cb17525b38e14e35a978608ec7428b4e.shtml)，页面注明来源为该馆。
- [清晖园官方票务与交通指南](https://www.sdqinghuiyuan.cn/list/foldId/24/tid/26.html)。页面保留2024年落款，本次与[官网首页](https://www.sdqinghuiyuan.cn/index.php)核对；不将页面落款当作实时更新日期。

交通样本：大良钟楼E口与清晖园之间双向步行记录。官方只提供站口到园区约450米；项目按每分钟60米向上取整得到8分钟，明确标记 estimated。返程按原路估算，不是单独测量。北滘公园至大良钟楼的地铁3号线连通关系来自馆方，耗时/票价/步行保持未知。三条均不作为“已核实交通耗时”传给 Validator。

营业周历及交通样本的维护有效期是2026-11-12至2026-12-12，采用30天内复核的项目策略，**不是官网保证有效到12月12日**。超出有效期或维护逾期，事实加载返回未知。节假日及临时公告优先，应在复核后填入 `exceptions`；2099年的 Mock 行程不会套用当前周历。

游玩时长是人工规划建议；坐标、馆内步行量未核实，保持 null。停止入场、预约余量、特展票和楼层限制不能由当前 Validator 完整证明，详见交接限制。费用仅CNY人均，不做币种换算。

后续扩展：按组内演示需求继续核实地点、补充公交/城际交通；或用已实现的高德采集入口查询实际坐标和步行预测。供应商接口依据为[地点搜索](https://lbs.amap.com/api/webservice/guide/api-advanced/search)和[路径规划](https://lbs.amap.com/api/webservice/guide/api/direction)，需团队自己的服务权限与Key，尚未进行真实账户验收。
