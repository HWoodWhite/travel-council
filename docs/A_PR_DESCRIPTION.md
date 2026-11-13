# PR标题

feat(A): complete planning data preparation and durable storage

# PR正文

为指定城市/地点准备有来源的数据，统一处理歧义、缺失和供应商失败。B在C创建的任务内调用PlanningDataService.prepare_for_run，取得地点、日期营业、分段交通及不可变证据包；相同请求重放保留原包，不重新取证。ready、needs_clarification、needs_data、unavailable区分处理，未知不补0，地图预测不升级为已核实事实。

交付5347条官方景区目录及资源哈希、原子导入/分页查询、高德搜索/详情/周边/三种交通、实体关联、字段时效、缓存及同库调用预算。保留C业务JSON和权限/校验规则，提供升级1–5、输入快照、storage revision、原子回滚及一致性备份。PlanningInput增加可选run_id，worker继续读取冻结输入。

验证：Python3.12后端105项通过、1项依赖弃用提示；目录离线6项、供数离线4项/在线7项通过。最终真实联网11次尝试包含1次网络失败后有限重试；故宫/天安门及步行/驾车/公交成功，长隆保持歧义，虚构景点不误配公司。故宫假日/票价不足返回needs_data，历史失败保留。前端未改，未宣称真实模型或微信真机多人流程已验收。

依赖C的8f1e804，请先确认PR #1合入方式。若squash/rebase，把A提交迁移到更新后的main；旧C代码不要写已升级库。Key、数据库、账号截图、成员快照及本机验收文件不提交。

B接供数及实际poi_id；C审查冻结/事务和facts_provider，当前默认校验仍读目录，不自动消费供数包，地图估算政策需共同确认；D同步可空字段和认证只读查询，显示来源、日期和预测。正式交付说明docs/A_DELIVERY.md，机器合同contracts/planning-data-v1.schema.json。

# 可自行发送的群消息

以下为草稿，未代发：

> A的数据与持久化开发已完成本机验收，分支feat/a-data-storage，依赖C的8f1e804。已补齐统一供数：库外搜索、歧义选择、日期营业、分段交通、缺失/失败状态、缓存预算和任务证据保存。后端105项测试、目录6项、供数离线4项/在线7项检查通过；缺可靠票价/日期规则会明确阻塞。请看docs/A_DELIVERY.md：B第4节、C第6节、D第7节。请C确认PR合并方式后审查A增量，大家再做真实模型及小程序多人联调。
