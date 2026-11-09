# 数据字典

修改字段前，前端、后端和 Agent 负责人必须共同确认。

## Trip

| 字段 | 类型 | 含义 |
|---|---|---|
| id | string | 房间唯一 ID |
| title | string | 旅行名称 |
| start_date | string | 出发日期 |
| days | integer | 1–5 天 |
| status | enum | collecting/planning/negotiating/voting/confirmed |
| current_version | integer | 当前方案版本 |
| cities | CityStop[] | 城市顺序 |
| members | Member[] | 成员列表 |

## Plan

| 字段 | 类型 | 含义 |
|---|---|---|
| id | string | 方案 ID |
| trip_id | string | 所属旅行 |
| version | integer | 方案版本 |
| name | string | 方案名称 |
| score | integer | 0–100 综合评分 |
| estimated_cost_per_member | number | 人均估算费用 |
| pace | enum | relaxed/balanced/packed |
| warnings | string[] | 待协商或风险提示 |
| days | PlanDay[] | 每日行程 |

## TimelineNode

| 字段 | 类型 | 含义 |
|---|---|---|
| id | string | 节点 ID |
| type | enum | poi/intercity_transport/meal/rest |
| city | string | 当前城市标准名称 |
| title | string | 景点或交通名称 |
| start_time/end_time | string | HH:mm |
| estimated_cost | number | 预计费用 |
| description | string | 简介 |
| inspirations | InspirationLink[] | 小红书等灵感链接 |

