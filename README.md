# 图显阅读器

在图灵智显 8.8 英寸小屏上，一边看小说，一边看电脑负载。按一次 **End** 就能在阅读和全屏监控之间切换，收起主窗口后也能继续翻页。

![横屏阅读示例，左侧显示内存、CPU、GPU 和温度，右侧为羊皮纸配色的小说正文及整书进度线](docs/images/reading.png)

[下载 v0.3.0 安装包](https://github.com/Jimmmy-oo/TURZX-readers/releases/download/v0.3.0/TurzxReader-0.3.0-windows-x64-Setup.exe) · [SHA-256 校验文件](https://github.com/Jimmmy-oo/TURZX-readers/releases/download/v0.3.0/TurzxReader-0.3.0-windows-x64-Setup.exe.sha256) · [安装和连接](#安装包与设备连接) · [模式预览](#模式预览) · [设备兼容性](docs/compatibility.md) · [版本记录与 SHA-256](https://github.com/Jimmmy-oo/TURZX-readers/releases)

适用于 Windows x64 和 1920 × 480 横屏，USB 设备 ID 为 `1CBE:0088`。程序直接连接小屏，无需运行官方 TURZX。

> **推荐使用 v0.3.0 安装包**。已包含 Windows 运行库、播放器识别组件、FFmpeg、动态主题和海洋馆动画。安装时可选 JX-13 蓝牙遥控和登录自启。升级前请从托盘退出旧版，再安装到原目录。

## 直接使用仓库版（可选）

**main 分支已包含 v0.3.0 发布后的更新。** 仓库版可在「设置 → 运行诊断」查看 USB 通信、重连和进程资源记录。配置保存后会同步生成 `reading-progress.bak`，主文件损坏时启动自动恢复。

- 全屏仪表、阅读侧栏和黑胶歌词复用未变化区域的压缩数据，减少重复编码。设备仍接收完整前景，背景动画独立播放。
- 预览区右上角的图钉可固定预览。最小化窗口后释放桌面预览图，恢复窗口后重新绘制，小屏继续运行。
- 托盘、任务栏和主窗口使用统一图标。

1. [下载 main 分支 ZIP](https://github.com/Jimmmy-oo/TURZX-readers/archive/refs/heads/main.zip)，解压到有写入权限的目录。保留 `TurzxReader.exe`、`_internal` 和 `standby` 的相对位置。
2. 如需生成黑胶动画、转换视频或导入图片，将 Windows x64 版 [FFmpeg](https://ffmpeg.org/download.html) 的可执行文件放在 `tools/ffmpeg.exe`。仓库不包含该工具。
3. 从托盘退出旧版及官方 TURZX，接好 USB 数据线，运行 `TurzxReader.exe`。使用预编译程序无需安装 Python。

升级前备份 `reading-progress.json`、`reader-cache/` 和 `animations/`，保留原有书籍、进度与导入的动画。避免同时启动两份阅读器。

## 模式预览

以下界面使用示例正文、歌词、监控数值和任务状态。小屏预览按原生 4∶1 比例展示，点击图片可放大。

### 小说阅读

从主窗口直接搜章节、跳转、换配色，也可把正文移到左侧。将 TXT 或无加密 EPUB 拖入窗口，会在书架中保存独立副本，当前阅读内容保持不变。TXT 自动识别「第145章」「第一四五章」「第一百四十五章」「第5话」或 Episode 标题，每本书也可单独选定识别规则。

![Windows 阅读器主界面，包含小屏预览、模式切换、章节跳转、滚动行数、阅读配色、翻转和亮度控制](docs/images/desktop.png)

在「排版、净化与进度」里，可用底部细线显示整书进度或章节进度，也可以隐藏。阅读亮度与其他模式的亮度分开保存。

### 全屏监控

![全屏监控预览，三个仪表显示内存、CPU 和 GPU 占用，周围显示频率、温度、磁盘和网速](docs/images/monitor.png)

监控数值通常每秒更新一次。能读取哪些数据取决于硬件和驱动。内置主题与小说模式都能在顶部显示歌词或 AI 状态，两者互斥，也可全部关闭。

### 黑胶音乐

![黑胶唱片、歌曲进度条、剩余时间、逐字高亮的中文歌词和英文译文](docs/images/music.png)

洛雪音乐请开启本机开放 API，默认端口 `23330`。酷我、网易云等播放器可通过 Windows 媒体会话识别。可按播放器校准歌词延迟。封面、译文及逐字高亮取决于音源和歌词时间轴。

优先读取本地 LRC。开启「网易云自动补词」后，当本地缺少歌词且能识别歌曲 ID 时，程序会向网易云请求歌词。

### AI 任务

![Codex 和 agy 任务面板，按编号显示执行中、已完成和等待确认的示例任务](docs/images/ai.png)

从本机读取 Codex 和 Antigravity（agy）的近期状态。小屏显示任务编号、状态和时间，不展示对话正文、任务标题或文件路径。

### 锁屏待机

![原创珊瑚湾水族箱待机动画截图，热带鱼在珊瑚礁之间游动](docs/images/ocean.png)

在「设置」中选择锁屏后播放待机动画或息屏，解锁后恢复原模式和亮度。内置海洋馆动画为 32 秒循环。彻底退出可选择息屏或由 SD 卡续播，导入的动画需先写卡。设备断电重启后的自动播放取决于固件。

## 默认快捷键

| 操作 | 功能 |
| --- | --- |
| **End** | 全屏监控与小说阅读互切 |
| **↑ / ↓** | 仅在阅读模式全局生效，每次可滚动 2–9 行 |
| **Ctrl + G** | 主窗口聚焦章节栏，托盘模式呼出跳章小窗。Enter 确认，Esc 取消 |
| **×** | 收到托盘，保留当前显示模式。右键托盘图标可彻底退出并释放快捷键 |

## 安装包与设备连接

1. 使用 Windows 10 1809 或更高版本的 x64 系统。退出官方 TURZX 和其他占用小屏的软件，连接 USB 数据线，切到 USB 副屏模式。
2. 运行 Setup，选择当前用户可写的安装目录。桌面快捷方式默认开启，登录自启和 JX-13 默认关闭。安装完成页会报告 WinUSB 连接结果。尚未连接时也可安装，之后程序会尝试重连。
3. 使用 JX-13 时，勾选安装选项后在 Windows 蓝牙设置中配对。可在偏好设置中打开防误点区。安装包不安装键鼠过滤驱动，部分手势仍可能触发鼠标事件。重新运行安装包可更改选项。
4. 覆盖安装前请从托盘退出。升级和卸载保留阅读进度与个人文件。旧便携版用户可先复制 `reading-progress.json` 到新安装目录，避免两份程序同时自启。

本机识别到的兼容 ID 为 `USB\MS_COMP_WINUSB`，Windows 可[自动加载 WinUSB](https://learn.microsoft.com/windows-hardware/drivers/usbcon/winusb-installation)。安装向导只检测连接，不强制替换驱动。非中文 Windows 若缺少中文字体，请在系统语言选项中添加简体中文。

## 扩展主题

可选的官方主题包与字体需自行提供。将文件按以下结构放入安装目录，打开「主题库」刷新列表。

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

优先复用 SD 卡动画。卡不可用或固件不支持叠加时，可改由电脑传输 H.264 视频。在「主题库」可查看 SD 卡容量、刷新列表和管理视频，纯动画播放不叠加监控。第三方主题的布局、字体和部分仪表可能与官方软件有差异。

## 导入自己的动画

在「主题库」中导入 MP4、MOV、GIF、JPG、PNG 等视频或图片。转换后的素材保存在 `animations/`。从「我的动画」选择全屏播放或设为锁屏待机。写入 SD 卡时只保存当前方向。

## 开发与验证

构建环境为 Windows x64、Python 3.12 和 PowerShell。编译 Windows 媒体组件需要 Visual Studio C++ x64 构建工具与 Windows SDK。仓库中的 `_internal` 提供默认主题和运行资源。

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
.\build.ps1
Copy-Item -Recurse -Force .\standby .\dist\TurzxReader\
```

[制作安装包](installer/README.md) · [USB 协议参考](https://github.com/phstudy/turing-smart-screen-cli) · [FFmpeg 项目](https://ffmpeg.org/)
