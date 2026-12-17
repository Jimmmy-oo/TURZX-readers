param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$assets = Join-Path $root "_internal"
$build = Join-Path $root "build"
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Path $build -Force | Out-Null
$tmp = Join-Path $build "tmp"
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
$env:TEMP = $tmp
$env:TMP = $tmp
$env:PYINSTALLER_CONFIG_DIR = Join-Path $build "cache"

& (Join-Path $root "src\build_media.cmd") $build
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$arguments = @("-m", "PyInstaller", "--add-binary", ((Join-Path $build "turzx_media.dll") + ":."), "--add-binary", ((Join-Path $build "ReaderGuard.exe") + ":."), "--noconfirm", "--onedir", "--windowed",
    "--name", "TurzxReader", "--icon", (Join-Path $assets "reader.ico"),
    "--distpath", $dist, "--workpath", $build, "--specpath", $build,
    "--exclude-module", "numpy", "--exclude-module", "matplotlib")
foreach ($name in "reader.ico", "blue-theme.webp", "blue-theme-full.webp") {
    $arguments += @("--add-data", ((Join-Path $assets $name) + ":."))
}
$arguments += @("--add-data", ((Join-Path $assets "sd_themes") + ":sd_themes"),
    (Join-Path $root "src\reader.py"))
& $Python @arguments
if ($LASTEXITCODE) { exit $LASTEXITCODE }
