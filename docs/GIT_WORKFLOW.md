# Git 协作流程（新手版）

## 第一次加入项目

```bash
git clone 仓库地址
cd travel-council
./scripts/setup.sh
```

## 每次开始工作

```bash
git switch main
git pull
git switch -c feat/你的功能英文名
```

示例：

```bash
git switch -c feat/member-preference-form
```

## 保存自己的修改

```bash
git status
git add 你修改的文件
git commit -m "feat: 完成成员偏好表单"
git push -u origin feat/member-preference-form
```

然后在 GitHub 创建 Pull Request，请另一名成员检查后再合并。

## 分支命名

- `feat/功能名`：新功能
- `fix/问题名`：修复问题
- `docs/文档名`：只改文档

## 不要做的事

- 不要五个人都直接修改 `main`。
- 不要提交 `.env`、API Key 或密码。
- 不要未经讨论修改公共字段。
- 不要把所有修改积累到第六天才合并。
- 遇到冲突不要随意删除别人的代码，先在群里确认。

