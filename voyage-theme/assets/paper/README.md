# 纸张阅读变体的资源

| 文件 | 来源与许可 |
| --- | --- |
| `cork.webp`、`fiber.webp`、`fiber-d.webp`、`torn.svg` | `textures.py` 生成，随仓库按 MIT 分发 |
| `scrib-light.svg`、`scrib-dark.svg`、`figure.svg` | 手写 SVG，MIT |
| `site-hand.woff2` | 悠哉字体（Yozai Medium）子集，**SIL OFL 1.1，不适用仓库的 MIT**，全文见 `OFL.txt`；修改版已改名为 Site Hand |
| `hand.txt` | 子集收录的字符 |

## 换文案后补字

子集只收了示例页的文字。标题、便签、分类这些手写体文字换了，就按自己的页面重裁，否则缺的字会用系统字体显示。字体原件从 https://github.com/lxgw/yozai-font 下载（示例使用的 `Yozai-Medium.ttf` SHA-256 为 `05f50f252b45197d0d6148a4abc3e37c7cd4cfdf03c955b57c25d53d924f835f`）。

```bash
pip install fonttools brotli
python font.py /path/to/Yozai-Medium.ttf /path/to/page1.html /path/to/page2.html
```

不带页面参数时读上一级的 `paper.html`。输出覆盖本目录的 `site-hand.woff2` 和 `hand.txt`。

## 重新生成纹理

```bash
pip install numpy pillow
python textures.py            # 写到本目录
```

`paper.css` 里的撕边是 `torn.svg` 的内联副本（`data:` URL）：Chrome 从本地文件打开页面时会拦掉指向文件的 mask。改了撕边要同步改那一行。

随机种子固定。NumPy 或 Pillow 版本不同时，压缩后的字节可能不一样。
