---
name: colab-h3
description: 用 Google Colab GPU 和 Drive 中的 MiniMax H3 权重，把参考图生成短视频与配套封面；也用于在 Colab 渲染 motion-use 配音讲解片，并完成响度处理、按目标体积压缩和 Drive 版本归档。适用于准备、执行、重连、验收或暂停这些工作流。
---

# Colab H3 图生视频

本 Skill 的 Drive 缓存与模型校验流程引用自 lencx 的《ComfyUI Model Setup》。下文使用 forsakesoul 维护的 fork。[lencx 原文（固定版本）](https://gist.github.com/lencx/46cc7be77b89ea1d4667b18938b432e3/2558e87a65345ca128f2de5f83656e385b1c975f)

运行器依赖 [ComfyUI Model Setup 笔记本](https://gist.github.com/forsakesoul/5b6d38a8fd1d281e547c6d1976ce23ac) 中的 Drive 和模型校验单元。在自己的 Drive 中打开该笔记本的副本。已有工作区时复用其笔记本、缓存和操作记录。可选的本机入口文件为 `~/.config/colab-h3/config.json`，可保存工作区、笔记本、缓存位置及钥匙串条目标识；凭据值留在 Colab Secrets 或用户指定的本机凭据库。用户要求准备、查看或汇总时，只做相应步骤；执行或恢复按用户授权使用计算单元。

## 准备一批素材

从历史提示词、成图和用户修订记录选参考帧，核实使用权与画面内容。用一段简短来源说明区分历史原词和这次新增的运动要求。优先让画面表达一个可见动作。技术图先校对关系、箭头、中文和真实 UI；表现产品操作时可使用真实录屏或截图。

使用笔记本导出的 H3 可编辑工作流 JSON 或用户已验证的同类图。首帧接入 first_frame；指定结尾时，将第二个 LoadImage 接入 last_frame。把新 JSON 和参考 PNG 放在新批次目录，更新 LoadImage、提示词、SaveVideo 前缀与种子。宽高取 32 的正整数倍，3:2 用 672×448，宽屏可用 736×416。基线为 107 帧、24 fps、20 步；其他规格按任务选择并记录。固定种子及输入便于比较。

本地打包只收明确选择的工作流、其引用的 PNG、指定的来源说明和运行器。以下示例从 Skill 安装目录执行，素材目录替换为本批次路径。

```sh
python3 scripts/prepare.py \
  ./my-scenes \
  01-cover.json --note sources.md \
  --output /tmp/cover-preview.zip
```

如需交付带配音和字幕的宣传片，或希望下次复用本次工程，按[宣传片制作与归档](references/narrated-delivery.md)保存输入、时间轴和交付记录。不需要 GPU 的代码动画讲解片（motion-use）按[在 Colab 渲染 motion-use 讲解片](references/motion-use-on-colab.md)执行；其中旁白杂音、响度和目标体积压缩由 `scripts/finish_video.py` 处理。

## 云端执行

用户要求尽量在线完成时，可在 Colab 内检出获准使用的仓库，核对 commit 后再读取素材。私有仓库沿用已授权的连接器或凭据通道。GPU 排队时，如用户接受插画动画预览，给它独立的批次目录和版本名，保留 H3 推理任务的状态。

在已登录的 Colab 界面（如使用 chrome-use 驱动的 Chrome）中，优先接回原笔记本的运行时。先看当前 GPU、单元余额、队列和 Drive 回执，跳过已经校验的镜头。新批次名用于隔离输入和结果；恢复时只把缺失的 JSON 放入新包。运行器会顺序执行包中匹配 `0*.json` 的全部工作流。

在自己的 Colab 笔记本中，先运行配置、Drive 连接、模型目录、完整性检查与 Drive 支持定义单元，使 `open_drive()` 可用。新内核可选择 `Restore from Drive` 以启用连接，只运行这些准备单元；权重恢复交给运行器。凭据沿用云端 Secret，模型使用 Drive 内四份已校验的必需权重。浏览器重启时先重连并查原队列；网页版连接提示有时晚于远端进度。

将 ZIP 上传到 Colab 文件面板的 `/content`。用打包命令打印的 SHA-256 核对上传完成，再执行以下单元（替换包名与摘要）：

```python
from pathlib import Path
import hashlib
import runpy
import zipfile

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

仅解压本地脚本生成并校验过的包。若同名目录已存在，先检查上次状态。运行器固定 ComfyUI 版本、绑定运行时回环地址，沿用 T4 实测可用的 FP16、磁盘卸载、禁用 pinned memory 和缓存配置。Drive 有同名异内容时会报错，修改素材或参数后换版本名。

## 监控、交付和暂停

- `H3_RENDER` 表示已提交；采样步数查运行时 `/content/h3-engine.log`。检查当前执行单元输出里的 traceback，以及 ComfyUI 的队列和 history。界面重连或下载超时，先核对远端任务和已接收字节再重试。
- 每个镜头分别核对 MP4、PNG 两条 `H3_DRIVE_VERIFIED`。PNG 取自生成视频约四分之三处。将渲染端的文件大小和 MD5 与 Drive 回执核对，可直接在 Colab 用 ffprobe 检查尺寸、帧数、帧率、时长及音轨，抽查首、中、尾帧的动作与文字；明确交代偏离提示词的地方。
- 将来源、工作流、种子、成品路径、实际结果和失败重试写入批次记录。输出只引用相应批次的已验证成品；参考帧另列。
- 用户要求暂停时中断当前单元，核对 Drive 已持久化的产物。释放本任务独占的 T4 后，在“管理会话”确认已停止，记录哪些镜头已完成、中止或未开始。恢复时从已有回执继续。
