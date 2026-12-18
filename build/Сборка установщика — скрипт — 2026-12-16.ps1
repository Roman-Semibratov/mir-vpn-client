# -*- coding: utf-8 -*-
# Публичный репозиторий «МИР»: компиляция installer\mir-setup.iss (ISCC, Inno Setup 7.x)
# + манифест состава. Установка НЕ запускается: только сборка setup.exe и проверка состава.
# Пути — относительно корня репозитория (обезличено, без локальных путей автора).
# Запуск: powershell -NoProfile -ExecutionPolicy Bypass -File "<этот файл>" [-Iscc <путь к ISCC.exe>]
param(
    [string]$Iscc = ""
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$Root     = Split-Path -Parent $PSScriptRoot
$iss      = Join-Path $Root "installer\mir-setup.iss"
if ([string]::IsNullOrWhiteSpace($Iscc)) {
    $Iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 7\ISCC.exe"
    if (-not (Test-Path $Iscc)) { $Iscc = Join-Path $env:ProgramFiles "Inno Setup 7\ISCC.exe" }
}
$iscc     = $Iscc
$out      = Join-Path $Root "dist\mir-setup.exe"
$manifest = Join-Path $Root "dist\Состав пакета — манифест.txt"
$pilot    = Join-Path $Root "dist\mir-tray"
$core     = Join-Path $Root "vendor"   # mihomo.exe + wintun.dll (подкладываются вручную)

Write-Host "== Шаг 1. UTF-8 BOM у mir-setup.iss (кириллица без BOM = parse error) =="
$b = [IO.File]::ReadAllBytes($iss)
if ($b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF) {
    Write-Host "  BOM уже есть"
} else {
    $c = [IO.File]::ReadAllText($iss, [System.Text.Encoding]::UTF8)
    [IO.File]::WriteAllText($iss, $c, (New-Object System.Text.UTF8Encoding($true)))
    Write-Host "  BOM добавлен"
}

Write-Host "== Шаг 2. Компиляция ISCC (Inno Setup 7.1.1) =="
if (-not (Test-Path $iscc)) { throw "ISCC не найден: $iscc" }
Remove-Item $out -Force -ErrorAction SilentlyContinue
$eap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$clog = (& $iscc $iss 2>&1 | Out-String)
$isccExit = $LASTEXITCODE
$ErrorActionPreference = $eap
Write-Host $clog
if ($isccExit -ne 0) { throw "ISCC exit $isccExit — см. вывод выше" }
if (-not (Test-Path $out)) { throw "setup.exe не собран — см. вывод ISCC выше" }
Write-Host ("  mir-setup.exe: {0:N0} байт" -f (Get-Item $out).Length)

Write-Host "== Шаг 2б. Подпись Authenticode =="
# В публичном репозитории локальная подпись сертификатом (PFX) НЕ используется:
# секреты и сертификаты здесь не хранятся и не читаются. Подпись mir-setup.exe
# ставит SignPath после сборки (бесплатная подпись для open source) — см. README,
# раздел «Как подписано».
Write-Host "  [INFO] подпись выполняется SignPath (локальной подписи в этом репозитории нет)"

Write-Host "== Шаг 3. Манифест состава (все файлы пакета, sha256) =="
$entries = @()
$entries += Get-ChildItem -Path $pilot -Recurse -File | ForEach-Object {
    [pscustomobject]@{ Comp = "app";  Rel = ("pilot\mir-tray\" + $_.FullName.Substring($pilot.Length + 1)); F = $_ }
}
foreach ($n in @("mihomo.exe", "wintun.dll")) {
    $f = Get-Item (Join-Path $core $n)
    $entries += [pscustomobject]@{ Comp = "core"; Rel = ("vendor\" + $n); F = $f }
}
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("Состав пакета — манифест (публичный репозиторий «МИР»)")
[void]$sb.AppendLine("Основание: installer\mir-setup.iss (разделы [Components]/[Files]); сборка ISCC, $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
[void]$sb.AppendLine("ВАЖНО: конфиги (config.yaml, config-android.yaml) в пакет НЕ ВХОДЯТ — секретов в дистрибутиве нет.")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("компонент | размер, байт | sha256 | путь источника")
foreach ($e in ($entries | Sort-Object Comp, Rel)) {
    $h = (Get-FileHash -Algorithm SHA256 $e.F.FullName).Hash.ToLower()
    [void]$sb.AppendLine(("{0} | {1} | {2} | {3}" -f $e.Comp, $e.F.Length, $h, $e.Rel))
}
$setupHash = (Get-FileHash -Algorithm SHA256 $out).Hash.ToLower()
[void]$sb.AppendLine("")
[void]$sb.AppendLine(("ИТОГО: файлов в пакете: {0}; суммарно: {1:N1} МБ" -f $entries.Count, (($entries | ForEach-Object { $_.F.Length } | Measure-Object -Sum).Sum / 1MB)))
[void]$sb.AppendLine(("Собранный установщик: mir-setup.exe | {0} байт | sha256 {1}" -f (Get-Item $out).Length, $setupHash))
[IO.File]::WriteAllText($manifest, $sb.ToString(), (New-Object System.Text.UTF8Encoding($false)))
Write-Host "  Манифест: $manifest ($($entries.Count) файлов)"

Write-Host "== Шаг 4. Проверка: конфигов в пакете нет =="
$bad = $entries | Where-Object { $_.F.Name -match '^config.*\.ya?ml$' }
if ($bad) { throw "В ПАКЕТ ПОПАЛИ КОНФИГИ: $($bad.Rel -join ', ')" }
Write-Host "  [OK] config*.yaml в составе отсутствуют (решение плана МИР §3)"

Write-Host "== ГОТОВО. Установщик: $out =="
