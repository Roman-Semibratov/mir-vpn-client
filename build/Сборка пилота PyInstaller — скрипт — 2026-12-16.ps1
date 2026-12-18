# -*- coding: utf-8 -*-
# Сборка пилота PyInstaller — скрипт — 2026-12-16
# Публичный репозиторий «МИР»: пилот-бандл ПК-клиента (обезличено от локальных путей).
# Источник: <корень репозитория>\tray_vpn.py
# Результат: <корень репозитория>\dist\mir-tray\ (onedir)
# pystray/PIL/tkinter должны попасть в бандл; скрытый импорт pystray._win32 (win32-бэкенд).
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File "<этот файл>"

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Корень репозитория — родитель папки build\ (путь подставляется при сборке)
$Root = Split-Path -Parent $PSScriptRoot
$venvPyInstaller = Join-Path $Root "venv\Scripts\pyinstaller.exe"
$src      = Join-Path $Root "tray_vpn.py"
$distRoot = Join-Path $Root "dist"
$work     = Join-Path $Root "build\work"
$spec     = Join-Path $Root "build"

Write-Host "== Шаг 1. Предусловия =="
if (-not (Test-Path $venvPyInstaller)) { throw "pyinstaller.exe не найден: $venvPyInstaller" }
if (-not (Test-Path $src)) { throw "Исходник не найден: $src" }
Write-Host "  Исходник (только чтение): $src"
Write-Host "  Сборка: $venvPyInstaller"

Write-Host "== Шаг 2. PyInstaller (onedir, windowed) =="
# Бренд «МИР»: иконки статуса кладутся в бандл (icons;icons), mir.ico — иконка exe.
$iconsDir = Join-Path $Root "icons"
$iconFile = Join-Path $iconsDir "mir.ico"
if (-not (Test-Path $iconsDir)) { throw "Папка иконок не найдена: $iconsDir" }
if (-not (Test-Path $iconFile)) { throw "Иконка не найдена: $iconFile" }
& $venvPyInstaller --noconfirm --clean --onedir --windowed `
    --name mir-tray `
    --icon "$iconFile" `
    --add-data "$iconsDir;icons" `
    --hidden-import pystray._win32 `
    --distpath "$distRoot" `
    --workpath "$work" `
    --specpath "$spec" `
    "$src"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller exit $LASTEXITCODE" }

Write-Host "== Шаг 3. Проверка бандла =="
$exe = Join-Path $distRoot "mir-tray\mir-tray.exe"
$internal = Join-Path $distRoot "mir-tray\_internal"
if (-not (Test-Path $exe)) { throw "exe не собран: $exe" }
Write-Host ("  mir-tray.exe: {0:N0} байт" -f (Get-Item $exe).Length)
foreach ($need in @("_tkinter.pyd", "python312.dll", "PIL", "pystray", "tcl8.6", "tk8.6", "icons")) {
    $found = Get-ChildItem -Path $internal -Filter $need -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $found) { $found = Get-ChildItem -Path $internal -Recurse -Filter "*$need*" -ErrorAction SilentlyContinue | Select-Object -First 1 }
    if ($found) { Write-Host "  [OK] $need -> $($found.Name)" } else { Write-Host "  [!!] $need НЕ НАЙДЕН в _internal" }
}
Write-Host "== ГОТОВО. Пилот-бандл: $distRoot\mir-tray\ =="
