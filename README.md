<div align="center">

# awesome-skills

[![MIT License](https://img.shields.io/github/license/forsakesoul/awesome-skills)](LICENSE)

**English** · [简体中文](README.zh-CN.md)

**Install individual skills for Codex and Claude Code, from code review to video compression.**

[Browse skills](#skills-in-this-repo) · [Install one](#install-a-skill) · [Quick start](#quick-start) · [Website](https://forsakesoul.github.io/awesome-skills/)

</div>

![An expedition toolbox with a film reel, magnifier and notebook on a nautical chart](docs/media/toolkit.jpg)

## What's a skill?

Each skill is a folder with a `SKILL.md` file and optional scripts and examples. Compatible agents use its description to decide when to run it. This collection includes original and community skills, each available separately.

<table>
<tr>
<td width="55%" valign="middle">

### Review a fix

Trace a change through its callers. After a fix, ask the agent to check the original failure again and review what changed since.

[Install review-changes](docs/install.md#review-changes)

</td>
<td width="45%"><img src="docs/media/review.jpg" alt="A magnifier reveals a bug on a code review sheet" width="100%"></td>
</tr>
<tr>
<td width="55%" valign="middle">

### Fit a demo under 5 MB

Set a size limit for a GitHub demo. The agent saves a separate copy, checks its size and resolution, and leaves the original alone.

[Install video-compress](docs/install.md#video-compress)

</td>
<td width="45%"><img src="docs/media/video.jpg" alt="A filmstrip connects a large reel to a smaller one" width="100%"></td>
</tr>
</table>

## Skills in this repo

Choose **Install** for a single command, or open a skill’s folder to inspect its instructions and scripts.

### Media

| Skill | What it does | Install |
|---|---|---|
| [`copy-media-files`](./copy-media-files) | Import photos and videos from an SD card. Keep the originals, folder structure and metadata, and rename duplicates. | [Install](docs/install.md#copy-media-files) |
| [`batch-image-compress`](./batch-image-compress) | Compress a folder of images online with PixelForge and save the results in a new folder. | [Install](docs/install.md#batch-image-compress) |
| [`colab-h3`](./colab-h3) | Generate clips and covers with MiniMax H3 on Colab or render narrated videos with motion-use. | [Install](docs/install.md#colab-h3) |
| [`video-compress`](./video-compress) | Use ffmpeg to meet a file size or quality target and verify the output with ffprobe. | [Install](docs/install.md#video-compress) |

### Workflow

| Skill | What it does | Install |
|---|---|---|
| [`long-task`](./long-task) | Resume a task after a handoff by checking roles, revisions and earlier verification results. | [Install](docs/install.md#long-task) |
| [`review-changes`](./review-changes) | Review a PR, branch or working tree and recheck reported defects after a fix. | [Install](docs/install.md#review-changes) |
| [`diagnose-regression`](./diagnose-regression) | Compare working and failing cases to trace changes in behavior, speed or resource use. | [Install](docs/install.md#diagnose-regression) |
| [`project-commit`](./project-commit) | Preview commits across repositories and commit only the paths you approve. | [Install](docs/install.md#project-commit) |
| [`sync-as-built-docs`](./sync-as-built-docs) | Check API, deployment and operations docs against tested or shipped behavior. | [Install](docs/install.md#sync-as-built-docs) |
| [`readme-landing`](./readme-landing) | Turn a long README into a GitHub landing page with a quick start and linked guides. | [Install](docs/install.md#readme-landing) |

### Productivity

| Skill | What it does | Install |
|---|---|---|
| [`daily-report`](./daily-report) | Turn Git history into daily reports or weekly summaries, grouped by branch and linked to GitLab work items. | [Install](docs/install.md#daily-report) |

### Knowledge

| Skill | What it does | Install |
|---|---|---|
| [`extract-project-interview-knowledge`](./extract-project-interview-knowledge) | Build interview answers backed by source code, tests, CI and incident records. | [Install](docs/install.md#extract-project-interview-knowledge) |

### Design

| Skill | What it does | Install |
|---|---|---|
| [`voyage-theme`](./voyage-theme) | Style a homepage or knowledge base like a nautical journal with parchment, navy ink and hand lettering. | [Install](docs/install.md#voyage-theme) |

## Requirements

Use Node.js with `npx`, Git and a compatible agent such as Codex or Claude Code. Skill instructions are mostly in Chinese. Some tasks need extra tools or accounts, such as ffmpeg and ffprobe for video compression or Colab and Drive for generation.

> [!WARNING]
> `batch-image-compress` uploads images to an online service. Only use images you can share. Review the paths before approving a `project-commit` commit or push. Sending code to an external model requires your authorization and the `--external-model` flag.

## Install a skill

To install only `review-changes` for Codex across projects, run the following command. Leave out `-g` to install in the current project.

```bash
npx skills add forsakesoul/awesome-skills -g --skill review-changes --agent codex -y
```

## Quick start

1. Run `npx skills list -g` and look for `review-changes`.
2. Open a new Codex session in a Git repository with uncommitted changes and ask:

   > Use $review-changes to review my uncommitted changes. For each issue, show the file, line and steps to reproduce it. Leave the files unchanged.

3. Check the findings against your diff. If the agent finds no reproducible defect, it should say what it checked and what remains unverified.

## Documentation

<a name="repo-layout"></a>
<a name="contributing"></a>

| Guide | What you'll find |
|---|---|
| [Installation guide](docs/install.md) | One command per skill, agent selection, updates, removal and manual setup |
| [Contributing](CONTRIBUTING.md) | [Repository layout](CONTRIBUTING.md#repo-layout), attribution, site generation and tests |

## Feedback

[Open an issue](https://github.com/forsakesoul/awesome-skills/issues) with the skill name, your agent and what happened.

## License

[MIT](LICENSE). Community skills retain their original terms and attribution in their respective `SKILL.md` files.
