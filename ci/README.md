# CI 配置

`github-actions-tests.yml` 是 GitHub Actions 示例工作流。

启用：

```bash
mkdir -p .github/workflows
cp ci/github-actions-tests.yml .github/workflows/tests.yml
git add .github/workflows/tests.yml
git commit -m "ci: enable tests workflow"
git push
```

它会运行：

- `python -m unittest discover -s tests -v`
- Python / JS / shell 语法检查
- 明显的凭证模式扫描
