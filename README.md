# 图显阅读器

Windows 上的图灵智显 8.8 英寸阅读器和硬件监控工具。双击 TurzxReader.exe 可运行。请保留同目录的 _internal。软件直接连接 USB 小屏。

## 全屏主题

把 8.8 英寸主题包解压到软件目录，可保留外层 88inchtheme 文件夹。程序也识别直接放在软件目录下的 theme 和 video 文件夹。

```text
TurzxReader.exe
88inchtheme/
  theme/4801920/*.turtheme
  video/4801920/*.mp4
  video/4801920/*.h264
tools/ffmpeg.exe
```

在主窗口的「全屏主题」下拉列表选择。旁边的「翻转 180°」单独控制全屏主题方向，小说区有自己的翻转设置。运行期间添加主题后，可在「显示」菜单刷新本地主题。主题解析使用原布局、内嵌图片和关联视频。全屏主题优先由小屏从 SD 卡播放背景动画，电脑发送 CPU、GPU、内存、显存、GPU 温度和网速等实时数据层。SD 卡不可用或固件会在叠加时停止 SD 播放，电脑改送本地缓存的压缩 H.264，由小屏解码。小屏无法解码时回退到电脑合成。原生横屏视频会先校正到主题图层的方向。只有动画的主题也会显示基本监控数据。原生主题文字沿用原始字号、文字基线和左中右对齐。可以把已有的原厂字体文件放在软件目录的 theme-fonts 文件夹。缺少字体时使用 Windows 字体。部分仪表样式和本机没有数据来源的字段仍可能与原主题有差异。

电脑运行阅读器时显示实时监控。SD 卡上缓存主题背景供退出后独立播放，已有缓存直接复用，首次写入时核验长度。导入视频首次生成 SD 缓存和回退到电脑播放时使用 FFmpeg，放在 tools/ffmpeg.exe 或 PATH 中。软件会在本地保留生成过的 .theme-cache。

「显示 → 读取 SD 卡视频」会列出卡上已有的 H.264 文件。直接选用此列表中的文件会沿用视频编码时的方向。直接选择 SD 视频时暂停硬件采样，按独立视频播放。

## 阅读和托盘

- **↑ / ↓** 仅在阅读模式全局按行滚动，可在窗口设置 2–9 行，默认 5 行。切回全屏会释放这两个键。
- **End** 在所选全屏主题和阅读模式之间切换。小屏解码动画时，阅读区仅在翻页、排版设置或仪表读数改变时更新。
- **×** 收到托盘，小屏保持当前阅读或全屏模式，全局快捷键继续可用。右键托盘图标退出后释放快捷键，SD 卡可用时保留所选全屏背景。
- **Ctrl+G** 跳章，底色可选羊皮纸、白色、黑色和护眼绿。进度和设置写入 EXE 同目录的 reading-progress.json。
- 加 **--tray** 可从托盘启动并恢复上次的显示模式。启动时暂被占用的快捷键会自动重试。USB 断开后会自动尝试恢复当前显示模式。

## 从源码构建

使用 Windows Python 3.12，安装 requirements.txt 中的依赖，然后运行 build.ps1。生成文件位于 dist/TurzxReader。内置默认画面和程序资源取自仓库现有的 _internal。额外的官方主题包、FFmpeg 程序和阅读进度由使用者自行在本地配置。

## 运行测试

测试不依赖真机，通过模拟传输覆盖协议编解包、命令路径与纯逻辑函数。使用 Windows Python 3.12（`D:\Software\Python312\python.exe`），先安装测试依赖再运行：

```text
python -m pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

覆盖范围：

- `tests/test_protocol.py`：协议编解包（`make_packet`）、102 PNG、121 H.264 流、111/112 停止顺序、断线重连、SD 叠加停播回退、目录轮询残留等；
- `tests/test_jx13_input.py`：JX-13 遥控器手势与媒体键输入；
- `tests/test_reader_logic.py`：纯逻辑函数——编码探测（UTF-16/UTF-8/GB18030）、中文避头尾换行（行尾开括号、行首标点禁则）、章节目录扫描、偏移校验。

设备 / 驱动 / 固件兼容矩阵见 `docs/compatibility.md`。

[8.8 英寸 USB 协议参考](https://github.com/phstudy/turing-smart-screen-cli) · [FFmpeg](https://ffmpeg.org/download.html)
