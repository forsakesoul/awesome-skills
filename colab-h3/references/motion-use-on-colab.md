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
- **Drive API 归档**：指定 `--archive-drive` 时，Colab VM 内直接调 `scripts/archive_drive.py --api` 建新版本目录（目录已存在直接报错，保留旧版与旧链接），上传后按服务端 `md5Checksum` 校验，无需交互式 `drive.mount`。
- **配音密钥策略**：工程已带 `voiceover/<lang>/<shot>.mp3` 时云端直接跳过配音（零密钥出本机）；缺少配音时，本机通过一次性远端文件传入 `AZURE_SPEECH_KEY`（读后即删，不走会记入 `history.jsonl` 的 `colab exec --env`），合成后的音频随版本保留。

## 网页笔记本兜底（挂载 Drive FUSE）

未用 CLI 时，可在 Colab 网页挂载 Drive，在 `MyDrive/<项目>/<作品>/` 放工程、配音缓存与产物，每次交付新建 `vN · <说明> · <来源 commit>` 目录（`exist_ok=False`）。

- `render_explainer.py` 自动在云端安装 Chrome 缺失库（`libnss3 ... libasound2t64`）与 `motion-use`，缺少旁白时回退读取 Colab Secret `AZURE_SPEECH_KEY`。
- FUSE 写入后执行 `python3 scripts/archive_drive.py "/content/drive/MyDrive/..." 文件...` 做 `flush_and_unmount()` + `force_remount` 回读校验 SHA-256。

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
- 分镜图：`scripts/storyboard.py` 按重排后的 `film.json` 取每个镜头中点帧并标注镜头 id 与旁白开头。
- 同版本目录应配齐：成片 MP4、封面 PNG、分镜图 JPG、验收记录 JSON、重排后 `film.json` 与不含 `out/` 的可编辑工程 zip。
