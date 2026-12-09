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

在主窗口的「全屏主题」下拉列表选择。旁边的「翻转 180°」单独控制全屏主题方向，小说区有自己的翻转设置。运行期间添加主题后，可在「显示」菜单刷新本地主题。主题解析使用原布局、内嵌图片和关联视频。全屏主题默认由电脑把动画和 CPU、GPU、内存、显存、GPU 温度、网速等读数合成后发给小屏。原生横屏视频会先校正到主题图层的方向。只有动画的主题也会显示基本监控数据。原主题专用字体、部分仪表样式和本机没有数据来源的字段可能与官方效果有差异。

电脑运行阅读器时显示实时监控。SD 卡上缓存主题背景供退出后独立播放，已有缓存直接复用，首次写入时核验长度。视频解码及 SD 编码需要本机 FFmpeg，放在 tools/ffmpeg.exe 或 PATH 中。软件会在本地保留生成过的 .theme-cache。

「显示 → 读取 SD 卡视频」会列出卡上已有的 H.264 文件。直接选用此列表中的文件会沿用视频编码时的方向。卡内只有视频时，按独立视频播放。

## 阅读和托盘

- **↑ / ↓** 全局按行滚动，可在窗口设置 2–9 行，默认 5 行。
- **End** 在所选全屏主题和阅读模式之间切换。小说布局使用原有阅读界面。
- **×** 收到托盘，显示继续运行。右键托盘图标退出后释放快捷键，SD 卡可用时保留所选全屏背景。
- **Ctrl+G** 跳章，底色可选羊皮纸、白色、黑色和护眼绿。进度和设置写入 EXE 同目录的 reading-progress.json。
- 加 **--tray** 可从托盘启动，适合用作 Windows 登录启动项。

## 从源码构建

使用 Windows Python 3.12，安装 requirements.txt 中的依赖，然后运行 build.ps1。生成文件位于 dist/TurzxReader。内置默认画面和程序资源取自仓库现有的 _internal。额外的官方主题包、FFmpeg 程序和阅读进度由使用者自行在本地配置。

[8.8 英寸 USB 协议参考](https://github.com/phstudy/turing-smart-screen-cli) · [FFmpeg](https://ffmpeg.org/download.html)
