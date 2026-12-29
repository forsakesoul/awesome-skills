# Install a skill

[Home](../README.md) · [简体中文](install.zh-CN.md)

With Git and Node.js installed, use the [skills CLI](https://skills.sh/) to run **one** command below. Each command selects one skill by name. Choose your agent when prompted, then start a new session. The `-g` flag makes it available across projects. Omit it for the current project only.

To skip prompts, append `--agent codex -y` or `--agent claude-code -y`. Check each skill’s requirements before running it. Installing a skill does not install external tools or grant access to services.

## Media

### copy-media-files

```bash
npx skills add forsakesoul/awesome-skills -g --skill copy-media-files
```

Use Python 3 to copy matching extensions recursively in parallel. Check the destination before importing.

[Usage and prerequisites](../copy-media-files/SKILL.md)

### batch-image-compress

```bash
npx skills add forsakesoul/awesome-skills -g --skill batch-image-compress
```

Only upload images you may share. Choose a quality preset and format. The default uses the service API. Use `--mode ui` for Chrome. See the notes on MD5 deduplication, the five-minute TTL and merge errors (504).

[Usage and prerequisites](../batch-image-compress/SKILL.md)

### colab-h3

```bash
npx skills add forsakesoul/awesome-skills -g --skill colab-h3
```

H3 needs Colab GPU access and weights cached in Drive. See the guide for reference frames, reconnection and output checks. Narrated videos support loudness adjustment, two-pass encoding and Drive version checks.

[Usage and prerequisites](../colab-h3/SKILL.md)

### video-compress

```bash
npx skills add forsakesoul/awesome-skills -g --skill video-compress
```

Install ffmpeg and ffprobe. Size mode raises CRF in steps and can fail if the limit is too low. You can cap resolution or use a fixed CRF instead.

[Usage and prerequisites](../video-compress/SKILL.md)

## Workflow

### long-task

```bash
npx skills add forsakesoul/awesome-skills -g --skill long-task
```

Session compression and recovery use Herdr or Rex. You can also hand off using a checkpoint.

[Usage and prerequisites](../long-task/SKILL.md)

### review-changes

```bash
npx skills add forsakesoul/awesome-skills -g --skill review-changes
```

[Usage and prerequisites](../review-changes/SKILL.md)

### diagnose-regression

```bash
npx skills add forsakesoul/awesome-skills -g --skill diagnose-regression
```

[Usage and prerequisites](../diagnose-regression/SKILL.md)

### project-commit

```bash
npx skills add forsakesoul/awesome-skills -g --skill project-commit
```

Configure `projects.json` and preview with `--dry-run`. Use `--project` to narrow the scope or `--message` to supply a message. Messages are generated locally by default. Review paths before committing and authorize pushes separately. External generation requires explicit permission and `--external-model`.

[Usage and prerequisites](../project-commit/SKILL.md)

### sync-as-built-docs

```bash
npx skills add forsakesoul/awesome-skills -g --skill sync-as-built-docs
```

[Usage and prerequisites](../sync-as-built-docs/SKILL.md)

### readme-landing

```bash
npx skills add forsakesoul/awesome-skills -g --skill readme-landing
```

Includes a Chinese template for a centered header, demo video, illustrated feature table, installation and quick start. Check migrated content, links and rendering before publishing.

[Usage and prerequisites](../readme-landing/SKILL.md)

## Productivity

### daily-report

```bash
npx skills add forsakesoul/awesome-skills -g --skill daily-report
```

Filter by author and Beijing time. A running task list supplies pending items. Weekly reports can include a one-page, three-column summary.

[Usage and prerequisites](../daily-report/SKILL.md)

## Knowledge

### extract-project-interview-knowledge

```bash
npx skills add forsakesoul/awesome-skills -g --skill extract-project-interview-knowledge
```

[Usage and prerequisites](../extract-project-interview-knowledge/SKILL.md)

## Design

### voyage-theme

```bash
npx skills add forsakesoul/awesome-skills -g --skill voyage-theme
```

[Usage and prerequisites](../voyage-theme/SKILL.md)

## Choose interactively

The CLI scans the repository for valid `SKILL.md` files. To select skills and agents interactively, use the same approach as [chrome-use](https://github.com/leeguooooo/chrome-use).

```bash
npx skills add forsakesoul/awesome-skills -g
```

For example, to install only the documentation audit skill for Codex without prompts:

```bash
npx skills add forsakesoul/awesome-skills -g --skill sync-as-built-docs --agent codex -y
```

## Manage installed skills

List installed skills, update user-level skills or remove just `copy-media-files`. Run only the command you need. Back up local configuration before updating or removing a skill.

```bash
npx skills list -g
npx skills update -g
npx skills remove copy-media-files -g
```

If a skill is missing, check whether you used `-g`, run `npx skills list` in the project for a local install and restart the agent.

## Manual setup for Claude Code

Clone once and link the whole skill folder so scripts and assets stay together. Replace both occurrences of `copy-media-files` to link another skill. Check that the destination does not already exist.

```bash
git clone https://github.com/forsakesoul/awesome-skills.git ~/Code/awesome-skills
mkdir -p ~/.claude/skills
ln -s ~/Code/awesome-skills/copy-media-files ~/.claude/skills/copy-media-files
```
