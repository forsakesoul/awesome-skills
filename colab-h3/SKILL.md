---
name: colab-h3
description: 用 google-colab-cli 或 Colab 网页 GPU 和 Drive 中的 MiniMax H3 权重，把参考图生成短视频与配套封面；也用于在 Colab 渲染 motion-use 配音讲解片，并完成响度处理、按目标体积压缩和 Drive 版本归档。适用于准备、执行、重连、验收或暂停这些工作流。
---

# Colab H3 图生视频与云端讲解片

本 Skill 的 Drive 缓存与模型校验流程引用自 lencx 的《ComfyUI Model Setup》，并采用 forsakesoul 维护的 fork：[lencx 原文（固定版本）](https://gist.github.com/lencx/46cc7be77b89ea1d4667b18938b432e3/2558e87a65345ca128f2de5f83656e385b1c975f) · [ComfyUI Model Setup 笔记本](https://gist.github.com/forsakesoul/5b6d38a8fd1d281e547c6d1976ce23ac)。

本机入口文件为 `~/.config/colab-h3/config.json`，保存 Drive 缓存链接、笔记本链接与 macOS 钥匙串条目标识；凭据值留在钥匙串或 Colab Secrets。**所有大体积资产（40 GB H3 权重、ComfyUI 依赖、Chrome 与 motion-use 运行时）始终留在 Colab 与 Google Drive 之间处理，本机只收发轻量输入与最终成片。**

用户要求准备、查看或汇总时只做相应步骤；执行或恢复前按用户授权使用计算单元。

## 准备素材

- **H3 图生视频**：从历史提示词、成图与修订记录选参考帧，核实使用权与画面内容，用简短来源说明区分历史原词和本次运动要求。优先让画面表达一个可见动作；技术图先校对箭头、中文和真实 UI，产品操作优先用真实录屏或截图。
- **工作流规格**：使用 H3 可编辑工作流 JSON 或已验证同类图；首帧接 `first_frame`，指定尾帧时将第二个 `LoadImage` 接 `last_frame`。宽高取 32 的正整数倍（3:2 用 `672×448`，宽屏用 `736×416`）；基线 107 帧、24 fps、20 步，固定种子便于对比。
- **本地打包**：只收选定工作流、引用 PNG、来源说明、运行器与 `drive_cache.py`：
  ```sh
  python3 scripts/prepare.py ./my-scenes 01-cover.json --note sources.md --output /tmp/cover-preview.zip
  ```
- **讲解片 / 宣传片**：不需要 GPU 的代码动画讲解片按 [在 Colab 渲染 motion-use 讲解片](references/motion-use-on-colab.md) 执行；带旁白与字幕的宣传片交付规范见 [宣传片制作与归档](references/narrated-delivery.md)。

## 云端执行（优先 `google-colab-cli`）

已安装 `colab`（`uv tool install google-colab-cli`，默认 `oauth2` 存 macOS 钥匙串）时，优先走无头 CLI，无需打开浏览器或手动运行准备笔记本前置单元。

1. **开工前检查**：运行 `colab usage` 与 `colab sessions`，确认余额和是否已有热机（`h3-gpu` 保留已恢复的 40 GB 权重，连续出批次可复用）。并行任务使用 `--config ~/.config/colab-h3/colab-cli-sessions.json` 隔离状态。
2. **安全传密规则**：本机钥匙串里的 `refresh_token` 和 `client_secret` 留在 Mac；`colab_bridge.py` 只在本地换取短期 `access_token`，通过 `colab upload` 写入一次性远端文件并在读取后立即删除。access token 约 1 小时过期，权重恢复加采样常超过这个时长：`run_h3_cli.py` 在渲染期间每 40 分钟续传一个新令牌到同一路径，远端过期时读取它。跳过 `colab exec --env` 传密钥（它会写入 `~/.config/colab-cli/history/*.jsonl`），跳过交互式 `colab drivemount` / `colab auth` / `colab repl`。
3. **运行 H3 批次（GPU）**：
   ```sh
   python3 scripts/run_h3_cli.py /tmp/cover-preview.zip --gpu T4 --out ./out
   ```
   - 连续出下一批时加 `--keep` 保留 40 GB 权重热机；结束后务必 `colab stop -s h3-gpu`。
   - 采样过程自动每 30 秒打印 `H3_PROGRESS`；也可通过 `colab ssh -s h3-gpu -- tail -n 30 /content/h3-engine.log` 查看详细步数，或 `colab url -s h3-gpu --open` 在浏览器接管同一会话。
4. **运行 motion-use 讲解片（CPU 高内存）**：
   ```sh
   python3 scripts/run_explainer_cli.py ./my-explainer --out ./out \
     --archive-drive "<project>/<work>/v1 · <note> · <commit>"
   ```
   - 默认申请 `--high-mem` CPU，在云端安装依赖、渲染、响度处理、两遍压制到目标体积并直接通过 Drive API 校验归档，下载成片后自动 `colab stop`。

### 网页笔记本兜底（未用 `colab` CLI 时）

在已登录的 Colab 界面打开自己的 ComfyUI Model Setup 笔记本副本，运行配置、Drive 连接、模型目录、完整性检查与 Drive 支持单元（新内核可选 `Restore from Drive`，权重恢复交给运行器）。将 zip 上传到 `/content` 并核对 SHA-256 后执行：

```python
from pathlib import Path
import hashlib, runpy, zipfile

bundle = Path("/content/cover-preview.zip")
assert hashlib.sha256(bundle.read_bytes()).hexdigest() == "<本地 SHA-256>"
batch = Path("/content/h3-batches") / bundle.stem
batch.mkdir(parents=True, exist_ok=False)
with zipfile.ZipFile(bundle) as archive:
    archive.extractall(batch)
runpy.run_path(
    str(batch / "render_colab.py"),
    init_globals=dict(globals(), h3_scene_directory=batch, h3_drive_folder="H3 " + bundle.stem),
)
```

## 监控、验收与暂停

- **运行状态**：`H3_RENDER` 表示已提交，`H3_PROGRESS` 与 `/content/h3-engine.log` 记录采样进度。Drive 同名异内容会报错，修改素材或参数后换批次名。
- **成品验收**：每个 H3 镜头核对 MP4 与 PNG（取自 3/4 处）两条 `H3_DRIVE_VERIFIED` 及 MD5；用 `ffprobe` 检查尺寸、帧数、帧率、时长与音轨，抽查首、中、尾帧动作与文字，明确交代偏离提示词之处。
- **批次记录**：记录来源、工作流、种子、成品路径、实测结果与重试情况；输出只引用本批次已验证成品，参考帧另列。
- **暂停与释放**：暂停时先核对已持久化的 Drive 回执，再执行 `colab stop -s <name>`（或网页「管理会话」停止），并用 `colab sessions` 确认已释放。记录已完成、中止与未开始镜头，恢复时只打包缺失的 JSON。
