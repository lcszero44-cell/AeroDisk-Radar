@echo off
setlocal EnableDelayedExpansion

cd /d "%~dp0"
set "APP_DIR=%CD%"
set "EXE_PATH=%APP_DIR%\AeroDiskRadar.exe"
set "ICON_PATH=%APP_DIR%\assets\aerodisk.ico"

echo ============================================================================
echo   AeroDisk Radar - Setup, Icone Exclusivo ^& Compilacao Automatizada
echo   Diretorio: %APP_DIR%
echo ============================================================================
echo.

set "PY_CMD="
py -3.12 --version >nul 2>&1
if !errorlevel! equ 0 (
    set "PY_CMD=py -3.12"
) else (
    python --version >nul 2>&1
    if !errorlevel! equ 0 (
        set "PY_CMD=python"
    ) else (
        echo [ERRO] Python 3.11+ nao encontrado no PATH. Instale o Python e tente novamente.
        if /i not "%~1"=="--no-pause" pause
        exit /b 1
    )
)
echo [1/6] Usando interpretador: !PY_CMD!

if not exist ".venv\Scripts\python.exe" (
    echo [2/6] Criando ambiente virtual isolado ^(.venv^)...
    !PY_CMD! -m venv .venv
    if !errorlevel! neq 0 (
        echo [ERRO] Falha ao criar ambiente virtual.
        if /i not "%~1"=="--no-pause" pause
        exit /b 1
    )
) else (
    echo [2/6] Ambiente virtual .venv ja existe.
)

set "VENV_PY=%APP_DIR%\.venv\Scripts\python.exe"

echo [3/6] Instalando dependencias de requirements.txt...
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -r requirements.txt
if !errorlevel! neq 0 (
    echo [ERRO] Falha ao instalar dependencias.
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)

echo [4/6] Gerando icone exclusivo AeroDisk Radar ^(assets\aerodisk.ico^)...
"%VENV_PY%" generate_icon.py
if !errorlevel! neq 0 (
    echo [ERRO] Falha ao gerar icone exclusivo.
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)

if exist "%APP_DIR%\NexusCleanerPro.exe" del /f /q "%APP_DIR%\NexusCleanerPro.exe" >nul 2>&1
if exist "%EXE_PATH%" del /f /q "%EXE_PATH%" >nul 2>&1

echo [5/6] Compilando AeroDiskRadar.exe ^(--icon=assets\aerodisk.ico --uac-admin^)...
"%VENV_PY%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --noconsole ^
    --uac-admin ^
    --name "AeroDiskRadar" ^
    --icon "%ICON_PATH%" ^
    --distpath "%APP_DIR%" ^
    --workpath "%APP_DIR%\build_tmp" ^
    --specpath "%APP_DIR%\build_tmp" ^
    --add-data "%APP_DIR%\frontend;frontend" ^
    --add-data "%ICON_PATH%;assets" ^
    --collect-submodules "pystray" ^
    --hidden-import "pystray._win32" ^
    --collect-data "webview" ^
    --collect-binaries "webview" ^
    --collect-submodules "webview" ^
    --hidden-import "uvicorn.logging" ^
    --hidden-import "uvicorn.loops" ^
    --hidden-import "uvicorn.loops.auto" ^
    --hidden-import "uvicorn.protocols" ^
    --hidden-import "uvicorn.protocols.http" ^
    --hidden-import "uvicorn.protocols.http.auto" ^
    --hidden-import "uvicorn.protocols.websockets" ^
    --hidden-import "uvicorn.protocols.websockets.auto" ^
    --hidden-import "uvicorn.lifespan" ^
    --hidden-import "uvicorn.lifespan.on" ^
    --hidden-import "win32gui" ^
    --hidden-import "win32con" ^
    --hidden-import "win32process" ^
    --hidden-import "send2trash" ^
    --hidden-import "backend.security_gaming" ^
    --hidden-import "backend.total_optimizer" ^
    --hidden-import "backend.process_tools" ^
    "%APP_DIR%\launcher.py"

if !errorlevel! neq 0 (
    echo [ERRO] Falha na compilacao com PyInstaller.
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)

if exist "%APP_DIR%\build_tmp" rmdir /s /q "%APP_DIR%\build_tmp"

echo [6/6] Removendo atalho antigo, criando AeroDisk Radar.lnk e atualizando cache de icones...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$desktop = [Environment]::GetFolderPath('Desktop'); $oldLnk = Join-Path $desktop 'NexusCleaner Pro.lnk'; if (Test-Path $oldLnk) { Remove-Item -Force $oldLnk; Write-Host ('Atalho antigo removido: ' + $oldLnk) }; $ws = New-Object -ComObject WScript.Shell; $lnkPath = Join-Path $desktop 'AeroDisk Radar.lnk'; $sc = $ws.CreateShortcut($lnkPath); $sc.TargetPath = '%EXE_PATH%'; $sc.WorkingDirectory = '%APP_DIR%'; $sc.IconLocation = '%ICON_PATH%,0'; $sc.Description = 'AeroDisk Radar - Storage Radar & Performance (Administrador)'; $sc.Save(); Write-Host ('Novo atalho criado em: ' + $lnkPath)"

ie4uinit.exe -show >nul 2>&1

echo.
echo ============================================================================
echo   COMPILACAO DO AERODISK RADAR CONCLUIDA COM SUCESSO!
echo   Executavel: %EXE_PATH%
echo   Icone:      %ICON_PATH%
echo   Atalho:     %USERPROFILE%\Desktop\AeroDisk Radar.lnk
echo ============================================================================
echo.
if /i not "%~1"=="--no-pause" pause
exit /b 0