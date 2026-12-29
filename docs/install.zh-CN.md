# 单独安装 skill

[首页](../README.zh-CN.md) · [English](install.md)

准备好 Git 和 Node.js 后，从下面选**一条** [skills CLI](https://skills.sh/) 命令运行。每条命令只选择一个 skill。按提示选择助手，安装后新开会话。`-g` 表示所有项目可用，去掉它就只装到当前项目。

要跳过交互，在命令末尾加 `--agent codex -y` 或 `--agent claude-code -y`。使用前请查看对应的前置条件。安装 skill 不会自动安装外部工具或授予服务访问权限。

## 媒体

### copy-media-files

```bash
npx skills add forsakesoul/awesome-skills -g --skill copy-media-files
```

用 Python 3 按扩展名递归、并发复制。导入前核对目标目录。

[用法与前置条件](../copy-media-files/SKILL.md)

### batch-image-compress

```bash
npx skills add forsakesoul/awesome-skills -g --skill batch-image-compress
```

只上传允许外发的图片。可选压缩档位与格式，默认调用接口，`--mode ui` 使用 Chrome。说明中列出了 MD5 秒传、5 分钟 TTL 和合并返回 504 的处理方式。

[用法与前置条件](../batch-image-compress/SKILL.md)

### colab-h3

```bash
npx skills add forsakesoul/awesome-skills -g --skill colab-h3
```

H3 需要 Colab GPU 和 Drive 缓存的权重。参考帧打包、重连和产物校验见说明。讲解片支持响度处理、两遍编码和 Drive 版本回读。

[用法与前置条件](../colab-h3/SKILL.md)

### video-compress

```bash
npx skills add forsakesoul/awesome-skills -g --skill video-compress
```

先安装 ffmpeg 和 ffprobe。按体积压缩会逐步提高 CRF，目标过小可能失败。也可以限制分辨率或指定固定 CRF。

[用法与前置条件](../video-compress/SKILL.md)

## 开发工作流

### long-task

```bash
npx skills add forsakesoul/awesome-skills -g --skill long-task
```

压缩并恢复原会话需要 Herdr 或 Rex，也可以通过检查点交接。

[用法与前置条件](../long-task/SKILL.md)

### review-changes

```bash
npx skills add forsakesoul/awesome-skills -g --skill review-changes
```

[用法与前置条件](../review-changes/SKILL.md)

### diagnose-regression

```bash
npx skills add forsakesoul/awesome-skills -g --skill diagnose-regression
```

[用法与前置条件](../diagnose-regression/SKILL.md)

### project-commit

```bash
npx skills add forsakesoul/awesome-skills -g --skill project-commit
```

配置 `projects.json` 后先用 `--dry-run` 预览。用 `--project` 限定仓库，或用 `--message` 指定提交信息。默认本地生成，提交前核对路径，推送需单独授权。外发代码需要明确授权并添加 `--external-model`。

[用法与前置条件](../project-commit/SKILL.md)

### sync-as-built-docs

```bash
npx skills add forsakesoul/awesome-skills -g --skill sync-as-built-docs
```

[用法与前置条件](../sync-as-built-docs/SKILL.md)

### readme-landing

```bash
npx skills add forsakesoul/awesome-skills -g --skill readme-landing
```

内附中文模板，涵盖居中头部、演示视频、图文特性表、安装和上手。发布前核对迁移内容、链接和页面显示。

[用法与前置条件](../readme-landing/SKILL.md)

## 效率

### daily-report

```bash
npx skills add forsakesoul/awesome-skills -g --skill daily-report
```

按作者和北京时间筛选提交，从跨日待办台账提取待处理项。周报可生成三列表格的一页纸小结。

[用法与前置条件](../daily-report/SKILL.md)

## 知识

### extract-project-interview-knowledge

```bash
npx skills add forsakesoul/awesome-skills -g --skill extract-project-interview-knowledge
```

[用法与前置条件](../extract-project-interview-knowledge/SKILL.md)

## 设计

### voyage-theme

```bash
npx skills add forsakesoul/awesome-skills -g --skill voyage-theme
```

[用法与前置条件](../voyage-theme/SKILL.md)

## 交互选择

CLI 会扫描仓库中有效的 `SKILL.md`。也可以沿用 [chrome-use](https://github.com/leeguooooo/chrome-use) 的安装方式，交互选择 skill 和助手。

```bash
npx skills add forsakesoul/awesome-skills -g
```

例如，给 Codex 免交互安装文档审计 skill，只需运行下面这条命令。

```bash
npx skills add forsakesoul/awesome-skills -g --skill sync-as-built-docs --agent codex -y
```

## 管理已安装的 skill

下面三条命令分别用于查看列表、更新用户级安装和单独移除 `copy-media-files`。按需运行，更新或移除前先备份本地配置。

```bash
npx skills list -g
npx skills update -g
npx skills remove copy-media-files -g
```

找不到 skill 时，先确认安装时是否加了 `-g`。项目级安装请在对应项目运行 `npx skills list`，然后重启助手会话。

## 手动安装到 Claude Code

克隆一次仓库，链接整个 skill 目录，保留脚本和资源的相对位置。换装其他 skill 时，替换命令中两处 `copy-media-files`，并确认目标路径尚不存在。

```bash
git clone https://github.com/forsakesoul/awesome-skills.git ~/Code/awesome-skills
mkdir -p ~/.claude/skills
ln -s ~/Code/awesome-skills/copy-media-files ~/.claude/skills/copy-media-files
```
