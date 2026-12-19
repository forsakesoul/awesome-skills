---
name: colab-h3
description: 用 google-colab-cli 或 Colab 网页 GPU 和 Drive 中的 MiniMax H3 权重，把参考图生成短视频与配套封面；也用于在 Colab 渲染 motion-use 配音讲解片（默认用 Drive 缓存的语音模型配音：纯中文 Kokoro-82M zm_yunxi，含英文 CosyVoice2-0.5B），并完成响度处理、按目标体积压缩和 Drive 版本归档。适用于准备、执行、重连、验收或暂停这些工作流。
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

Drive 凭据来自自建的 Google OAuth 客户端（只申请 `drive.file`）。该客户端在 Google Auth Platform 的「目标对象」里停在「测试」状态时，refresh token 7 天后失效，换取 access token 会报 `invalid_grant`：把应用发布为正式版（需先在「品牌」里填主页、隐私政策链接与授权网域，本 Skill 的隐私页为 https://forsakesoul.github.io/awesome-skills/colab-h3-privacy.html），再重新授权一次，把新的 refresh token 写回钥匙串。

1. **开工前检查**：运行 `colab usage` 与 `colab sessions`，确认余额和是否已有热机（`h3-gpu` 保留已恢复的 40 GB 权重，连续出批次可复用）。并行任务使用 `--config ~/.config/colab-h3/colab-cli-sessions.json` 隔离状态。
2. **安全传密规则**：本机钥匙串里的 `refresh_token` 和 `client_secret` 留在 Mac；`colab_bridge.py` 只在本地换取短期 `access_token`，通过 `colab upload` 写入一次性远端文件并在读取后立即删除。access token 约 1 小时过期，权重恢复加采样常超过这个时长：`run_h3_cli.py` 在渲染期间每 40 分钟续传一个新令牌到同一路径，远端过期时读取它。跳过 `colab exec --env` 传密钥（它会写入 `~/.config/colab-cli/history/*.jsonl`），跳过交互式 `colab drivemount` / `colab auth` / `colab repl`。
3. **运行 H3 批次（GPU）**：
   ```sh
   python3 scripts/run_h3_cli.py /tmp/cover-preview.zip --out ./out   # 默认 --gpu L4
   ```
   - **GPU 选 L4**（24 GB，约 2.7 计算单元/小时）。实测一个 107 帧镜头含权重恢复全程约 35 分钟、约 1.6 单元。T4（16 GB）要动态换入权重，采样约 117 秒/步，加约 34 分钟恢复，全程超过 1 小时，省不了钱。新建 L4 偶尔报 HTTP 503（暂无资源），重跑即可。
   - 连续出下一批时加 `--keep` 保留 40 GB 权重热机；结束后务必 `colab stop -s h3-gpu`。
   - 本机日志只有提交、续传令牌和下载回执：远端渲染的输出（含每 30 秒的 `H3_PROGRESS`）不回传，长时间无输出不代表卡住。查进度用 `colab ssh -s h3-gpu -i <私钥> -- tail -n 30 /content/h3-engine.log`（不带 `-i` 会报 no SSH public key；可在 `~/.ssh/config` 配一个用 `colab ssh --proxy-mode` 的主机别名），看 `du -sh /content/h3-engine`（约 38 GB 表示权重已恢复）和 `nvidia-smi`；也可 `colab url -s h3-gpu --open` 在浏览器接管同一会话。
   - 同一运行时同时只允许一条 `colab ssh`，第二条报 HTTP 429：先关掉自己开的其他监控或 ssh 再连。渲染占用内核时 `colab exec` 插不进去，`colab upload` 可以。
4. **运行 motion-use 讲解片（CPU 高内存）**：
   ```sh
   python3 scripts/run_explainer_cli.py ./my-explainer --out ./out \
     --archive-drive "<project>/<work>/v1 · <note> · <commit>"
   ```
   - 默认申请 `--high-mem` CPU，在云端安装依赖、渲染、响度处理、两遍压制到目标体积并直接通过 Drive API 校验归档，下载成片后自动 `colab stop`。
   - 渲染在运行时后台进程中执行，本机每 30 秒用短 `colab exec` 读退出码与日志末行（每次查询最多等 2 分钟，连接卡住按一次轮询失败计，不会无限挂起）；本机断网只计轮询失败（连续 10 次才报错），不中断远端渲染。上传与成片下载失败各重试 3 次。
   - 缺少 `voiceover/` 音频时默认 `--tts auto`，**只用 Drive `TTS-Model-Cache/` 里的模型**：纯中文旁白用 **Kokoro-82M**（`--tts-voice zm_yunxi`，CPU，免费），旁白含英文词用 **CosyVoice2-0.5B**（需 `--gpu L4`）。auto 不选 Azure；Azure 只在用户明确要求、且确认密钥有效时用 `--tts azure`。
   - 朗读稿与字幕分离：narration 可写 `{"zh": {"say": "那卡玛 init", "text": "nakama init"}}`（纯字符串写法不变），Kokoro 念 `say`，字幕与分镜板用 `text`；`film.json` 的 `voiceover.lexicon`（如 `{"Herdr": "赫德里"}`）只替换朗读文本，不进字幕；值写成 `/…/` 即按 misaki 音标（IPA）直接指定读音（如 `"Herdr": "/hˈɜɹdəɹ/"`，支持多词短语，不分大小写）。中英混读已接入官方 `en_callable`（英文片段走英文 G2P，需 espeak-ng，`ensure_kokoro_python` 会装）。
   - 配音引擎取舍（`--tts auto` 按旁白 `say`（没有就用 `text`）选）：**Azure** 需要有效密钥，默认不用；**CosyVoice2-0.5B**（`--tts cosyvoice`，Apache-2.0，Colab GPU L4，实测热会话合成 7 段约 72 秒，整轮冷启动含装依赖与拉 4.8 GB 权重约 5–6 分钟，约 0.8 计算单元）支持中英混读；**Kokoro zm_yunxi** 只适合纯中文，英文读不准且读音表救不回来（Nakama/Orca 片实测）。旁白含英文词且无 GPU 时 auto 会**报错而不是静默退回 Kokoro**，请改 `--tts cosyvoice` / `--gpu L4`，或显式 `--tts kokoro` 接受英文读不准；纯中文仍走 Kokoro。CosyVoice 参考音是脚本自行用 Kokoro zm_yunxi 合成的纯中文句（许可清楚），不得用 Azure 等服务条款不明的合成音做参考；模型权重只用用户 Drive 里已下载的缓存：`run_explainer_cli.py` 在配音前自动从 `TTS-Model-Cache/` 恢复 Kokoro（CosyVoice 时再恢复 CosyVoice2）并按 MD5 校验，拿不到就报错，**不得改从 Hugging Face 重新拉取**（仅无任何 Drive 缓存的机器可显式设 `COLAB_H3_ALLOW_HF=1`）；目录与校验值见 [Drive 权重恢复步骤](references/motion-use-on-colab.md#配音前先查-drive-权重)。英文旁白用 Kokoro 英语声（如 `--tts-voice am_michael`，按声音首字母走英文管线）；Kokoro 环境固定 `torch<2.16`（2.16 移除了 `torch.jit.script`，misaki 英文分词依赖在导入时会崩）。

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

- **运行状态**：`H3_RENDER` 表示已提交，远端的 `H3_PROGRESS` 与 `/content/h3-engine.log` 记录采样进度（查看方式见上）。Drive 同名异内容会报错，修改素材或参数后换批次名。
- **成品验收**：每个 H3 镜头核对 MP4 与 PNG（取自 3/4 处）两条 `H3_DRIVE_VERIFIED` 及 MD5；用 `ffprobe` 检查尺寸、帧数、帧率、时长与音轨，抽查首、中、尾帧动作与文字，明确交代偏离提示词之处。
- **批次记录**：记录来源、工作流、种子、成品路径、实测结果与重试情况；输出只引用本批次已验证成品，参考帧另列。
- **暂停与释放**：暂停时先核对已持久化的 Drive 回执，再执行 `colab stop -s <name>`（或网页「管理会话」停止），并用 `colab sessions` 确认已释放。记录已完成、中止与未开始镜头，恢复时只打包缺失的 JSON。
