@echo off
setlocal EnableDelayedExpansion

cd /d "%~dp0"
set "APP_DIR=%CD%"
set "DIST_DIR=%APP_DIR%\dist"
set "RELEASE_DIR=%APP_DIR%\Release"
set "DIST_EXE=%DIST_DIR%\AeroDiskRadar.exe"
set "ROOT_EXE=%APP_DIR%\AeroDiskRadar.exe"
set "ICON_PATH=%APP_DIR%\assets\aerodisk.ico"

echo ============================================================================
echo   AeroDisk Radar v1.0 - Gerador de Release ^& Instalador Comercial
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
        echo [ERRO] Python 3.11+ nao encontrado no PATH.
        if /i not "%~1"=="--no-pause" pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Criando ambiente virtual isolado ^(.venv^)...
    !PY_CMD! -m venv .venv
    if !errorlevel! neq 0 exit /b 1
) else (
    echo [1/5] Ambiente virtual .venv pronto.
)

set "VENV_PY=%APP_DIR%\.venv\Scripts\python.exe"

echo [2/5] Instalando/atualizando dependencias ^(incluindo pystray e Pillow^)...
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -r requirements.txt
if !errorlevel! neq 0 (
    echo [ERRO] Falha ao instalar dependencias.
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)

echo [3/5] Gerando icone exclusivo ^(assets\aerodisk.ico^)...
"%VENV_PY%" generate_icon.py
if !errorlevel! neq 0 exit /b 1

if not exist "%DIST_DIR%" mkdir "%DIST_DIR%"
if not exist "%RELEASE_DIR%" mkdir "%RELEASE_DIR%"
if exist "%DIST_EXE%" del /f /q "%DIST_EXE%" >nul 2>&1

echo [4/5] Compilando dist\AeroDiskRadar.exe ^(--noconsole --uac-admin --icon=assets\aerodisk.ico^)...
"%VENV_PY%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --noconsole ^
    --uac-admin ^
    --name "AeroDiskRadar" ^
    --icon "%ICON_PATH%" ^
    --distpath "%DIST_DIR%" ^
    --workpath "%APP_DIR%\build_tmp" ^
    --specpath "%APP_DIR%\build_tmp" ^
    --add-data "%APP_DIR%\frontend;frontend" ^
    --add-data "%ICON_PATH%;assets" ^
    --collect-data "webview" ^
    --collect-binaries "webview" ^
    --collect-submodules "webview" ^
    --collect-submodules "pystray" ^
    --hidden-import "pystray._win32" ^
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
    "%APP_DIR%\launcher.py"

if !errorlevel! neq 0 (
    echo [ERRO] Falha na compilacao com PyInstaller.
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)

if exist "%APP_DIR%\build_tmp" rmdir /s /q "%APP_DIR%\build_tmp"

REM Sincronizar tambem no diretorio raiz e atualizar atalho da Area de Trabalho
copy /y "%DIST_EXE%" "%ROOT_EXE%" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command "$desktop = [Environment]::GetFolderPath('Desktop'); $ws = New-Object -ComObject WScript.Shell; $lnkPath = Join-Path $desktop 'AeroDisk Radar.lnk'; $sc = $ws.CreateShortcut($lnkPath); $sc.TargetPath = '%ROOT_EXE%'; $sc.WorkingDirectory = '%APP_DIR%'; $sc.IconLocation = '%ICON_PATH%,0'; $sc.Description = 'AeroDisk Radar - Otimizador Inteligente de RAM e Storage'; $sc.Save()"
ie4uinit.exe -show >nul 2>&1

echo [5/5] Verificando Inno Setup 6 ^(ISCC.exe^) para gerar o instalador comercial...
set "ISCC_EXE="
for %%P in (
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
    "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
) do (
    if exist %%P set "ISCC_EXE=%%~P"
)
if not defined ISCC_EXE (
    where ISCC.exe >nul 2>&1
    if !errorlevel! equ 0 (
        for /f "delims=" %%I in ('where ISCC.exe') do set "ISCC_EXE=%%I"
    )
)

if defined ISCC_EXE (
    echo [INNO SETUP] Encontrado: !ISCC_EXE!
    echo Compilando Release\AeroDiskRadar_Setup_v1.0.exe...
    "!ISCC_EXE!" "%APP_DIR%\installer.iss"
    if !errorlevel! neq 0 (
        echo [ERRO] Falha ao compilar o instalador com Inno Setup.
        if /i not "%~1"=="--no-pause" pause
        exit /b 1
    )
    echo.
    echo ============================================================================
    echo   INSTALADOR COMERCIAL GERADO COM SUCESSO!
    echo   Setup EXE:  %RELEASE_DIR%\AeroDiskRadar_Setup_v1.0.exe
    echo   Executavel: %DIST_EXE%
    echo ============================================================================
) else (
    echo [AVISO] Inno Setup 6 ^(ISCC.exe^) nao encontrado nesta maquina.
    echo Gerando pacote portatil comercial: Release\AeroDiskRadar_Portable.zip...
    set "PORTABLE_TMP=%RELEASE_DIR%\portable_stage"
    if exist "!PORTABLE_TMP!" rmdir /s /q "!PORTABLE_TMP!"
    mkdir "!PORTABLE_TMP!\assets"
    copy /y "%DIST_EXE%" "!PORTABLE_TMP!\AeroDiskRadar.exe" >nul
    copy /y "%ICON_PATH%" "!PORTABLE_TMP!\assets\aerodisk.ico" >nul
    (
        echo AeroDisk Radar v1.0 - Pacote Portatil Comercial
        echo ===============================================
        echo 1. Execute AeroDiskRadar.exe ^(solicitara elevacao de Administrador^).
        echo 2. Ao fechar no 'X', o app continua na Bandeja do Sistema mantendo o Piloto Automatico de RAM ^(^> 85%%^).
        echo 3. Para iniciar minimizado na bandeja: AeroDiskRadar.exe --minimized
    ) > "!PORTABLE_TMP!\LEIA-ME.txt"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$zip = '%RELEASE_DIR%\AeroDiskRadar_Portable.zip'; if (Test-Path $zip) { Remove-Item -Force $zip }; Compress-Archive -Path '%RELEASE_DIR%\portable_stage\*' -DestinationPath $zip -CompressionLevel Optimal; Write-Host ('Pacote portatil criado em: ' + $zip)"
    if exist "!PORTABLE_TMP!" rmdir /s /q "!PORTABLE_TMP!"
    echo.
    echo ============================================================================
    echo   PACOTE PORTATIL COMERCIAL PRONTO:
    echo   ZIP: %RELEASE_DIR%\AeroDiskRadar_Portable.zip
    echo.
    echo   Para gerar o instalador oficial AeroDiskRadar_Setup_v1.0.exe com 1 comando:
    echo       winget install JRSoftware.InnoSetup
    echo   Depois execute novamente: gerar_instalador_comercial.bat
    echo ============================================================================
)

echo.
if /i not "%~1"=="--no-pause" pause
exit /b 0