; =====================================================================
; МИР — скелет установщика (пакет «Б» подготовка, пилот) — 2026-12-16
; Продукт: «МИР» (бренд внутреннего проекта «Свой VPN-клиент»)
;
; РЕШЕНИЯ (план МИР — план — 2026-12-16.md, §3/§5Б):
;   1. Конфиги В ПАКЕТ НЕ КЛАДУТСЯ (config.yaml / config-android.yaml и т.п.):
;      доступ выдаётся пер-пользовательски (профиль + capability-сегмент + пароль, пакет Д).
;   2. Место установки: {localappdata}\МИР, БЕЗ админа (PrivilegesRequired=lowest).
;      Обоснование: установка одной операцией без UAC (в семье не все — администраторы);
;      права нужны только при «Включить» — их сам запрашивает setup-s3.ps1 (TUN/kill-switch);
;      обновление и деинсталляция — тоже без админа. Минус: файлы пишутся в профиль
;      пользователя (подмена mihomo.exe самим пользователем) — при аудитории «свои/семья»
;      приемлемо; при широкой раздаче перейти на Program Files (PrivilegesRequired=admin).
;   3. Первый запуск с вводом capability-ссылки — ЗАГЛУШКА (см. [Code] внизу);
;      полный механизм даёт пакет Д + финал пакета Б (B3).
;   4. Иконка/бренд — заглушки (их даёт пакет А); ярлык уже «МИР».
;
; СОСТАВ: компонент app = пилот-бандл PyInstaller (mir-tray.exe + _internal),
;         компонент core = mihomo.exe + wintun.dll из папки vendor\ (подкладываются вручную).
; БЕЗ ПОДПИСИ: SmartScreen будет предупреждать «неизвестный издатель» (риск Р6 плана).
; =====================================================================

#define AppName "МИР"
#define AppVersion "0.1.0-pilot"
#define AppExe "mir-tray.exe"
#define AppId "{{8F2C6B1E-4A7D-4C5A-9E3B-2D6F1A0C7B41}"
; ^^^ Стабильный AppId приложения — НЕ менять: задаёт ключ деинсталляции и обновления;
;     оригинальный GUID установщика хранится в исходном проекте владельца (не в этом репозитории).

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=МИР (open source)
; AppPublisherURL намеренно не задан — подставьте свой сайт, если нужно
DefaultDirName={localappdata}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=mir-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
; Нет подписи кода — SmartScreen предупредит (известное ограничение пилота)

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Types]
Name: "full"; Description: "Полная установка"
Name: "custom"; Description: "Выборочная"; Flags: iscustom

[Components]
Name: "app"; Description: "Приложение «МИР» (интерфейс трея, пилот-бандл)"; Types: full custom; Flags: fixed
Name: "core"; Description: "Ядро VPN: mihomo.exe + wintun.dll (vendor)"; Types: full custom; Flags: fixed

[Tasks]
Name: "desktopicon"; Description: "Ярлык «МИР» на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
; --- Компонент app: пилот-бандл PyInstaller (onedir) ---
Source: "..\dist\mir-tray\*"; DestDir: "{app}"; Components: app; \
    Flags: ignoreversion recursesubdirs createallsubdirs
; --- Компонент core: ядро (только бинарь + TUN-драйвер, БЕЗ конфигов) ---
Source: "..\vendor\mihomo.exe"; DestDir: "{app}"; Components: core; Flags: ignoreversion
Source: "..\vendor\wintun.dll"; DestDir: "{app}"; Components: core; Flags: ignoreversion
; НАМЕРЕННО ОТСУТСТВУЮТ: config.yaml, config-android.yaml — конфиги не в пакете
; (план МИР §3: пер-пользовательский профиль, секретов в дистрибутиве нет)

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить «МИР»"; \
    Flags: nowait postinstall shellexec skipifsilent

[UninstallDelete]
; логи, которые приложение пишет рядом с собой
Type: files; Name: "{app}\switch-log.txt"
Type: files; Name: "{app}\_internal\switch-log.txt"

[Code]
{ =====================================================================
  ЗАГЛУШКА B3: первый запуск — ввод capability-ссылки.
  Пока placeholder: полный механизм даёт пакет Д (пер-пользовательские
  профили) + финал пакета Б: диалог первого запуска → ввод ссылки вида
  https://<зеркало>/config/<capability-сегмент>/config.yaml → конфиг
  тянется с зеркала и сохраняется ЛОКАЛЬНО пользователя (не в пакете).

  Точка расширения (пилот): CurStepChanged(ssPostInstall) — здесь будет
  показываться страница ввода capability-ссылки; сейчас — ничего.
  ===================================================================== }
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    { TODO(пакет Д+Б финал): страница первого запуска с вводом capability-ссылки.
      Сейчас — заглушка: установка завершается без запроса, конфиг не ставится. }
  end;
end;
