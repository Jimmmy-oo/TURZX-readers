#define Version "0.3.1"
#ifndef Stage
  #error Define Stage with the absolute path of the prepared release
#endif

[Setup]
AppId=Jimmmy-oo.TurzxReader
AppName=图显阅读器
AppVersion={#Version}
AppVerName=图显阅读器 {#Version}
AppPublisher=Jimmmy-oo
AppPublisherURL=https://github.com/Jimmmy-oo/TURZX-readers
AppUpdatesURL=https://github.com/Jimmmy-oo/TURZX-readers/releases
AppMutex=Local\TURZX.Reader.88
DefaultDirName={localappdata}\Programs\TurzxReader
DisableProgramGroupPage=yes
DisableWelcomePage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
MinVersion=10.0.17763
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
SetupIconFile={#Stage}\dist\TurzxReader\_internal\reader.ico
UninstallDisplayIcon={app}\TurzxReader.exe
UninstallDisplayName=图显阅读器
VersionInfoVersion={#Version}.0
VersionInfoCompany=Jimmmy-oo
VersionInfoDescription=图显阅读器 Windows x64 安装程序
OutputDir={#Stage}\release
OutputBaseFilename=TurzxReader-{#Version}-windows-x64-Setup
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
UsePreviousTasks=yes
ChangesAssociations=no

[Languages]
Name: "zhCN"; MessagesFile: "{#Stage}\cn.isl"

[Messages]
SelectTasksDesc=选择需要的功能
SelectTasksLabel2=已包含动态主题、海洋馆待机动画、视频组件和运行库。连接 8.8 英寸 USB 小屏后，程序会检测 Windows 自带的 WinUSB 驱动。
ButtonNext=下一步(&N) >
SetupAppRunningError=请先在系统托盘中右键单击图显阅读器，选择“退出阅读器”，然后重试。
UninstallAppRunningError=请先从系统托盘退出图显阅读器，然后重试卸载。

[Tasks]
Name: "jx13"; Description: "启用 JX-13 蓝牙遥控器（需在 Windows 中配对）"; GroupDescription: "可选设备"; Flags: unchecked
Name: "desktop"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式与启动"
Name: "startup"; Description: "登录 Windows 后自动在托盘运行"; GroupDescription: "快捷方式与启动"; Flags: unchecked

[Files]
Source: "{#Stage}\dist\TurzxReader\TurzxReader.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\dist\TurzxReader\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs
Source: "{#Stage}\standby\ocean-normal.h264"; DestDir: "{app}\standby"; Flags: ignoreversion
Source: "{#Stage}\standby\ocean-flip.h264"; DestDir: "{app}\standby"; Flags: ignoreversion
Source: "{#Stage}\standby\素材授权.txt"; DestDir: "{app}\standby"; Flags: ignoreversion
Source: "{#Stage}\vendor\bin\ffmpeg.exe"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "{#Stage}\notices\*"; DestDir: "{app}\licenses"; Flags: ignoreversion
Source: "{#Stage}\enabled.cfg"; DestDir: "{app}"; DestName: "jx13.cfg"; Tasks: jx13; Flags: ignoreversion
Source: "{#Stage}\disabled.cfg"; DestDir: "{app}"; DestName: "jx13.cfg"; Tasks: not jx13; Flags: ignoreversion
Source: "使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\图显阅读器"; Filename: "{app}\TurzxReader.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\图显阅读器"; Filename: "{app}\TurzxReader.exe"; WorkingDir: "{app}"; Tasks: desktop

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TurzxReaderSetup"; ValueData: """{app}\TurzxReader.exe"" --tray"; Tasks: startup; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "TurzxReaderSetup"; Tasks: not startup; Flags: deletevalue

[Run]
Filename: "{app}\TurzxReader.exe"; Description: "启动图显阅读器"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent
Filename: "ms-settings:bluetooth"; Description: "打开 Windows 蓝牙设置以配对 JX-13"; Tasks: jx13; Flags: postinstall shellexec nowait skipifsilent unchecked

[Code]
var
  ProbeText: String;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Status: Integer;
begin
  if CurStep <> ssPostInstall then Exit;
  ProbeText := '检测未完成。启动后请在设置中重新连接小屏。';
  if Exec(ExpandConstant('{app}\TurzxReader.exe'), '--check-device', ExpandConstant('{app}'),
          SW_HIDE, ewWaitUntilTerminated, Status) then begin
    Log(Format('TurzxReader USB check = %d', [Status]));
    case Status of
      0: ProbeText := '已连接图灵智显 8.8 英寸小屏，WinUSB 收发端点正常。';
      10: ProbeText := '暂未检测到 1CBE:0088 小屏。请接好 USB 数据线并选择 USB 副屏模式。程序启动后会自动重连。';
      11: ProbeText := '发现多块同型号小屏。请只连接一块后再试。';
      12: ProbeText := '小屏被占用或拒绝访问。请退出官方 TURZX 后重新连接。';
      13: ProbeText := 'WinUSB 初始化失败。请在设备管理器中检查此设备的驱动，详见安装目录内的使用说明。';
    end;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpFinished then
    WizardForm.FinishedLabel.Caption := ProbeText;
end;
