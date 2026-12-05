# 在 Colab 渲染 motion-use 讲解片

适用于不需要 GPU 的代码动画讲解片：配音、渲染、压缩、归档都放在 Colab，本机只编辑工程。

## 工作目录放 Drive

挂载 Drive 后在 `MyDrive/<项目>/<作品>/` 原地放工程、配音缓存和产物，每次交付新建 `vN · <说明> · <来源 commit>` 目录（`exist_ok=False`），旧版本保留。尽量不走 `files.upload` / `files.download`：上传同名文件会被改名为 `name (1).ext`，几十 MB 的下载常常静默失败。必须上传时按 SHA-256 找到实际文件再改名。

运行时会断开，`/content` 下的产物随之丢失。长流程写成一个脚本顺序执行，每步打印 `[秒数] 步骤`，最后打印完成标记；中间结果写 Drive，断开后从已落盘的步骤继续。在同一笔记本里运行新单元会中断正在执行的单元，等完成标记出现后再运行下一个。

## 运行时准备

- CPU 运行时可以渲染。4K、90 秒的片子：2 核约 35 分钟，8 核高内存约 8 分钟。
- motion-use 用 Chrome 逐帧渲染，Colab 镜像缺系统库，先装：
  `apt-get install -y libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 libatspi2.0-0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2t64`
- Azure 配音密钥保存在 Colab Secrets，用 `google.colab.userdata.get(...)` 读出后只放进子进程的 `env`，用完 `del`；不打印，也不写进笔记本正文和日志。

## 声音

旁白有杂音，多半出在响度标准化：ffmpeg `loudnorm` 即使写了 `linear=true`，线性增益一旦会突破真峰值上限，就悄悄退回 `dynamic` 限幅，人声听起来发抖、带噪。TTS 片段通常约 −24 LUFS、峰值约 −4 dBTP，提到 −14 LUFS 时必然触发。

- 渲染时关闭渲染器自带的标准化（motion-use：`render --no-normalize`），交给 `scripts/finish_video.py` 处理：先 60 Hz 高通加 2:1 轻压缩，再按实测峰值降低响度目标，保证线性模式可行，并断言 `normalization_type == linear`。讲解片落在 −18 LUFS 左右即可。
- 不要用 `-ac 1` 把双声道降成单声道：同相的两个声道叠加后约升高 3 dB，真峰值会超过 0 dBTP。保持立体声 AAC，按解码后的真峰值调整增益。
- 纯正弦这类 LRA 为 0 的信号，ffmpeg 不允许线性模式；测试脚本时要用音量有起伏的信号。

## 压缩到指定体积

```sh
python3 scripts/finish_video.py out/film.mp4 deliver/film.mp4 --target-mb 5
```

只压体积、不处理声音的普通视频，用同仓库的 [`video-compress`](../../video-compress)。本脚本面向配音成片：音频先处理好，再原样封装进成片，不会二次编码。脚本按时长倒推码率，做两遍 x264 编码（`-tune animation`，长 GOP），开启 faststart，然后整段解码，输出体积、SHA-256、响度、真峰值和解码错误。以扁平色块为主的 4K 讲解片，90 秒压到 5 MB（视频约 370 kbps）画面仍然清晰；背景网格、噪点纹理这类逐帧变化的元素很费码率，做成静态的再压。

## 交付与回读

- 成片、关键帧分镜图、验收记录（规格、响度、渲染器 verify 结果）、可编辑工程 zip（不含 `out/` 和缓存）放在同一个版本目录里。
- 分镜图：`python3 scripts/storyboard.py film.mp4 film.json 分镜.jpg --title ... --font <中文字体.ttf>`。按重排后 film.json 里每个镜头的中点取帧，标注镜头 id 和旁白开头。
- 刚写入的文件只要 FUSE 缓存还在，SHA 就一定一致。`scripts/archive_drive.py "<Drive 版本目录>" 文件...` 会新建版本目录（目录已存在时直接报错），复制文件后执行 `drive.flush_and_unmount()` 和 `force_remount`，再重新计算 SHA，不一致就失败。
- 需要本机副本时，在 Colab 内把版本目录打成一个 zip 再下载，并用 SHA 核对。浏览器下载目录不一定是 `~/Downloads`，按文件名查找。
