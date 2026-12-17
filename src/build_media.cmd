@echo off
setlocal
if "%~1"=="" exit /b 2
set "vswhere=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "tokens=*" %%a in ('"%vswhere%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do set "tools=%%a"
if not defined tools exit /b 3
call "%tools%\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 4
pushd "%~1" || exit /b 5
cl.exe /nologo /utf-8 /EHsc /std:c++20 /O1 /MT /LD "%~dp0turzx_media.cpp" windowsapp.lib ole32.lib user32.lib /link /OUT:turzx_media.dll /OPT:REF /OPT:ICF
if errorlevel 1 exit /b 1
cl.exe /nologo /utf-8 /O1 /MT "%~dp0reader_guard.cpp" /link /OUT:ReaderGuard.exe /SUBSYSTEM:WINDOWS /OPT:REF /OPT:ICF
set rc=%errorlevel%
popd
exit /b %rc%
