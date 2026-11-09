# 系统结构

```text
微信小程序 / H5
  └─ services/api.ts
       └─ FastAPI
            ├─ 房间与成员接口
            ├─ Planner Agent（当前为 Mock）
            ├─ Validator（待开发）
            └─ 协商与投票（待开发）
                 └─ 数据库（待接入）
```

## 当前原则

1. 前端只通过 `services/api.ts` 请求数据。
2. 前后端共同使用 `contracts/` 中的字段。
3. Planner 必须返回结构化 JSON，不返回需要前端解析的 Markdown。
4. Validator 使用确定性程序检查约束，不让大模型负责精确计算。
5. 当前 Mock 数据用于让所有成员并行开发，后续逐模块替换。

## 模块负责人建议

| 模块 | 负责人 | 输入 | 输出 |
|---|---|---|---|
| 小程序与产品 | A | API 数据 | 页面与交互 |
| 后端与数据库 | B | HTTP 请求 | 统一 API |
| Planner | C | Trip + Preferences | Plan[] |
| Validator / Negotiator | D | Plan + Constraints | Conflict[] |
| 地图与地点内容 | E | TimelineNode[] | 地图、详情、灵感卡片 |

