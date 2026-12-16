# 制作 Windows x64 安装程序

保留仓库根目录的 `standby/`，安装脚本会直接从该目录打包两个方向的海洋馆动画及素材授权。媒体组件需要 Visual Studio C++ x64 构建工具和 Windows SDK。

在干净的仓库根目录运行 `build.ps1`，将输出留在 `dist/TurzxReader`，不要把运行过的程序目录用作打包源。安装脚本使用 Inno Setup 6.6.1，按当前用户安装，不更改系统驱动。

1. 安装或便携解包 [Inno Setup 6.6.1](https://github.com/jrsoftware/issrc/releases/tag/is-6_6_1)。
2. 将 [简体中文语言文件](https://raw.githubusercontent.com/jrsoftware/issrc/6ef32198ef1f7b7b375cd4b6b90896c2a58eb4c2/Files/Languages/ChineseSimplified.isl) 原样存为仓库根目录的 `cn.isl`。
3. 获取 [Gyan FFmpeg 9.1 essentials x64](https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.7z)，压缩包 SHA-256 为 `835b9a733445ba7a56a37a26cf7bde84e2f3ce7da2a8ec984276bb2abb1b922c`。把压缩包中顶层目录内的 `bin/ffmpeg.exe`、`LICENSE`、`README.txt` 按原相对路径放入根目录下的 `vendor`。程序通过独立进程调用 FFmpeg。[上游源代码](https://github.com/FFmpeg/FFmpeg/tree/74e4393595) 和构建信息见 [发行页](https://github.com/GyanD/codexffmpeg/releases/tag/9.1)。
4. 在同一个 Python 环境运行以下命令。生成的 EXE 在 `release` 文件夹中。

```powershell
.\installer\Build-Setup.ps1 -Stage $PWD.Path -Iscc "ISCC.exe"
```

默认不启用蓝牙遥控或开机启动。静默安装可用 `/VERYSILENT /NORESTART /TASKS="desktop,jx13,startup"` 选择需要的任务。安装目录内的 `jx13.cfg` 是安装选项，1 表示开启，0 表示关闭。缺少此文件的旧便携版保留原有遥控行为。

安装程序执行 `TurzxReader.exe --check-device`，不发送画面或改写 SD 卡。退出码 0 表示已打开 WinUSB 接口并找到收发端点，10 表示未找到接口，11 表示检测到多块同型号屏，12 表示占用或权限问题，13 表示初始化失败。此检测不验证实体屏显示。
