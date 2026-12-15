# 图显阅读器

[下载 Windows x64 安装包](https://github.com/Jimmmy-oo/TURZX-readers/releases/download/v0.2.0/TurzxReader-0.2.0-windows-x64-Setup.exe) · [版本记录与 SHA-256](https://github.com/Jimmmy-oo/TURZX-readers/releases) · [设备兼容性](docs/compatibility.md)

直接控制图灵智显 8.8 英寸横屏（1920 × 480，USB `1CBE:0088`）。支持全屏监控、小说阅读、黑胶音乐和 AI 任务。安装包包含运行库、默认动态主题、H.264 动画和 FFmpeg。普通使用无需安装 Python 或官方 TURZX。

## 安装和连接

1. 使用 Windows 10 1809 或更高版本的 x64 系统。退出官方 TURZX 和其他占用小屏的软件，连接 USB 数据线，切到 USB 副屏模式。
2. 运行 Setup，选择当前用户可写的安装目录。桌面快捷方式默认开启，登录自启和 JX-13 默认关闭。安装完成页会报告 WinUSB 连接结果。尚未连接时也可安装，之后程序会尝试重连。
3. 使用 JX-13 时，勾选安装选项后在 Windows 蓝牙设置中配对。可在偏好设置中打开防误点区。安装包不安装键鼠过滤驱动，部分手势仍可能触发鼠标事件。重新运行安装包可更改选项。
4. 覆盖安装前请从托盘退出。升级和卸载保留阅读进度与个人文件。旧便携版用户可先复制 `reading-progress.json` 到新安装目录，避免两份程序同时自启。

本机识别到的兼容 ID 为 `USB\MS_COMP_WINUSB`，Windows 可[自动加载 WinUSB](https://learn.microsoft.com/windows-hardware/drivers/usbcon/winusb-installation)。安装向导只检测连接，不强制替换驱动。非中文 Windows 若缺少中文字体，请在系统语言选项中添加简体中文。

## 模式和快捷键

| 功能 | 用法 |
| --- | --- |
| 全屏监控 | 查看 CPU、GPU、内存、显存、磁盘和网络等。可用数据取决于硬件及驱动。 |
| 小说 | 打开 TXT 或无加密 EPUB。支持按章跳转、关键词搜索、2–9 行滚动、阅读配色和 180° 翻转。 |
| 黑胶音乐 | 另装洛雪音乐，在本机开启开放 API，端口 23330。封面、逐字歌词和译文取决于歌曲数据。 |
| AI 任务 | 在本机读取 Codex 和 Antigravity 的任务状态。全屏与小说模式可分别选择歌词、AI 状态或关闭叠加。 |
| End、↑、↓ | End 切换全屏和小说，方向键仅在阅读时全局占用。 |
| Ctrl + G | 主窗口内定位章节输入框，收到托盘后全局呼出跳章小窗。Enter 确认，Esc 取消。 |
| × | 隐藏窗口，保留小屏当前模式。托盘右键可切换模式、跳章或彻底退出。 |

## 扩展主题

可选的官方主题包与字体需自行提供。将文件按以下结构放入安装目录，打开「管理主题」并选择「刷新主题」。

```text
TurzxReader.exe
_internal/
tools/ffmpeg.exe
88inchtheme/
  theme/4801920/*.turtheme
  video/4801920/*.mp4
  video/4801920/*.h264
theme-fonts/
```

优先复用 SD 卡动画。卡不可用或固件不支持叠加时，可改由电脑传输 H.264 视频。选择「读取 SD 卡」可浏览卡内视频，纯动画播放不叠加监控。第三方主题的布局、字体和部分仪表可能与官方软件有差异。

## 开发与验证

在 Windows x64 上使用 Python 3.12 和 PowerShell。仓库中的 `_internal` 包含构建用默认资源。直接运行仓库 EXE 时保留该目录，另行提供 `tools/ffmpeg.exe`。安装版已包含视频组件。

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
.\build.ps1
```

[制作安装包](installer/README.md) · [USB 协议参考](https://github.com/phstudy/turing-smart-screen-cli) · [FFmpeg 项目](https://ffmpeg.org/)
