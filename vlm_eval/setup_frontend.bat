@echo off
chcp 65001 >nul 2>&1
title VLM Eval 前端部署

echo ============================================
echo   VLM Eval 前端一键部署
echo ============================================
echo.

:: 获取当前脚本所在目录
set "DEPLOY_DIR=%~dp0"
cd /d "%DEPLOY_DIR%"

:: 检查 Python
where pythonw >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未检测到 Python，请先安装 Python 3.8+
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

:: 获取 pythonw 路径
for /f "delims=" %%i in ('where pythonw') do set "PYTHONW=%%i"
for /f "delims=" %%i in ('where python') do set "PYTHON=%%i"

echo [1/4] 检测到 Python: %PYTHON%

:: 检查 paramiko
echo [2/4] 检查依赖 paramiko ...
"%PYTHON%" -c "import paramiko" >nul 2>&1
if %errorlevel% neq 0 (
    echo       正在安装 paramiko ...
    "%PYTHON%" -m pip install paramiko -q
    if %errorlevel% neq 0 (
        echo [错误] paramiko 安装失败，请手动执行: pip install paramiko
        pause
        exit /b 1
    )
)
echo       paramiko 已就绪

:: 检查前端文件
if not exist "%DEPLOY_DIR%vlm_eval_dashboard\index.html" (
    echo [错误] 未找到前端文件 vlm_eval_dashboard\index.html
    echo 请确保解压完整
    pause
    exit /b 1
)

echo [3/4] 前端文件检查通过

:: 创建开机自启动快捷方式
echo [4/4] 配置开机自启动 ...
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT=%STARTUP_DIR%\VLM_Eval_Services.lnk"

:: 使用 PowerShell 创建快捷方式
powershell -Command "$WshShell = New-Object -ComObject WScript.Shell; $Shortcut = $WshShell.CreateShortcut('%SHORTCUT%'); $Shortcut.TargetPath = '%PYTHONW%'; $Shortcut.Arguments = '\"%DEPLOY_DIR%start_services.pyw\"'; $Shortcut.WorkingDirectory = '%DEPLOY_DIR%'; $Shortcut.Description = 'VLM Eval Services'; $Shortcut.Save()"

if exist "%SHORTCUT%" (
    echo       开机自启动已配置
) else (
    echo       [警告] 自启动配置失败，可手动双击 start_services.pyw 启动
)

:: 立即启动服务
echo.
echo 正在启动服务 ...
start "" "%PYTHONW%" "%DEPLOY_DIR%start_services.pyw"

:: 等待服务就绪
ping -n 4 127.0.0.1 >nul 2>&1

:: 检查端口
netstat -an | findstr "127.0.0.1:5000" | findstr "LISTENING" >nul 2>&1
if %errorlevel% equ 0 (
    echo   本地 API 服务 (localhost:5000) ........ 已启动
) else (
    echo   本地 API 服务 (localhost:5000) ........ 启动中（可能需要几秒）
)

netstat -an | findstr "127.0.0.1:5001" | findstr "LISTENING" >nul 2>&1
if %errorlevel% equ 0 (
    echo   SSH 隧道 (localhost:5001) ............ 已启动
) else (
    echo   SSH 隧道 (localhost:5001) ............ 启动中（可能需要几秒）
)

netstat -an | findstr "0.0.0.0:8080" | findstr "LISTENING" >nul 2>&1
if %errorlevel% equ 0 (
    echo   HTTP 服务器 (localhost:8080) ......... 已启动
) else (
    echo   HTTP 服务器 (localhost:8080) ......... 启动中（可能需要几秒）
)

echo.
echo ============================================
echo   部署完成!
echo   浏览器访问: http://localhost:8080
echo.
echo   服务已设置为开机自动启动
echo   停止服务: python stop_services.py
echo   日志目录: %DEPLOY_DIR%logs\
echo ============================================
echo.

:: 自动打开浏览器
start http://localhost:8080

pause
