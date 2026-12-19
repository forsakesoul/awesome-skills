# 在 Colab 渲染 motion-use 讲解片

适用于不需要 GPU 的代码动画讲解片：Chrome 系统库、motion-use 安装、渲染、响度处理、压制与 Drive 归档全部放在 Colab 云端，本机只编辑工程并接收几 MB 级的最终成品。

## 配音前先查 Drive 权重

先区分两种入口。网页中的 Drive 文件夹和 CLI 的 `drive.file` 可见范围可能不同。新运行时没有挂载 `/content/drive`，不能据此认定没有缓存。

- **网页挂载**　查 `/content/drive/MyDrive/TTS-Model-Cache/`。已核对目录内有 `Kokoro-82M/kokoro-v1_0.pth`、`Qwen3-TTS-12Hz-0.6B-CustomVoice/`、`VoxCPM2/`。当时未见 CosyVoice2。
- **CLI**　从本机配置的 Drive 根目录（当前名为 `ComfyUI Model Cache`）进入 `TTS-Model-Cache/`。里面是下表两个独立 ZIP。按需恢复到 Colab，不经过 Mac。已有可用目录时跳过恢复。API 看不到文件时先核对账号、目录与授权，不要直接重新拉取模型。

| 用途 | 文件 | 字节数 | Drive 回读 MD5 |
| --- | --- | ---: | --- |
| 中文男声、混读参考音 | Kokoro-82M.zip | 363331899 | f3316cd47ed267df2be57c6ac72e9df1 |
| 含英文专名的旁白 | CosyVoice2-0.5B.zip | 4856507374 | 1e7436953cdb11b5d1ecfce8dcde88cb |

**自动恢复（默认）**　`run_explainer_cli.py` 只要用本地模型配音（非 Azure），就额外上传一次性 Drive 令牌，由 `render_explainer.py` 调用 `drive_cache.restore_tts` 按下表恢复并校验，再把 `KOKORO_MODEL_DIR`/`COSYVOICE_MODEL_DIR` 交给配音桥；Drive 里找不到或校验不符时直接报错，不回退到 Hugging Face。

**手动恢复（网页或排障）**　下面的函数与自动流程同源。在同一会话的配音步骤之前，按主文档的短期令牌流程上传 `drive_cache.py` 与一次性令牌文件。在 Colab 端执行以下函数。参数 `root` 来自本机 `drive_cache_id_from_config()`，`api` 由 `drive_cache.open_drive_from_token(token_file=...)` 建立。只需纯中文时只恢复 Kokoro。

```python
from pathlib import Path
from zipfile import ZipFile
from googleapiclient.http import MediaIoBaseDownload
import drive_cache as dc

def restore_tts(api, root, name):
    digest = {"Kokoro-82M": "f3316cd47ed267df2be57c6ac72e9df1",
              "CosyVoice2-0.5B": "1e7436953cdb11b5d1ecfce8dcde88cb"}[name]
    folder = dc.drive_folder(api, root, "TTS-Model-Cache", False)
    if not folder:
        raise FileNotFoundError("TTS-Model-Cache")
    archive = Path("/content") / (name + ".zip")
    target = Path("/content/tts-models") / name
    mark = target / ".verified-md5"
    required = ["llm.pt", "flow.pt", "hift.pt"] if name.startswith("Cosy") else ["kokoro-v1_0.pth", "voices/zm_yunxi.pt", "config.json"]
    def ready():
        return all((target / f).is_file() and (target / f).stat().st_size for f in required)
    if mark.exists() and mark.read_text() == digest and ready():
        return str(target)
    item = dc.drive_find(api, folder, archive.name)
    if not item or item.get("md5Checksum") != digest:
        raise ValueError("Check the Drive folder and model version")
    if not archive.exists() or dc.file_md5(archive) != digest:
        with archive.open("wb") as out:
            req = MediaIoBaseDownload(out, api.get_media(fileId=item["id"]), chunksize=32<<20)
            done = False
            while not done:
                _, done = req.next_chunk(num_retries=4)
    if dc.file_md5(archive) != digest:
        raise ValueError("Cache checksum mismatch")
    with ZipFile(archive) as z:
        z.extractall(target)
    if not ready():
        raise ValueError("Missing model files")
    mark.write_text(digest)
    return str(target)
```

将返回的绝对目录作为对应模型的 `model_dir` 传入。使用 command 桥时给子进程传 `KOKORO_MODEL_DIR`、`COSYVOICE_MODEL_DIR`。混读还需要一段纯中文参考音。现有 `ensure_reference()` 把 `model_dir` 写成了 `None`，单设环境变量不能防止它再次下载。CLI 未挂载 Drive 时，在本次 Colab 工作目录里的脚本副本中，将该处的 `"model_dir": None` 换为 `"model_dir": os.environ["KOKORO_MODEL_DIR"]`，再运行配音。不要改动挂载点或覆盖原包。

纯中文用 Kokoro `zm_yunxi`，英文或混读用 CosyVoice2，混合工程按镜头分组。保留 Drive 原包，变更版本另存并重新核对 MD5。

## 首选：`google-colab-cli` 一键云端渲染

```sh
python3 scripts/run_explainer_cli.py ./my-explainer --out ./deliver \
  --target-mb 5 \
  --archive-drive "<project>/<work>/v1 · <note> · <commit>"
```

- **高内存 CPU 提速**：默认申请 `--high-mem`（8 核高内存 4K 90 秒约 8 分钟；普通 2 核约 35 分钟），完成后自动 `colab stop` 释放运行时；需要连续重渲再加 `--keep`。
- **无 `files.upload/download` 坑**：CLI 通过 Contents API 传几 MB 工程 zip 并拉回成片、封面、分镜图、验收记录和重排后的 `film.json`，彻底避开网页上传改名 `(1)` 与大下载静默失败。
- **Drive API 归档**：指定 `--archive-drive` 时，Colab VM 内直接调 `scripts/archive_drive.py --api` 建新版本目录（目录已存在直接报错，保留旧版与旧链接；上传中断后加 `--resume` 续传，只在该目录里全是本次文件且 MD5 一致时接着传），上传后按服务端 `md5Checksum` 校验，无需交互式 `drive.mount`。在本机归档时同样可用：`uv run --with google-api-python-client --with google-auth python archive_drive.py --api …`，令牌文件由 `colab_bridge.mint_drive_access_token()` 换取后写入 0600 临时文件。
- **工程目录只放影片输入**：`run_explainer_cli.py` 会把整个工程目录打成 zip 上传，试听文件、截图、旧版配音备份等请放在工程目录之外（实测 4.3 MB 的包上传超时两次，挪出后 0.6 MB 即通过）。成片按 `references/narrated-delivery.md` 的“交付到 GitHub README”走 user-attachments，不入库。
- **配音密钥策略**：工程已带 `voiceover/<lang>/<shot>.mp3` 时云端直接跳过配音（零密钥出本机）；缺少配音时默认 `--tts auto`（只用 Drive 缓存模型，不读 `AZURE_SPEECH_KEY`：纯中文用免费 **Kokoro-82M (`zm_yunxi`)** 在 CPU 端合成，含英文用 CosyVoice2；Azure 仅在显式 `--tts azure` 且密钥有效时使用。Kokoro 内置中文句号换行防截断与 `API`/`GPU`/`GB` 读法适配，也可用 `--tts kokoro` 显式指定）。Kokoro 作为 motion-use 的 `engine: "command"` 语音桥运行：由 `motion-use voiceover --allow-code` 调用，写入旁白清单供 retime 校验，成片的 film.json 也如实记录 Kokoro 与所用声音。`rate` 按百分比换算为 Kokoro 语速。合成后的音频随版本保留。
- **读音与中英混读**：用 `{"say","text"}` 把朗读稿与字幕分开，专名读音统一写进 `voiceover.lexicon`（只作用于 `say`；值写成 `/音标/` 则绕过英文 G2P 直接用该音素，可用英文 G2P 输出作参照校准）；Kokoro 的 `KPipeline(lang_code="z")` 带 `en_callable`，英文词（Codex、Owner 等）按英文念，不再被中文 G2P 逐字乱读。
- **三个配音引擎的取舍**：Azure 中英混读自然但需要有效密钥，默认不用；**CosyVoice2-0.5B**（`--tts cosyvoice`，FunAudioLLM，代码与权重均 Apache-2.0）zero-shot 中英混读，需要 GPU 会话（L4 即可；`--high-mem` 不支持 L4，脚本会自动不加；L4 偶发 503 容量不足，重试即可）。实测（L4）：热会话合成 7 段旁白约 72 秒，整轮冷启动（建会话约 1–2 分钟、装依赖、拉 4.8 GB 权重、加载模型）约 5–6 分钟，计算单元合计约 0.8；onnxruntime 缺 CUDA 11 库会自动退回 CPU 跑 onnx 子模型，不影响出声。Kokoro zm_yunxi 只适合纯中文：英文词（Owner、Codex 等）读不准，`voiceover.lexicon` 的音译或 IPA 也救不回来（Nakama/Orca 讲解片实测），含英文请用 CosyVoice 或 Azure。`--tts auto`：旁白（`say`，缺省用 `text`）含英文词且有 GPU → CosyVoice；含英文词但没有 GPU → 明确报错（不静默退回 Kokoro）；纯中文 → Kokoro；显式 `--tts kokoro|cosyvoice` 不受影响。
- **CosyVoice 参考音规则**：参考音只用许可清楚的纯中文音频。`tts_cosyvoice.py` 默认用 Kokoro zm_yunxi 合成一段约 8 秒的纯中文句（转写即合成文本）作 zero-shot 提示，不用 Azure 等服务条款不明的合成音。首次调用会批量合成全部镜头（一次加载模型），之后桥只复制缓存；权重暂从 Hugging Face 拉取（Drive 缓存未接入）。
- **中文字体回退**：Colab 的 Chrome 没有苹方、Noto CJK 等中文字体，draw.js 的字体栈只写这些系统字体时，画面上自绘的中文会渲染成 □（字幕走 motion-use 自带字体，不受影响，所以容易漏看）。字体栈末尾必须加上 motion-use 自带的 `"Film Sans"`（等宽加 `"Film Mono","Film Sans"`），例如 `` `600 ${px}px "PingFang SC","Film Sans",sans-serif` ``；或在 film.json 的 `fonts` 里随工程声明带许可的中文字体。本机预览有苹方，复现不出这个问题，只能看云端成片。

## 网页笔记本兜底（挂载 Drive FUSE）

未用 CLI 时，可在 Colab 网页挂载 Drive，在 `MyDrive/<项目>/<作品>/` 放工程、配音缓存与产物，每次交付新建 `vN · <说明> · <来源 commit>` 目录（`exist_ok=False`）。

- `render_explainer.py` 自动在云端安装 Chrome 缺失库（`libnss3 ... libasound2t64`）与 `motion-use`，缺少旁白时回退读取 Colab Secret `AZURE_SPEECH_KEY`。
- FUSE 写入后执行 `python3 scripts/archive_drive.py "/content/drive/MyDrive/..." 文件...` 做 `flush_and_unmount()` + `force_remount` 回读校验 SHA-256。
- 本机改了 Drive 上的工程或脚本后，单元里用 `drive.mount(..., force_remount=True)`，否则 FUSE 可能读到旧副本。
- Colab Secret 只在网页前端连接时可读。长批次中途前端掉线（工具栏显示「正在连接」「正在恢复执行」）后，配音会报 `Requesting secret ... timed out`。批次开头先读一次密钥，放进进程内变量或 `AZURE_SPEECH_KEY` 环境变量再逐支渲染，结束后清除。
- 前端掉线时运行时通常仍在执行，只是输出滞后。刷新页面即可重新接上；不要重跑单元，否则会打断正在渲染的任务。
- 网页 `files.download` 下载上百 MB 常常静默失败，Chrome 还会拦截同站点的连续自动下载。批量成片先在 Colab 打成一个 zip 放进 Drive，再从 Drive 网页下载。

## 批量渲染多支

- 优先用 CLI 逐支调用 `run_explainer_cli.py ... --keep --archive-drive "<…>/v1 · …"`，最后一支跑完再 `colab stop`。版本目录已存在会直接报错，所以重跑整批时只会补齐失败或缺失的那几支。
- 每支在 CPU 高内存运行时上约 10–13 分钟（4K、70 秒左右）。某支失败时记下原因，继续跑下一支，不中断整批。
- 旁白必须装得进所属镜头的时间窗。`motion-use voiceover` 在 retime 之前，会按实测时长逐镜头校验；任何一句超窗，就报 `narration exceeds its … shot window`，整支失败。英文标识符（skill 名、命令）比中文念得慢，估时偏短，调用写法这类镜头要多留余量。超窗时，缩短台词或调整镜头时间。

## 声音与线性响度

旁白发抖或带噪，多半出在 ffmpeg `loudnorm`：即使写了 `linear=true`，线性增益若超过真峰值上限就会悄悄退回 `dynamic` 限幅。TTS 通常约 −24 LUFS、峰值约 −4 dBTP，拉到 −14 LUFS 必然触发。

- 渲染关闭内置标准化（`motion-use render --no-normalize`），交由 `scripts/finish_video.py` 处理：60 Hz 高通 + 2:1 轻压缩，按实测峰值回落响度目标（讲解片约 −18 LUFS），并断言 `normalization_type == linear`。
- 保持立体声 AAC，不降单声道 `-ac 1`（同相叠加约 +3 dB 易顶破 0 dBTP）。
- 测试脚本需用音量有起伏的信号（LRA 为 0 的纯正弦不允许线性模式）。

## 压制与交付核验

```sh
python3 scripts/finish_video.py out/film.mp4 deliver/film.mp4 --target-mb 5
```

- `finish_video.py` 面向带旁白成片：音频先处理并直接封装不二次编码；视频按时长倒推码率做两遍 x264（`-tune animation`，长 GOP，faststart）后整段解码校验，输出体积、SHA-256、响度、真峰值和解码错误。扁平色块 4K 讲解片 90 秒压到 5 MB 依然清晰；网格与噪点尽量静态化。
- 看分镜图时逐镜头核对自绘文字：出现 □ 即为缺字体（见上文「中文字体回退」），修好再归档，不能只看字幕正常就交付。
- 分镜图：`scripts/storyboard.py` 按重排后的 `film.json` 取每个镜头中点帧并标注镜头 id 与旁白开头。
- 同版本目录应配齐：成片 MP4、封面 PNG、分镜图 JPG、验收记录 JSON、重排后 `film.json` 与不含 `out/` 的可编辑工程 zip。
