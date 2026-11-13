# A部分直接交付指南

本指南面向提交者和接收代码的组员。仓库为 `ljllynn126/travel-council`，A分支为 `feat/a-data-storage`。本分支已包含A实现及后续清理修正；以GitHub Desktop的History和实际PR为准。完整技术说明见 [A_DELIVERY](A_DELIVERY.md)。

## 1. 先把分支上传，组员才看得到

本地代码已经提交。GitHub Desktop显示“No local changes / 没有本地更改”是正常结果，不需要重新复制代码或再次创建提交。已经上传过的分支有后续修正时点击Push origin；已有PR会随分支更新，不需要重新创建。

1. 打开GitHub Desktop，左上角Current Repository选 `travel-council`。
2. 如果列表中没有这个仓库，选File → Add Local Repository，选择已有目录 `/Users/he/Documents/GitHub/travel-council`，再Add Repository。不要重新创建空仓库。
3. 顶部Current Branch选 `feat/a-data-storage`。
4. History里可看到A实现、交付文档及最新修正；确认Current Branch仍是A分支。
5. 点击Publish branch；如果分支已经上传过，点击Push origin。等待上传结束。
6. 若提示登录，在Desktop的Settings/Accounts中登录你自己的GitHub账号，完成浏览器授权后再试。
7. 若提示没有写入权限或要求创建fork，请仓库管理员检查你是否已被加入Collaborators且已接受邀请；先按小组共同仓库的方式解决权限。
8. 在浏览器打开下列分支链接，确认可以看到docs/A_DELIVERY.md及代码。链接只有上传成功后才可用，私有仓库需登录有权限的账号。

- [A分支代码](https://github.com/ljllynn126/travel-council/tree/feat/a-data-storage)
- [完整交付说明](https://github.com/ljllynn126/travel-council/blob/feat/a-data-storage/docs/A_DELIVERY.md)
- [本直接交付指南](https://github.com/ljllynn126/travel-council/blob/feat/a-data-storage/docs/A_SUBMIT_GUIDE.md)

Desktop上传/PR步骤参考[GitHub官方说明](https://docs.github.com/en/desktop/working-with-your-remote-repository-on-github-or-github-enterprise/creating-an-issue-or-pull-request-from-github-desktop)。

## 2. 创建草稿PR，先交付审查

分支上传后，组员已经能查看和拉取，不必等PR合并才开始了解A。PR是请小组审查、最终合入的入口。

1. 在Desktop点Preview Pull Request，再点Create Pull Request；或在仓库网页进入Pull requests → New pull request。
2. `compare` 选 `feat/a-data-storage`。
3. `base` 默认选 `main`。本PR依赖C的 [PR #1](https://github.com/ljllynn126/travel-council/pull/1)，如果C尚未合并，比较中暂时包含C基线是预期现象，应写明依赖并保留草稿。
4. 标题填写：`feat(A): complete planning data preparation and durable storage`。
5. 描述可复制下方“PR正文”；已创建PR时更新原描述即可。
6. 点Create pull request旁的下拉箭头，选择Create draft pull request，创建草稿。
7. 复制新PR的网址。不要把C的PR #1当成你新建的PR链接，不预设你的PR编号。
8. 发给C审查。C尚未合入时，也可由C将本草稿的比较基线临时改为 `feat/c-business-api`，只看A增量；最终合并目标需再确认回main。

请C先确认自己的PR合入方式：保留原提交的merge后，A与main的差异通常自然收敛；若C使用squash/rebase，需将A增量迁到新的main基线，避免重复包含C实现。这部分由C或熟悉Git的成员协助处理。A可以先发布、建草稿和交接，不需要为此暂停代码审查。此阶段不点击Merge pull request，不强制推送或覆盖main。

### PR正文

```text
提供有来源的地点与交通数据，并统一处理歧义、缺失和供应商失败。B可在C任务内调用PlanningDataService.prepare_for_run，取得地点、日期营业、分段交通和不可变证据包。未知不补0，地图估算不当作已核实事实。

交付5347条官方目录及资源哈希、筛选分页、按需高德查询、实体关联、字段时效、缓存预算、输入快照、事务修订号、数据库升级1–5及一致备份。本次精简将A文档收拢为4份，静态Schema改为按模型生成；修复了缺营业字段错误续期、导航坐标变化后缓存未失效，以及冲突关联被拒绝前可能覆盖地点三处问题，并将重试纳入城市验收请求上限。

当前后端109项回归通过；此前目录离线6项、供数离线4项/真实联网7项通过，历史失败保留在docs/A_TEST_REPORT.md。本次修正另已跑离线回归，未重复调用高德。真实模型、小程序和多人流程仍待共同联调。

依赖C的8f1e804/PR #1，请确认合入方式及A的基线。B看docs/A_DELIVERY.md第4–5节，C第6节，D第7节。C默认事实校验仍读目录，尚不自动消费冻结包，地图估算策略需共同确认。Key、个人数据库及本机报告不提交。
```

## 3. 复制这段群消息

先上传并创建PR，再把最后的占位内容换成你新建PR的实际链接：

> A部分的数据与持久化开发已完成本机验收，已上传到feat/a-data-storage。包含官方景区目录、按需高德查询、地点消歧、日期营业判断、分段交通、缺失/失败状态、缓存预算、任务证据及数据库升级/备份。后端109项测试、目录离线6项、供数离线4项/此前真实联网7项检查通过；缺少可靠票价、假日规则或预约信息时会明确返回未知或阻塞，不编造。
>
> 代码：https://github.com/ljllynn126/travel-council/tree/feat/a-data-storage
>
> 交付说明：https://github.com/ljllynn126/travel-council/blob/feat/a-data-storage/docs/A_DELIVERY.md
>
> 接入/复现：https://github.com/ljllynn126/travel-council/blob/feat/a-data-storage/docs/A_SUBMIT_GUIDE.md
>
> B请看交付说明第4–5节，接PlanningDataService.prepare_for_run和实际poi_id；C请看第6节，审查任务冻结、事务、迁移和事实校验接线；D请看第7节，接认证只读查询、空值、候选及来源展示。默认C校验仍读本地目录，地图估算如何纳入硬校验请B/C一起确认。
>
> 本分支依赖C的8f1e804，请C确认PR #1合并方式后审查A增量。官方快照在仓库中，个人Key和本机数据库不会随Git上传；本地复现按指南操作，实时地图需要各自后端配置或共用已配置的测试后端。真实模型、小程序及多人流程还需共同联调。
>
> 我的草稿PR：【替换为实际PR链接】

这是一份供本人复制的草稿，没有代发群消息。

## 4. 组员如何拿到代码继续开发

### 4.1 只查看代码和文档

直接打开上面的GitHub链接，无需下载新压缩包。主分支尚未合并时，应看 `feat/a-data-storage` 的内容；只看main可能看不到A。

### 4.2 已经克隆仓库的成员

1. 先把自己正在改的内容保存并提交到自己的开发分支。
2. 在GitHub Desktop打开同一仓库，点Fetch origin。
3. Current Branch中搜索并选择 `feat/a-data-storage`；已有该分支且有新提交时再点Pull origin。
4. 在VS Code打开原来的仓库目录，文件会随当前分支切换。不需要重新克隆。
5. 临时切到A分支用于阅读/验收；继续写自己的功能时，回自己的分支。准备合入A时请按下一段操作，不要把各人的改动直接提交到共享A分支。

只点Fetch origin不会把A自动合进自己的分支。若B/D需要立即用A开发，可在自己的已提交分支中选择合入 `feat/a-data-storage`；若尚未开始自己的分支，可从A创建自己的功能分支。已有复杂改动或冲突时由对应文件负责人一起处理。A最终合入main后，组员再把main合入自己的分支，而不是仅拉取main后以为自己的工作分支也已更新。

Desktop同步及分支合并入口参考[GitHub官方说明](https://docs.github.com/en/desktop/working-with-your-remote-repository-on-github-or-github-enterprise/syncing-your-branch-in-github-desktop)。数据库已升级的成员不要让未含A的旧代码写同一库；测试旧分支应另设数据库路径。

## 5. 组员本地验证的最短步骤

在VS Code打开仓库根目录，终端的当前目录应为travel-council。已有后端环境可跳过安装。

Mac首次安装（Python3.10以上，建议3.12）：

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
```

Windows PowerShell首次安装：

```powershell
py -3 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
```

随后Mac执行以下检查；Windows将Python路径换成 `backend/.venv/Scripts/python.exe`：

```bash
backend/.venv/bin/python scripts/check_a.py
backend/.venv/bin/python scripts/check_planning_data.py
backend/.venv/bin/python -m pytest backend/tests -q
```

预期分别为目录6项通过、离线供数4项通过、后端109项通过（有1项依赖弃用提示）。默认写独立.cache验收库，不修改已有旅行库，不需要高德Key。验收报告在各自电脑的.cache下生成，不会从Git下载。

## 6. 实时地图和正式开发库

### 6.1 配置地图Key

在VS Code的backend目录中打开 `.env`。文件不存在时复制 `.env.example`，已有文件则保留自己的其他配置。填写并保存：

```dotenv
AMAP_WEB_SERVICE_KEY=自己的Web服务Key
```

不要把实际Key填进 `.env.example`、群消息、PR或小程序。团队也可由一位成员维护配置了Key的测试后端；其他前端成员调用后端，不必每人都申请地图账号。申请步骤见 [A_MAP_SETUP](A_MAP_SETUP.md)。

明确联网验收：

```bash
backend/.venv/bin/python scripts/check_planning_data.py --online
```

它使用独立库，最多18次请求尝试，会消耗账号额度。数据、时长和网络状态随查询时间变化；故宫缺票价/日期依据而返回needs_data是预期结果，不应强改为ready。

### 6.2 给后端开发库初始化数据

离线检查默认只准备验收库，后端不会自动读取它。要为业务库准备官方目录和缺失种子：先确认 `.env` 中的 `TRAVEL_COUNCIL_DB_PATH`。若已经有旅行库，先执行备份：

```bash
backend/.venv/bin/python scripts/backup_db.py
```

未改数据库默认路径的成员执行：

```bash
backend/.venv/bin/python scripts/check_a.py --database backend/data/travel_council.db --report .cache/a-local-init.json
```

若配置了其他数据库路径，将 `--database` 替换成同一实际路径。该命令应用A升级并准备目录，不需要地图Key；初次没有数据库时可直接初始化。已有数据的官网同步/种子初始化保留补全字段。业务与任务仍需按C的入口创建，不手工伪造任务快照。

启动与微信/H5网络配置按README和C交接执行。官方目录随代码可重建，401条本机地图采集记录、7条本机复核关联、真实旅行库和个人Key不随Git上传；目录中的未知坐标/票价不会仅因拉代码就变成已核实数据。地图数据应按需查询，实体关联按交付文档维护。

## 7. 本次交付结束的判断

- GitHub分支能打开，交付说明能在网页阅读。
- 草稿PR已创建，描述写明C依赖。
- 群里发出实际分支、交付说明和新PR链接，B/C/D知道各自入口。
- 至少一位接收成员成功拉取并跑通离线检查。
- C确认合入顺序；真实模型、页面与多人联调按各人职责继续推进。

前三项完成即可把本次A成果交给小组审查；后两项用于接收确认和最终集成，不等于要求A一个人完成其他成员的功能。
