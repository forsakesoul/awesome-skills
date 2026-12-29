# 参与贡献

[首页](README.zh-CN.md) · [English](CONTRIBUTING.md)

## 仓库结构

每个 skill 独占一个顶层目录，方便直接建立软链接。`SKILL.md` 的 YAML 前置元数据必须包含 `name` 和 `description`。可选的 `scripts/` 与资源路径相对 skill 目录解析，避免硬编码用户名或特定助手的安装位置，除非只支持该助手。

收录社区 skill 时，在 `SKILL.md` 中注明原作者、链接来源并保留原许可。

## 新增 skill

1. 按相同分类和顺序更新[英文首页](README.md#skills-in-this-repo)和[中文首页](README.zh-CN.md#技能目录)，分别链接到目录和对应语言安装指南的条目。
2. 参考现有条目，在[英文指南](docs/install.md)和[中文指南](docs/install.zh-CN.md)中以 skill 名称为标题，补上独立安装命令。
3. 从干净的检出中试跑脚本。确认没有被跳过或无效的 skill，用两份 README 表格和 `tools/pages.css` 重新生成 `docs/index.html`，跑完测试再发起 PR。

```bash
npx skills add . --list
python3 tools/build_pages.py
python3 -m unittest discover -s tests
```
