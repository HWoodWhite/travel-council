# Git 与 GitHub 协作流程（新手版）

## 一条最重要的规则

任何人都不要直接在 `main` 上开发。每张任务卡对应一个分支和一个 Pull Request；PR 合并后删除分支。

## 开工前先认领文件

在 GitHub Issue 或群公告中登记：

```text
负责人：成员 B
分支：feat/preference-form
允许修改：miniapp/src/pages/preference/**
预计完成：11 月 12 日
```

如果另一个任务也需要这些文件，先调整任务边界，不要让两人同时开始。必须修改公共文件时，由公共文件负责人代为修改，或等待当前 PR 合并后再开始。

## 第一次加入项目

```bash
git clone 仓库地址
cd travel-council
./scripts/setup.sh
```

## 每次开始新任务

```bash
git switch main
git pull origin main
git switch -c feat/功能英文名
```

例如：

```bash
git switch -c feat/member-preference-form
```

一个分支只做一件事。不要把“偏好表单、数据库、AI 提示词”放进同一个分支。

## 开发期间同步 main

如果任务超过一天，每天开始时执行：

```bash
git fetch origin
git merge origin/main
```

如果出现冲突，不要猜测该保留哪一边，也不要随意删除代码。把冲突文件名发给该文件负责人一起确认。

## 保存并推送

先只添加自己负责的文件：

```bash
git status
git add miniapp/src/pages/preference
git commit -m "feat: complete member preference form"
git push -u origin feat/member-preference-form
```

不要习惯性使用 `git add .`，它可能把其他人的临时文件、密钥或无关改动一起提交。

## 创建 Pull Request

PR 描述至少包含：

```text
完成内容：
修改文件：
输入与输出：
验证方法：
截图或测试结果：
未完成事项：
是否修改公共契约：否
```

PR 先由一名非作者成员检查，再由集成负责人合并。发现 PR 修改了任务范围之外的文件，应先退回整理。

## 推荐 GitHub 设置

在仓库 Settings → Branches 中为 `main` 添加保护规则：

- Require a pull request before merging。
- Require at least 1 approval。
- Require status checks to pass。
- Block force pushes。
- Block deletions。

再添加 `.github/CODEOWNERS`，让公共文件和模块自动请求正确负责人审查。等所有成员 GitHub 用户名确定后再填写实际账号。

示例：

```text
/docs/                         @集成负责人
/contracts/                    @集成负责人
/miniapp/src/pages/            @前端负责人
/backend/app/routers/          @后端负责人
/backend/app/agents/           @AI负责人
/backend/app/validators/       @规则负责人
/miniapp/src/types/contracts.ts @集成负责人 @后端负责人
```

## 推荐分支命名

- `feat/功能名`：新功能。
- `fix/问题名`：修复问题。
- `docs/文档名`：只改文档。
- `refactor/模块名`：只重构、不改变功能。
- `test/模块名`：补充测试。

## 集成负责人每天做什么

1. 看 GitHub Issues，确认没有文件范围重叠。
2. 优先检查小 PR，不让分支长期落后于 main。
3. 合并后在本地运行 `./scripts/check.sh`。
4. 通知依赖该模块的成员更新 main。
5. 接口变更时先更新 API 文档和示例，再安排前后端分别修改。

## 不要做的事

- 不要多人直接修改 `main`。
- 不要两个人同时承担同一个页面或同一个后端文件。
- 不要未经讨论修改公共类型和 API 字段。
- 不要提交 `.env`、API Key、密码或个人路径。
- 不要为了消除冲突而整段覆盖他人的代码。
- 不要把一周的改动积累到最后一天才合并。
