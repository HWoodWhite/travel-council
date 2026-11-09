# API 约定

本地地址：`http://127.0.0.1:8000`

后端启动后，打开 `/docs` 可以直接查看和试用接口。

## 通用规则

- 日期：`YYYY-MM-DD`
- 时间：`HH:mm`，24 小时制
- 时长：分钟
- 金额：人民币元
- 字段名：英文小写加下划线
- 无数据：使用 `null` 或空数组，不使用空字符串代替数字
- 错误：使用 HTTP 状态码和 `{ "detail": "错误原因" }`

## GET /health

检查后端是否运行。

## GET /api/trips/{trip_id}

获取旅行、城市和成员状态。

当前演示 ID：`demo-trip`。

## POST /api/trips/{trip_id}/generate

生成两套候选方案。当前返回固定 Mock 数据，Planner 负责人以后在此处接入真实实现。

## GET /api/trips/{trip_id}/plans

获取当前版本的候选方案。

## 待开发接口

- `POST /api/trips`：创建房间
- `POST /api/trips/{id}/members`：加入成员
- `PUT /api/trips/{id}/preferences/{member_id}`：提交需求
- `POST /api/trips/{id}/resolve`：提交协商选择
- `POST /api/trips/{id}/vote`：投票
- `POST /api/trips/{id}/confirm`：确认方案

