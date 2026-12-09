# 在 Colab 渲染 motion-use 讲解片

适用于不需要 GPU 的代码动画讲解片：Chrome 系统库、motion-use 安装、渲染、响度处理、压制与 Drive 归档全部放在 Colab 云端，本机只编辑工程并接收几 MB 级的最终成品。

## 首选：`google-colab-cli` 一键云端渲染

```sh
python3 scripts/run_explainer_cli.py ./my-explainer --out ./deliver \
  --target-mb 5 \
  --archive-drive "<project>/<work>/v1 · <note> · <commit>"
```

- **高内存 CPU 提速**：默认申请 `--high-mem`（8 核高内存 4K 90 秒约 8 分钟；普通 2 核约 35 分钟），完成后自动 `colab stop` 释放运行时；需要连续重渲再加 `--keep`。
- **无 `files.upload/download` 坑**：CLI 通过 Contents API 传几 MB 工程 zip 并拉回成片、封面、分镜图、验收记录和重排后的 `film.json`，彻底避开网页上传改名 `(1)` 与大下载静默失败。
- **Drive API 归档**：指定 `--archive-drive` 时，Colab VM 内直接调 `scripts/archive_drive.py --api` 建新版本目录（目录已存在直接报错，保留旧版与旧链接；上传中断后加 `--resume` 续传，只在该目录里全是本次文件且 MD5 一致时接着传），上传后按服务端 `md5Checksum` 校验，无需交互式 `drive.mount`。在本机归档时同样可用：`uv run --with google-api-python-client --with google-auth python archive_drive.py --api …`，令牌文件由 `colab_bridge.mint_drive_access_token()` 换取后写入 0600 临时文件。
- **配音密钥策略**：工程已带 `voiceover/<lang>/<shot>.mp3` 时云端直接跳过配音（零密钥出本机）；缺少配音时默认 `--tts auto`（有 `AZURE_SPEECH_KEY` 则经一次性远端文件走 Azure，未配置时自动使用免费 **Kokoro-82M (`zm_yunxi`)** 在 CPU 端合成，内置中文句号换行防截断与 `API`/`GPU`/`GB` 读法适配，也可用 `--tts kokoro` 显式指定）。Kokoro 作为 motion-use 的 `engine: "command"` 语音桥运行：由 `motion-use voiceover --allow-code` 调用，写入旁白清单供 retime 校验，成片的 film.json 也如实记录 Kokoro 与所用声音。`rate` 按百分比换算为 Kokoro 语速。合成后的音频随版本保留。
- **读音与中英混读**：用 `{"say","text"}` 把朗读稿与字幕分开，专名读音统一写进 `voiceover.lexicon`（只作用于 `say`；值写成 `/音标/` 则绕过英文 G2P 直接用该音素，可用英文 G2P 输出作参照校准）；Kokoro 的 `KPipeline(lang_code="z")` 带 `en_callable`，英文词（Codex、Owner 等）按英文念，不再被中文 G2P 逐字乱读。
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
