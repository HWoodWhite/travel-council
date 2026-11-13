# A 模块交接入口

更新：2026-11-13。正式交付说明为 **[A_DELIVERY.md](A_DELIVERY.md)**，涵盖全部交付物、B/C/D接口、数据来源、数据库、真实验收及协作。本页保留为已有链接的入口。

A分支为feat/a-data-storage，基于C的8f1e804。数据/存储及统一供数的本机开发验收已完成；真实模型、正式页面、多人成品联调和远端合并继续由小组集成。未声称所有场所的全部事实都齐全。

| 对象 | 正式交付说明中的阅读位置 | 入口 |
|---|---|---|
| B | 第4–5节 | PlanningDataService.prepare_for_run(trip_id, run_id, request)；按status/issues处理歧义及缺失 |
| C | 第6节 | BusinessStore事务、输入快照、PlanningInput.run_id、本地facts_provider及估算政策 |
| D | 第7节 | 已认证/api/catalog/*；空值、分页、候选、来源和日期 |
| A维护 | 第8–10节 | prepare_data.py、catalog.py、backup_db.py |

关键约定：节点使用真实poi_id；同名不选第一项；未知不填0；地图交通标为估算；Key只在后端；外部请求不进入数据库事务。C默认事实校验仍读本地目录，尚未自动消费冻结供数包，地图预测不作为verified。

复现命令（仓库根目录）：

```bash
backend/.venv/bin/python scripts/check_a.py
backend/.venv/bin/python scripts/check_planning_data.py
backend/.venv/bin/python -m pytest backend/tests -q
# 配好自己的Key后显式联网，写独立验收库：
backend/.venv/bin/python scripts/check_planning_data.py --online
```

机器合同：contracts/planning-data-v1.schema.json；请求：contracts/examples/planning-data-request.json；真实字段样例：contracts/examples/planning-data-live-result.json。

其他材料：[完成清单](A_COMPLETION_CHECKLIST.md)、[测试记录](A_TEST_REPORT.md)、[历史地图验收](A_LIVE_TEST_REPORT.md)、[数据源](A_DATA_SOURCES.md)、[地图配置](A_MAP_SETUP.md)、[覆盖范围](A_DATA_COVERAGE.md)、[历史审计](A_SCENARIO_AUDIT.md)、[PR草稿](A_PR_DESCRIPTION.md)。
