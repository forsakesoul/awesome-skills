# Contributing

[Home](README.md) · [简体中文](CONTRIBUTING.zh-CN.md)

## Repo layout

Keep one skill per top-level directory so users can link it directly. Each `SKILL.md` needs YAML frontmatter with `name` and `description`. Resolve optional `scripts/` and assets relative to the skill folder. Avoid usernames and runner-specific paths unless the skill only supports that runner.

For community skills, credit the author, link to the source in `SKILL.md` and preserve the original license.

## Add a skill

1. Add the skill under the same category in [English](README.md#skills-in-this-repo) and [Chinese](README.zh-CN.md#技能目录), in the same order. Link to the folder and to its heading in both installation guides.
2. Add a heading matching the skill name and a single-skill command to [English](docs/install.md) and [Chinese](docs/install.zh-CN.md). Use the existing rows as examples.
3. Run the scripts from a clean checkout. Check discovery for skipped or invalid skills, regenerate `docs/index.html` from the README tables and `tools/pages.css`, then run the tests before opening a PR.

```bash
npx skills add . --list
python3 tools/build_pages.py
python3 -m unittest discover -s tests
```
