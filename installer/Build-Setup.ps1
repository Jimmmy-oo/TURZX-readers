param(
    [Parameter(Mandatory=$true)][string]$Stage,
    [string]$Iscc="ISCC.exe",
    [string]$Python="python"
)
$ErrorActionPreference="Stop"
$Stage=(Resolve-Path -LiteralPath $Stage).Path
$env:TEMP=Join-Path $Stage "tmp"
$env:TMP=$env:TEMP
$notices=Join-Path $Stage "notices"
New-Item -ItemType Directory -Force $env:TEMP,$notices |Out-Null
if((Get-FileHash "$Stage/vendor/bin/ffmpeg.exe").Hash -ne "ED8F66CB877087A96F5BBB40A2944F0E764F2AD8870D5CB647360D912E62BC07"){throw "Use Gyan FFmpeg 9.1 essentials x64"}
if((Get-FileHash "$Stage/cn.isl").Hash -ne "E0B0B350E2245F3C5E65586DFE43D574F6E7F06F2261149ABA284954B3FC9A8D"){throw "Check ChineseSimplified.isl version"}
Copy-Item -LiteralPath "$Stage/vendor/LICENSE" -Destination "$notices/FFmpeg-GPLv3.txt"
Copy-Item -LiteralPath "$Stage/vendor/README.txt" -Destination "$notices/FFmpeg-build-and-source.txt"
& $Python -c "from importlib import metadata as m;from pathlib import Path;import sys,shutil
d=Path(sys.argv[1])
shutil.copyfile(Path(sys.base_prefix)/'LICENSE.txt',d/'Python.txt')
for n in ('Pillow','nrbf','PyInstaller'):
 dist=m.distribution(n)
 for i,p in enumerate(f for f in dist.files if '/licenses/' in str(f)):
  shutil.copyfile(dist.locate_file(p),d/(n+str(i)+'.txt'))
" $notices
if($LASTEXITCODE){throw "Failed to collect licenses"}
[IO.File]::WriteAllText("$Stage/enabled.cfg","1")
[IO.File]::WriteAllText("$Stage/disabled.cfg","0")
& $Iscc "/DStage=$Stage" (Join-Path $PSScriptRoot "TurzxReader.iss")
if($LASTEXITCODE){throw "ISCC failed"}
