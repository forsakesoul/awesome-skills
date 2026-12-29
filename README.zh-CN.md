<div align="center">

# awesome-skills

[![MIT 许可证](https://img.shields.io/github/license/forsakesoul/awesome-skills)](LICENSE)

[English](README.md) · **简体中文**

**从审查代码到压缩演示视频，给你的编程助手按需装一个 skill。**

[浏览全部](#技能目录) · [单独安装](#安装) · [快速上手](#快速上手) · [网站](https://forsakesoul.github.io/awesome-skills/#zh)

</div>

![航海图上的工具箱装着胶片、放大镜和笔记本](docs/media/toolkit.jpg)

## 什么是 skill？

每个 skill 都有独立目录，包含 `SKILL.md`，还可以附带脚本和示例。兼容的编程助手会根据描述判断何时调用。这里收录了自制和社区分享的 skill，每个都可以单独安装。

<table>
<tr>
<td width="55%" valign="middle">

### 复查一个修复

沿调用路径找出改动的影响。修复后，让助手用原来的复现步骤再试一次，同时检查这次新增的改动。

[安装 review-changes](docs/install.zh-CN.md#review-changes)

</td>
<td width="45%"><img src="docs/media/review.jpg" alt="放大镜在代码审查稿上找出一只虫子" width="100%"></td>
</tr>
<tr>
<td width="55%" valign="middle">

### 把演示视频压到 5 MB 以内

给 GitHub 演示视频设定大小上限。助手另存一份压缩视频，核对体积和分辨率，保留原片。

[安装 video-compress](docs/install.zh-CN.md#video-compress)

</td>
<td width="45%"><img src="docs/media/video.jpg" alt="一段胶片从大卷盘绕到小卷盘" width="100%"></td>
</tr>
</table>

## 技能目录

点「单独安装」查看并复制该项命令，点名称查看说明和脚本。

### 媒体

| Skill | 用途 | 安装 |
|---|---|---|
| [`copy-media-files`](./copy-media-files) | 从 SD 卡导入照片和视频，保留原件、目录结构和元数据，重名自动加后缀。 | [单独安装](docs/install.zh-CN.md#copy-media-files) |
| [`batch-image-compress`](./batch-image-compress) | 通过 PixelForge 在线批量压缩图片，按原目录结构另存。 | [单独安装](docs/install.zh-CN.md#batch-image-compress) |
| [`colab-h3`](./colab-h3) | 在 Colab 用 MiniMax H3 生成短片和封面，或渲染 motion-use 配音讲解片。 | [单独安装](docs/install.zh-CN.md#colab-h3) |
| [`video-compress`](./video-compress) | 用 ffmpeg 按体积或画质压缩视频，用 ffprobe 核对成片。 | [单独安装](docs/install.zh-CN.md#video-compress) |

### 开发工作流

| Skill | 用途 | 安装 |
|---|---|---|
| [`long-task`](./long-task) | 交接后核对职责、版本和已有验证结果，补验受影响的部分。 | [单独安装](docs/install.zh-CN.md#long-task) |
| [`review-changes`](./review-changes) | 审查 PR、分支或工作区，修复后复核原问题和新增改动。 | [单独安装](docs/install.zh-CN.md#review-changes) |
| [`diagnose-regression`](./diagnose-regression) | 对照正常和异常样本，排查功能、性能或资源用量回归。 | [单独安装](docs/install.zh-CN.md#diagnose-regression) |
| [`project-commit`](./project-commit) | 预览多个仓库的提交计划，确认后只提交审阅过的路径。 | [单独安装](docs/install.zh-CN.md#project-commit) |
| [`sync-as-built-docs`](./sync-as-built-docs) | 对照已合并、测试或发布的实现，更新 API、部署和运维文档。 | [单独安装](docs/install.zh-CN.md#sync-as-built-docs) |
| [`readme-landing`](./readme-landing) | 把长 README 改成 GitHub 首页，保留快速上手，把操作细节拆到指南。 | [单独安装](docs/install.zh-CN.md#readme-landing) |

### 效率

| Skill | 用途 | 安装 |
|---|---|---|
| [`daily-report`](./daily-report) | 从一个或多个仓库的 Git 记录生成日报或周报，按分支整理，可关联 GitLab 工作项。 | [单独安装](docs/install.zh-CN.md#daily-report) |

### 知识

| Skill | 用途 | 安装 |
|---|---|---|
| [`extract-project-interview-knowledge`](./extract-project-interview-knowledge) | 从源码、测试、CI 和事故记录提炼面试回答，标出证据位置和结论边界。 | [单独安装](docs/install.zh-CN.md#extract-project-interview-knowledge) |

### 设计

| Skill | 用途 | 安装 |
|---|---|---|
| [`voyage-theme`](./voyage-theme) | 用羊皮纸、深海蓝和手写标题设计航海手账风格的首页或知识库。 | [单独安装](docs/install.zh-CN.md#voyage-theme) |

## 使用条件

需要 Git、带 `npx` 的 Node.js 和兼容的编程助手，例如 Codex 或 Claude Code。大部分 skill 用中文编写。部分任务还需要额外工具或账号，例如压缩视频需要 ffmpeg 和 ffprobe，生成视频需要 Colab 和 Drive。

> [!WARNING]
> `batch-image-compress` 会将图片上传到在线服务，请先确认图片允许外发。使用 `project-commit` 提交或推送前先核对路径。只有明确授权并指定 `--external-model` 才会把代码发送给外部模型。

## 安装

下面的命令只给 Codex 安装 `review-changes`，所有项目可用。去掉 `-g` 就只装到当前项目。

```bash
npx skills add forsakesoul/awesome-skills -g --skill review-changes --agent codex -y
```

## 快速上手

1. 运行 `npx skills list -g`，确认列表里有 `review-changes`。
2. 在有未提交改动的 Git 仓库里新开 Codex 会话，输入下面这句话。

   > 用 $review-changes 审查未提交的改动。每个问题请标明文件、行号和复现步骤，保持文件不变。

3. 对照 diff 核对结果。如果没有发现能复现的缺陷，助手应说明检查了哪些范围、还有哪些地方没验证。

## 文档

<a name="repo-layout"></a>
<a name="contributing"></a>

| 指南 | 内容 |
|---|---|
| [安装指南](docs/install.zh-CN.md) | 每个 skill 的独立安装命令、选择助手、更新、移除与手动安装 |
| [贡献指南](CONTRIBUTING.zh-CN.md) | [仓库结构](CONTRIBUTING.zh-CN.md#仓库结构)、来源署名、站点生成与测试 |

## 反馈

欢迎[提交 Issue](https://github.com/forsakesoul/awesome-skills/issues)，请附上 skill 名称、使用的助手和实际现象。

## 许可证

[MIT](LICENSE)。社区收录的 skill 沿用原许可，署名和来源见各自的 `SKILL.md`。
