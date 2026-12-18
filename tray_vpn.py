#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ф1 С4 — tray-оболочка клиента: ПЕРЕКЛЮЧАТЕЛЬ РЕЖИМОВ «Включено/Выключено».

Требование владельца (04.12): режимы — только действием пользователя, по умолчанию
«Выключено», при «Выключено» — ноль фоновых процессов и штатная связь.
ГЛАВНЫЙ ПРИНЦИП: при выключенном приложении — штатная связь, душить интернет нельзя.

Запуск приложения/ярлыка = «Включить» (старт-логика: setup-s3.ps1 v4 — ядро + TUN +
volatile kill-switch + задачи-страховок B3; сам запросит UAC).
«Выключить» (меню/окно) = vpn-off.ps1 (полный стоп: процессы 0, KS 0, фаервол выкл,
задач нет) → оболочка выходит (0 процессов).
Закрытие окна ≠ «Выключено» — окно сворачивается в трей.

Лог: события мониторинга + хвост setup-log.txt (виден прогресс «Включить»).
Зависимости: pystray==0.19.5 (гейт S14), Pillow, tkinter (Python 3.12).

Бренд (пакет «А» МИР, 2026-12-16): продукт называется «МИР» — заголовок окна,
подсказка трея; иконки состояний — PNG из набора «МИР» (концепт 3 «М-связь»),
папка icons рядом со скриптом (копии экспортов МИР-бренд/экспорт).
Ресурсы ищутся сначала в бандле PyInstaller (sys._MEIPASS), затем рядом со
скриптом — работает и из исходников, и из собранного mir-tray.exe.

Г1 — вход по паролю (2026-12-16): при старте — модальное окно входа (первый
запуск — мастер-пароль, дважды). До разблокировки: трей не создаётся, мониторинг
не стартует, «Включить» не срабатывает (включая авто-старт). Проверка пароля —
PBKDF2-HMAC-SHA256 (hashlib, 200k итераций, соль CSPRNG 16 байт, secrets);
локально хранится ТОЛЬКО соль+хэш в обычном текстовом файле auth.hash:
  · установленное приложение / mir-tray.exe: %LOCALAPPDATA%\\МИР\\auth.hash;
  · запуск из исходников (portable): auth.hash рядом со скриптом.
Пароль нигде не сохраняется и не пишется в логи/консоль. Смена пароля — пункт
меню трея и кнопка окна (требует текущий пароль). ЗАБЫЛИ ПАРОЛЬ: удаление
auth.hash сбрасывает вход (это локальная защита UI, не шифрование конфигов —
конфиги доступны без пароля). CLI: --change-password — сразу открыть смену
пароля после входа (удобство, по-прежнему требует текущий пароль).

§5.1 «быстрые победы» UX (2026-12-17, анализ «МИР UX-предложения» §5.1):
  1) строка mtime конфига («Конфиг обновлён дд.мм чч:мм», янтарная при >24 ч);
  2) крупный статус одним словом в шапке (ПОДКЛЮЧЕНО/ОТКЛЮЧЕНО/ВКЛЮЧЕНИЕ…),
     мелкие технические строки сохранены;
  3) кнопка «Мой IP» под статусом — exit IP строкой, ВНЕ истории переключений;
  4) объяснённая строка kill-switch (наличие volatile KS-правил KS-*);
  5) подсказка первого запуска — модалка capability-ссылки с кнопкой «Вставить»
     (паттерн Amnezia) и скачиванием конфига по ссылке.
Снимок видимых строк UI — ui-state.json (для smoke-тестов, пишется только при
изменении). Парольная функциональность (Г1) не изменялась.
"""

import datetime
import ctypes
import hashlib
import hmac
import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import tkinter as tk
from tkinter import messagebox
from PIL import Image, ImageDraw
import pystray

APP_DIR = os.path.dirname(os.path.abspath(__file__))
# --- Пути к ядру и сценариям (ОБЕЗЛИЧЕНО для публичного репозитория) ----------
# Подставьте свой путь к папке ядра: там лежат mihomo.exe, update-config.ps1,
# update-sources.json и сценарии setup-s3.ps1 / vpn-off.ps1 (в этот репозиторий
# они НЕ входят). По умолчанию — подпапка core\ рядом с приложением;
# переопределяется переменными окружения MIR_CORE_DIR / MIR_KILL_DIR.
CORE_DIR = os.environ.get("MIR_CORE_DIR") or os.path.join(APP_DIR, "core")
KILL_DIR = os.environ.get("MIR_KILL_DIR") or CORE_DIR
SETUP_PS1 = os.path.join(KILL_DIR, "setup-s3.ps1")     # сценарий «Включить» (v4)
VPN_OFF_PS1 = os.path.join(KILL_DIR, "vpn-off.ps1")    # сценарий «Выключить»
UPD_PS1 = os.path.join(CORE_DIR, "update-config.ps1")  # Ф2-С2: обновление конфига с зеркал
SETUP_LOG = os.path.join(KILL_DIR, "setup-log.txt")
API = "http://127.0.0.1:9090"
SWITCH_LOG = os.path.join(APP_DIR, "switch-log.txt")
WINDOW_TITLE = "МИР — VPN"
POLL_SEC = 2.0
PIPELINE_TIMEOUT_SEC = 240
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# --- §5.1 (2026-12-17): быстрые UX-победы — константы ------------------------
UPD_SOURCES = os.path.join(CORE_DIR, "update-sources.json")  # путь конфига (Ф2-С2)
UI_STATE = os.path.join(APP_DIR, "ui-state.json")            # снимок строк UI (smoke)
CFG_STALE_SEC = 24 * 3600                                    # «не обновлялся >24 ч»
STATUS_FONT = ("Segoe UI", 18, "bold")                       # крупный статус (16–20)
ST_GREEN, ST_RED, ST_AMBER = "#22a04a", "#c83636", "#b8a13a"
KS_CHECK_TICKS = 10                                          # опрос KS-правил: каждые ~20 с
# volatile kill-switch: те же два хранилища, что state-check.ps1/setup (только чтение)
KS_PS_CMD = ("$a=@(Get-NetFirewallRule -PolicyStore ActiveStore -DisplayName 'KS-*' "
             "-ErrorAction SilentlyContinue).Count;"
             "$b=@(Get-NetFirewallRule -DisplayName 'KS-*' "
             "-ErrorAction SilentlyContinue).Count; Write-Output ($a+$b)")

GREEN = (34, 160, 74, 255)
RED = (200, 54, 54, 255)
GREY = (120, 120, 120, 255)

# --- иконки состояний «МИР» (концепт 3 «М-связь»): PNG 32×32 из набора
#     МИР-бренд\экспорт, копии лежат в icons\ рядом со скриптом.
#     Логика состояний прежняя: включено = зелёный узел, включение = янтарный,
#     выключено = красный (меняется только цвет акцентного узла связи).
STATUS_FILES = {"on": "status-on-32.png",
                "auto": "status-auto-32.png",
                "off": "status-off-32.png"}
STATUS_FALLBACK = {"on": GREEN, "auto": GREY, "off": RED}  # если PNG нет


# --------------------------------------------------------------------------- локальный вход (Г1)

AUTH_FORMAT = "mir-auth-1"
AUTH_ALGO = "pbkdf2-hmac-sha256"
AUTH_ITERATIONS = 200000        # PBKDF2-HMAC-SHA256, ≥200k итераций (Г1)
AUTH_MIN_LEN = 6                # минимальная длина пароля входа


def auth_hash_path():
    """Файл auth.hash (соль + хэш, НЕ пароль).
    Установленное приложение / mir-tray.exe (frozen): %LOCALAPPDATA%\\МИР\\auth.hash.
    Запуск из исходников (portable): auth.hash рядом со скриптом."""
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "МИР", "auth.hash")
    return os.path.join(APP_DIR, "auth.hash")


def auth_derive(password, salt, iterations):
    """PBKDF2-HMAC-SHA256 от пароля (только hashlib, без сторонних пакетов)."""
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def auth_save(password):
    """Записать новый пароль: свежая соль CSPRNG 16 байт + хэш (пароль не хранится)."""
    salt = secrets.token_bytes(16)
    dk = auth_derive(password, salt, AUTH_ITERATIONS)
    path = auth_hash_path()
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    text = ("# МИР — локальный вход (Г1): хранится ТОЛЬКО соль и хэш, пароль НЕ сохраняется\n"
            "# восстановить пароль нельзя; забыли — удалите этот файл (вход сбросится)\n"
            "format=%s\n"
            "algo=%s\n"
            "iterations=%d\n"
            "salt=%s\n"
            "hash=%s\n" % (AUTH_FORMAT, AUTH_ALGO, AUTH_ITERATIONS, salt.hex(), dk.hex()))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def auth_load():
    """(iterations, salt, hash) из auth.hash; None — файла нет или он повреждён."""
    try:
        data = {}
        with open(auth_hash_path(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                data[key.strip()] = val.strip()
        if data.get("format") != AUTH_FORMAT or data.get("algo") != AUTH_ALGO:
            return None
        iterations = int(data["iterations"])
        return (iterations, bytes.fromhex(data["salt"]), bytes.fromhex(data["hash"]))
    except (OSError, ValueError, KeyError):
        return None


def auth_verify(password):
    """Сверка пароля с auth.hash (сравнение за постоянное время)."""
    rec = auth_load()
    if rec is None:
        return False
    iterations, salt, want = rec
    return hmac.compare_digest(auth_derive(password, salt, iterations), want)


def now_str():
    return datetime.datetime.now().strftime("%H:%M:%S")


def run_detached(script):
    """Запуск ps1 (сам запросит UAC через ASCII TEMP-копию). Без ожидания."""
    return subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", script],
        creationflags=CREATE_NO_WINDOW)


# --------------------------------------------------------------------------- state

class State:
    """Общее состояние (мониторинг-поток ↔ UI), все записи — под локом."""

    def __init__(self):
        self.lock = threading.Lock()
        self.core_up = False       # API отвечает
        self.node = "—"            # текущий узел группы auto
        self.events = []           # строки лога для UI
        self.mode_on = False       # режим «Включено»
        self.starting = False      # конвейер «Включить» выполняется
        self.unlocked = False      # Г1: вход по паролю пройден (до этого — блокировка)
        self.alive = True
        # §5.1: строки-статусы (в UI-снимок, НЕ в историю переключений)
        self.ip_line = "IP: —"     # результат «Мой IP»
        self.ip_fg = "#777"
        self.ks_rules = None       # KS-* правил: None = ещё не проверяли

    def log(self, text):
        line = "%s | %s" % (now_str(), text)
        with self.lock:
            self.events.append(line)
        try:
            with open(SWITCH_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def api_get(path, timeout=3):
    with urllib.request.urlopen(API + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def api_alive():
    try:
        return api_get("/version")
    except Exception:
        return None


# --------------------------------------------------------------------------- §5.1: конфиг, доступ, kill-switch

_cfg_path_cache = []


def config_path():
    """Файл конфига, который использует приложение: configPath из
    update-sources.json (Ф2-С2), иначе config.yaml рядом с ядром."""
    if _cfg_path_cache:
        return _cfg_path_cache[0]
    p = os.path.join(CORE_DIR, "config.yaml")
    try:
        with open(UPD_SOURCES, "r", encoding="utf-8") as f:
            cand = json.load(f).get("configPath")
        if cand and os.path.isabs(str(cand)):
            p = str(cand)
    except (OSError, ValueError, AttributeError):
        pass
    _cfg_path_cache.append(p)
    return p


def access_file():
    """Файл настройки доступа (capability-ссылка) рядом с приложением.
    Установленное приложение: %LOCALAPPDATA%\\МИР\\access.ini; portable — рядом
    со скриптом (как auth.hash). Ссылка — секрет: в логи/отчёты не выводится."""
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "МИР", "access.ini")
    return os.path.join(APP_DIR, "access.ini")


def access_link():
    """Сохранённая capability-ссылка или '' (файла нет / пусто)."""
    try:
        with open(access_file(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("link=") and len(line) > 5:
                    return line[5:].strip()
    except OSError:
        pass
    return ""


def access_save(url):
    """Сохранить capability-ссылку (настройка доступа выполнена)."""
    path = access_file()
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# МИР — настройка доступа: capability-ссылка владельца (СЕКРЕТ)\n"
                "# удалите файл, чтобы пройти настройку заново\n"
                "link=%s\n" % url.strip())
    return path


def onboarding_needed():
    """§5.1 п.5: показывать подсказку первого запуска только когда доступ
    не настроен: нет сохранённой ссылки И нет локального конфига."""
    if os.path.isfile(config_path()):
        return False
    if access_link():
        return False
    return True


def fetch_config(url, dest=None, timeout=20):
    """Скачать конфиг по capability-ссылке в локальный файл приложения.
    Возвращает (ok, сообщение для пользователя). Ссылка в логи не пишется."""
    dest = dest or config_path()
    url = (url or "").strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        parts = None
    if (parts is None or parts.scheme not in ("http", "https")
            or not parts.netloc or "/config/" not in parts.path
            or not parts.path.endswith(".yaml")):
        return (False, "Ссылка неверна — ожидается вида "
                       "https://<зеркало>/config/<сегмент>/config.yaml")
    try:
        # User-Agent только ASCII: не-ASCII значение ломает http.client
        # (UnicodeEncodeError маскировался под «Сервер недоступен» — урок smoke)
        req = urllib.request.Request(url, headers={"User-Agent": "MIR-VPN/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(512 * 1024)
    except urllib.error.HTTPError:
        return (False, "Ссылка неверна — проверьте ссылку у владельца")
    except Exception:
        return (False, "Сервер недоступен — попробуйте позже")
    if not data or (b"proxies" not in data and b"proxy-groups" not in data):
        return (False, "Сервер вернул неподходящий файл — попробуйте позже")
    try:
        folder = os.path.dirname(dest)
        if folder:
            os.makedirs(folder, exist_ok=True)
        if os.path.isfile(dest):  # правка существующего файла — только с .bak
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
            with open(dest, "rb") as f:
                old = f.read()
            with open(dest + ".bak-" + stamp, "wb") as f:
                f.write(old)
        with open(dest, "wb") as f:
            f.write(data)
    except OSError:
        return (False, "Не удалось сохранить конфиг — попробуйте позже")
    return (True, "Конфиг сохранён")


def expected_exit_ips():
    """IP-адреса узлов (server:) из конфига — эталон для «Мой IP»."""
    ips = set()
    try:
        with open(config_path(), "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s.startswith("server:"):
                    v = s.split(":", 1)[1].strip().strip("'\"")
                    if all(ch in "0123456789." for ch in v) and v.count(".") == 3:
                        ips.add(v)
    except OSError:
        pass
    return ips


def ks_rules_count():
    """Количество volatile KS-правил (KS-*) — только чтение, как state-check.ps1."""
    out = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", KS_PS_CMD],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
        timeout=30)
    return int((out.stdout or "0").strip() or 0)


# --------------------------------------------------------------------------- core/state

state = State()
pipeline_proc = None


def start_pipeline():
    """Старт-логика «Включить»: setup-s3.ps1 v4 (ядро + TUN + volatile kill-switch)."""
    global pipeline_proc
    if not state.unlocked:                      # Г1: пока вход не пройден — ничего не стартует
        state.log("«ВКЛЮЧИТЬ» отклонён: приложение заблокировано (введите пароль входа)")
        return
    if not os.path.isfile(config_path()):       # §5.1 п.5: без конфига ядро не поднимется
        state.log("«ВКЛЮЧИТЬ» отклонён: конфиг не настроен — перезапустите приложение "
                  "и введите ссылку доступа")
        return
    with state.lock:
        if state.starting:
            return
        state.starting = True
    state.log("«ВКЛЮЧИТЬ»: запуск конвейера setup-s3.ps1 (появится запрос UAC — подтвердите)...")
    try:
        pipeline_proc = run_detached(SETUP_PS1)
    except OSError as e:
        state.log("ОШИБКА запуска конвейера: %s" % e)
        with state.lock:
            state.starting = False
        return
    # ожидание результата: успех = API жив; провал = маркер ROLLBACK/ОШИБКА в логе
    deadline = time.time() + PIPELINE_TIMEOUT_SEC
    while time.time() < deadline:
        if api_alive():
            time.sleep(2)
            state.log("«ВКЛЮЧЕНО»: конвейер завершён, ядро + TUN + kill-switch активны")
            with state.lock:
                state.starting = False
            return
        try:
            with open(SETUP_LOG, "r", encoding="utf-8", errors="replace") as f:
                tail = f.read()[-4000:]
            if "ROLLBACK" in tail or "ОШИБКА:" in tail.split("setup v4 launched")[-1]:
                state.log("«ВЫКЛЮЧЕНО»: конвейер завершился откатом — детали в setup-log.txt")
                with state.lock:
                    state.starting = False
                return
        except OSError:
            pass
        time.sleep(2)
    state.log("«ВЫКЛЮЧЕНО»: таймаут ожидания конвейера (%d с) — проверьте setup-log.txt" % PIPELINE_TIMEOUT_SEC)
    with state.lock:
        state.starting = False


def stop_pipeline():
    """«Выключить»: vpn-off.ps1 (полный стоп) → выход оболочки (0 процессов)."""
    state.log("«ВЫКЛЮЧИТЬ»: запуск vpn-off.ps1 (появится запрос UAC — подтвердите); оболочка завершается")
    try:
        run_detached(VPN_OFF_PS1)
    except OSError as e:
        state.log("ОШИБКА запуска vpn-off.ps1: %s" % e)
        return
    # стоп-сценарий сам останавливает и оболочку (pythonw); выходим сами — аккуратно
    root.after(600, shutdown)


def check_ip():
    def work():
        try:
            out = subprocess.run(
                ["curl.exe", "-s", "--max-time", "10", "https://api.ipify.org"],
                capture_output=True, text=True,
                creationflags=CREATE_NO_WINDOW, timeout=15)
            ip = (out.stdout or "").strip() or "недоступен (curl exit %s)" % out.returncode
        except Exception as e:
            ip = "ошибка: %s" % e
        state.log("выходной IP: %s" % ip)
    threading.Thread(target=work, daemon=True).start()


def my_ip():
    """§5.1 п.3: «Мой IP» одним касанием — exit IP строкой под статусом,
    результат НЕ пишется в историю переключений (в отличие от «Проверить IP»)."""
    def work():
        ip = ""
        try:
            out = subprocess.run(
                ["curl.exe", "-s", "--max-time", "10", "https://api.ipify.org"],
                capture_output=True, text=True,
                creationflags=CREATE_NO_WINDOW, timeout=15)
            ip = (out.stdout or "").strip()
        except Exception:
            ip = ""
        if not ip or not all(c in "0123456789.:" for c in ip):
            line, fg = "IP: ошибка сети — проверить не удалось", "#888"
        else:
            expected = expected_exit_ips()
            if ip in expected:
                line, fg = "IP: %s — совпадает с узлом" % ip, ST_GREEN
            elif expected:
                line, fg = "IP: %s — НЕ совпадает" % ip, ST_RED
            else:
                line, fg = "IP: %s (эталон узла в конфиге не найден)" % ip, "#888"
        with state.lock:
            state.ip_line, state.ip_fg = line, fg
    threading.Thread(target=work, daemon=True).start()


def update_config():
    """Ф2-С2: проверка/применение обновления конфига с зеркал доставки (по кнопке,
    не в фоне — в «Выключено» оболочки нет, updater сам не запускается)."""
    def work():
        state.log("обновление конфига: иду на зеркала (GitHub -> CF Worker)...")
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", UPD_PS1],
                capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=180)
            # stdout дочерней ps1-консоли — моjibake (кодовая страница), читаем UTF-8-лог
            try:
                with open(os.path.join(CORE_DIR, "update-log.txt"),
                          encoding="utf-8") as f:
                    for line in [l.rstrip("\n") for l in f.readlines()][-5:]:
                        state.log("upd| %s" % line)
            except OSError:
                pass
            code = out.returncode
            if code == 0:
                state.log("обновление конфига: ок (обновлено или уже актуально)")
            elif code == 2:
                state.log("обновление конфига: зеркала недоступны — конфиг НЕ тронут")
            elif code == 3:
                state.log("обновление конфига: reload не прошёл — конфиг откачен из .bak")
            else:
                state.log("обновление конфига: exit %s" % code)
        except Exception as e:
            state.log("обновление конфига: ошибка: %s" % e)
    threading.Thread(target=work, daemon=True).start()


# --------------------------------------------------------------------------- мониторинг

def monitor():
    """Поллинг API + смена узла + хвост setup-log.txt (прогресс конвейера)."""
    last_node = None
    last_up = None
    log_pos = 0
    ks_ticks = KS_CHECK_TICKS   # первый опрос KS-правил — сразу на старте
    try:
        log_pos = os.path.getsize(SETUP_LOG)
    except OSError:
        pass
    while state.alive:
        ver = api_alive()
        up = ver is not None
        if up != last_up:
            if up:
                state.log("ядро поднято (API %s)" % ver.get("version", "?"))
            else:
                state.log("ядро НЕ отвечает (API 9090 недоступен)")
            last_up = up
        with state.lock:
            state.core_up = up
            starting = state.starting
            state.mode_on = up or starting
        # --- §5.1 п.4: наличие volatile KS-правил (строка kill-switch в UI)
        ks_ticks += 1
        if up or starting:
            if ks_ticks >= KS_CHECK_TICKS:
                ks_ticks = 0
                try:
                    n = ks_rules_count()
                except Exception:
                    n = None
                with state.lock:
                    state.ks_rules = n
        else:
            ks_ticks = 0
            with state.lock:
                state.ks_rules = None
        # --- узел группы
        node = None
        if up:
            try:
                node = api_get("/proxies/auto", timeout=3).get("now")
            except Exception:
                node = None
        if node:
            if last_node is None:
                state.log("группа auto → %s (текущий узел)" % node)
            elif node != last_node:
                state.log("ПЕРЕКЛЮЧЕНИЕ auto: %s → %s" % (last_node, node))
            last_node = node
        elif last_node is not None and not up:
            last_node = None
        with state.lock:
            state.node = node or "—"
        # --- хвост setup-log.txt (прогресс «Включить»/«Выключить»)
        try:
            size = os.path.getsize(SETUP_LOG)
            if size > log_pos:
                with open(SETUP_LOG, "r", encoding="utf-8", errors="replace") as f:
                    f.seek(log_pos)
                    chunk = f.read()
                log_pos = size
                for line in chunk.splitlines():
                    line = line.strip()
                    if line:
                        state.log("[setup] " + line)
        except OSError:
            pass
        # --- иконка трей (PNG набора «МИР», состояние по-прежнему цветовое)
        try:
            if up:
                status, title = "on", ("МИР: ВКЛЮЧЕНО · auto → %s" % node)
            elif state.starting:
                status, title = "auto", "МИР: включение..."
            else:
                status, title = "off", "МИР: ВЫКЛЮЧЕНО"
            icon.icon = status_image(status)
            icon.title = title
        except Exception:
            pass
        time.sleep(POLL_SEC)


# --------------------------------------------------------------------------- UI входа (Г1)

class AuthWindow(tk.Toplevel):
    """Модальное окно входа по паролю (первый запуск — задание мастер-пароля).
    Без успешного входа не открывается главное окно, не создаётся трей, не
    стартует мониторинг и «Включить» (см. main()). Закрытие окна = выход."""

    def __init__(self, master, first_run):
        super().__init__(master)
        self.first_run = first_run
        self.result = False
        self.title("МИР — задайте пароль" if first_run else "МИР — вход по паролю")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", self.cancel)
        self.bind("<Return>", self.submit)

        pad = dict(padx=12, pady=4)
        head = ("Первый запуск: придумайте мастер-пароль локальной установки"
                if first_run else
                "Введите пароль входа")
        tk.Label(self, text=head, font=("Segoe UI", 11, "bold"), **pad).pack(anchor="w")
        if first_run:
            tk.Label(self, text="Этот пароль открывает приложение на этом ПК.\n"
                                "Хранится только соль и хэш — восстановить пароль нельзя.",
                     fg="#666", justify="left", **pad).pack(anchor="w")

        form = tk.Frame(self, padx=12, pady=6)
        form.pack(fill="x")
        tk.Label(form, text="Пароль:", anchor="w").grid(row=0, column=0, sticky="w")
        self.ent1 = tk.Entry(form, show="•", width=28, font=("Segoe UI", 11))
        self.ent1.grid(row=0, column=1, sticky="we", padx=(8, 0), pady=3)
        self.ent2 = None
        if first_run:
            tk.Label(form, text="Ещё раз:", anchor="w").grid(row=1, column=0, sticky="w")
            self.ent2 = tk.Entry(form, show="•", width=28, font=("Segoe UI", 11))
            self.ent2.grid(row=1, column=1, sticky="we", padx=(8, 0), pady=3)
        form.columnconfigure(1, weight=1)

        self.lbl_err = tk.Label(self, text="", fg="#c83636", wraplength=360,
                                justify="left", **pad)
        self.lbl_err.pack(anchor="w")

        btns = tk.Frame(self, padx=12, pady=8)
        btns.pack(fill="x")
        tk.Button(btns, text="Открыть" if not first_run else "Задать пароль",
                  command=self.submit).pack(side="left")
        tk.Button(btns, text="Выход", command=self.cancel).pack(side="left", padx=6)

        hint = ("Забыли пароль? Удалите файл auth.hash — вход сбросится и предложит "
                "задать пароль заново.\nЭто локальная защита интерфейса, а не шифрование: "
                "конфиги VPN доступны без пароля.\nФайл: %s" % auth_hash_path())
        tk.Label(self, text=hint, fg="#888", justify="left", wraplength=420,
                 padx=12, pady=4).pack(anchor="w")

        # ВАЖНО: без transient() — при withdrawn-корне transient-окно на Windows
        # остаётся невидимым (проверено пробой 2026-12-16).
        self.grab_set()
        self.lift()
        self.focus_force()
        self.ent1.focus_set()

    def cancel(self, _event=None):
        self.result = False
        self.grab_release()
        self.destroy()

    def submit(self, _event=None):
        p1 = self.ent1.get()
        if self.first_run:
            p2 = self.ent2.get() if self.ent2 is not None else ""
            if len(p1) < AUTH_MIN_LEN:
                self._error("Пароль короче %d знаков — придумайте длиннее" % AUTH_MIN_LEN)
                return
            if p1 != p2:
                self._error("Пароли не совпадают — введите оба заново")
                self.ent1.delete(0, "end")
                self.ent2.delete(0, "end")
                self.ent1.focus_set()
                return
            auth_save(p1)
            state.log("локальный вход: мастер-пароль задан (первый запуск)")
        else:
            if not auth_verify(p1):
                self._error("Неверный пароль — попробуйте ещё раз")
                self.ent1.delete(0, "end")
                self.ent1.focus_set()
                return
            state.log("локальный вход: пароль принят, интерфейс разблокирован")
        self.result = True
        self.grab_release()
        self.destroy()

    def _error(self, text):
        self.lbl_err.configure(text=text)
        self.bell()


class ChangePasswordWindow(tk.Toplevel):
    """Г1: смена пароля входа. Требует текущий пароль; хранится только соль+хэш."""

    def __init__(self, master):
        super().__init__(master)
        self.result = False
        self.title("МИР — смена пароля")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", self.cancel)
        self.bind("<Return>", self.submit)

        pad = dict(padx=12, pady=4)
        tk.Label(self, text="Смена пароля входа", font=("Segoe UI", 11, "bold"),
                 **pad).pack(anchor="w")
        form = tk.Frame(self, padx=12, pady=6)
        form.pack(fill="x")
        rows = (("Текущий пароль:", "cur"), ("Новый пароль:", "new"),
                ("Новый ещё раз:", "new2"))
        self.entries = {}
        for i, (label, key) in enumerate(rows):
            tk.Label(form, text=label, anchor="w").grid(row=i, column=0, sticky="w")
            ent = tk.Entry(form, show="•", width=28, font=("Segoe UI", 11))
            ent.grid(row=i, column=1, sticky="we", padx=(8, 0), pady=3)
            self.entries[key] = ent
        form.columnconfigure(1, weight=1)

        self.lbl_err = tk.Label(self, text="", fg="#c83636", wraplength=360,
                                justify="left", **pad)
        self.lbl_err.pack(anchor="w")

        btns = tk.Frame(self, padx=12, pady=8)
        btns.pack(fill="x")
        tk.Button(btns, text="Сменить пароль", command=self.submit).pack(side="left")
        tk.Button(btns, text="Отмена", command=self.cancel).pack(side="left", padx=6)

        self.transient(master)
        self.grab_set()
        self.lift()
        self.focus_force()
        self.entries["cur"].focus_set()

    def cancel(self, _event=None):
        self.result = False
        self.grab_release()
        self.destroy()

    def submit(self, _event=None):
        cur = self.entries["cur"].get()
        new = self.entries["new"].get()
        new2 = self.entries["new2"].get()
        if not auth_verify(cur):
            self._error("Текущий пароль неверен")
            self.entries["cur"].delete(0, "end")
            self.entries["cur"].focus_set()
            return
        if len(new) < AUTH_MIN_LEN:
            self._error("Новый пароль короче %d знаков" % AUTH_MIN_LEN)
            return
        if new != new2:
            self._error("Новые пароли не совпадают — введите оба заново")
            self.entries["new"].delete(0, "end")
            self.entries["new2"].delete(0, "end")
            self.entries["new"].focus_set()
            return
        auth_save(new)
        state.log("локальный вход: пароль изменён")
        self.result = True
        self.grab_release()
        self.destroy()
        messagebox.showinfo("МИР", "Пароль входа изменён")

    def _error(self, text):
        self.lbl_err.configure(text=text)
        self.bell()


# --------------------------------------------------------------------------- §5.1 п.5: подсказка первого запуска

class OnboardingWindow(tk.Toplevel):
    """Подсказка первого запуска без настроенного доступа (§5.1 п.5):
    «1) Получите ссылку у владельца → 2) Вставьте → 3) Включить».
    Вставка — кнопкой «Вставить» из буфера (паттерн Amnezia, не Ctrl+V);
    после вставки — попытка скачать конфиг по ссылке (fetch_config) в локальный
    файл приложения; при успехе ссылка сохраняется в access.ini — повторно
    окно не показывается (onboarding_needed()). Ссылка в логи не выводится."""

    def __init__(self, master):
        super().__init__(master)
        self.result = False
        self._dl = None            # результат загрузки: None = ещё не готов
        self._busy = False
        self.title("МИР — настройка доступа")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", self.cancel)
        self.bind("<Return>", self.submit)

        pad = dict(padx=12, pady=4)
        tk.Label(self, text="Настройка доступа — первый запуск",
                 font=("Segoe UI", 11, "bold"), **pad).pack(anchor="w")
        tk.Label(self, text="1) Получите ссылку у владельца → 2) Вставьте → 3) Включить",
                 font=("Segoe UI", 10, "bold"), fg="#333", **pad).pack(anchor="w")
        tk.Label(self, text="Ссылка вида https://<зеркало>/config/<сегмент>/config.yaml —\n"
                            "по ней приложение скачает конфиг, после чего станет\n"
                            "доступна кнопка «Включить».",
                 fg="#666", justify="left", **pad).pack(anchor="w")

        row = tk.Frame(self, padx=12, pady=6)
        row.pack(fill="x")
        self.ent = tk.Entry(row, width=44, font=("Segoe UI", 10))
        self.ent.pack(side="left", fill="x", expand=True)
        tk.Button(row, text="Вставить", command=self.paste).pack(side="left", padx=(8, 0))

        self.lbl_status = tk.Label(self, text="", justify="left", wraplength=430, **pad)
        self.lbl_status.pack(anchor="w")

        btns = tk.Frame(self, padx=12, pady=8)
        btns.pack(fill="x")
        self.btn_dl = tk.Button(btns, text="Скачать конфиг", command=self.submit)
        self.btn_dl.pack(side="left")
        tk.Button(btns, text="Позже", command=self.cancel).pack(side="left", padx=6)

        tk.Label(self, text="Ссылка хранится локально на этом ПК и в логи не пишется.",
                 fg="#888", justify="left", padx=12, pady=4).pack(anchor="w")

        # ВАЖНО: без transient() — иначе на Windows окно может остаться невидимым
        # (урок Г1 2026-12-16); grab_set — модальность.
        self.grab_set()
        self.lift()
        self.focus_force()
        self.ent.focus_set()

    def _status(self, text, fg):
        self.lbl_status.configure(text=text, foreground=fg)

    def paste(self):
        """Вставка ссылки из буфера кнопкой (Amnezia Paste) + автозагрузка."""
        try:
            txt = (self.clipboard_get() or "").strip()
        except tk.TclError:
            txt = ""
        if not txt:
            self._status("Буфер обмена пуст — скопируйте ссылку владельца", ST_RED)
            self.bell()
            return
        self.ent.delete(0, "end")
        self.ent.insert(0, txt)
        self.start_download()      # §5.1: после вставки — попытка скачать конфиг

    def submit(self, _event=None):
        self.start_download()

    def start_download(self):
        if self._busy:
            return
        url = self.ent.get().strip()
        if not url:
            self._status("Вставьте ссылку доступа (кнопка «Вставить»)", ST_RED)
            self.bell()
            return
        self._busy = True
        self._dl = None
        self.btn_dl.configure(state="disabled")
        self._status("Скачиваю конфиг…", "#777")
        threading.Thread(target=self._worker, args=(url,), daemon=True).start()
        self.after(150, self._poll)

    def _worker(self, url):
        ok, msg = fetch_config(url)
        if ok:
            try:
                access_save(url)      # настройка выполнена — повторно не показываем
            except OSError:
                ok, msg = False, "Не удалось сохранить настройку доступа"
        self._dl = (ok, msg)

    def _poll(self):
        if self._dl is None:
            self.after(150, self._poll)
            return
        ok, msg = self._dl
        self._dl = None
        self._busy = False
        self.btn_dl.configure(state="normal")
        if ok:
            state.log("настройка доступа: конфиг получен по ссылке и сохранён локально")
            self.result = True
            self.grab_release()
            self.destroy()
            return
        # понятная ошибка; сама ссылка (секрет) в лог не пишется
        fg = ST_RED if "неверна" in msg else "#888"
        self._status(msg, fg)
        self.bell()
        state.log("настройка доступа: конфиг не получен (%s)"
                  % ("ссылка неверна" if "Ссылка" in msg else "сервер недоступен/файл не получен"))

    def cancel(self, _event=None):
        self.result = False
        self.grab_release()
        self.destroy()


# --------------------------------------------------------------------------- UI

class App:
    def __init__(self, root, cmd_q):
        self.root = root
        self.cmd_q = cmd_q
        self.shown = 0
        self._last_snap = None       # §5.1: последний снимок ui-state.json
        root.title(WINDOW_TITLE)
        root.geometry("740x480")
        root.minsize(560, 320)
        root.protocol("WM_DELETE_WINDOW", self.hide)

        top = tk.Frame(root, padx=10, pady=8)
        top.pack(fill="x")
        # §5.1 п.2: крупный статус одним словом (мелкие технические строки ниже)
        self.lbl_status = tk.Label(top, text="ОТКЛЮЧЕНО", anchor="w",
                                   font=STATUS_FONT, foreground=ST_RED)
        self.lbl_status.pack(side="left")
        # §5.1 п.1: строка обновления конфига (mtime), янтарная при >24 ч
        self.lbl_cfg = tk.Label(top, text="", anchor="e",
                                font=("Segoe UI", 9), fg="#777")
        self.lbl_cfg.pack(side="right")

        tech = tk.Frame(root, padx=10)
        tech.pack(fill="x")
        self.lbl_mode = tk.Label(tech, text="РЕЖИМ: —", anchor="w",
                                 font=("Segoe UI", 11, "bold"))
        self.lbl_mode.pack(side="left")
        self.lbl_core = tk.Label(tech, text="Ядро: …", anchor="w",
                                 font=("Segoe UI", 10))
        self.lbl_core.pack(side="left", padx=(18, 0))
        self.lbl_node = tk.Label(tech, text="Группа auto: —", anchor="w",
                                 font=("Segoe UI", 10))
        self.lbl_node.pack(side="left", padx=(18, 0))

        # §5.1 п.3/п.4: «Мой IP» сразу под статусом + объяснённый kill-switch
        iprow = tk.Frame(root, padx=10, pady=4)
        iprow.pack(fill="x")
        self.btn_myip = tk.Button(iprow, text="Мой IP", command=my_ip)
        self.btn_myip.pack(side="left")
        self.lbl_ip = tk.Label(iprow, text="IP: —", anchor="w",
                               font=("Segoe UI", 10), fg="#777")
        self.lbl_ip.pack(side="left", padx=10)
        self.lbl_ks = tk.Label(iprow, text="", anchor="e",
                               font=("Segoe UI", 10), fg="#777")
        self.lbl_ks.pack(side="right")

        btns = tk.Frame(root, padx=10, pady=6)
        btns.pack(fill="x")
        self.btn_on = tk.Button(btns, text="Включить",
                                command=lambda: self.cmd_q.put("on"))
        self.btn_on.pack(side="left")
        self.btn_off = tk.Button(btns, text="Выключить",
                                 command=lambda: self.cmd_q.put("off"))
        self.btn_off.pack(side="left", padx=6)
        tk.Button(btns, text="Проверить IP", command=check_ip).pack(side="left")
        tk.Button(btns, text="Обновить конфиг",
                  command=update_config).pack(side="left", padx=6)
        tk.Button(btns, text="Смена пароля",
                  command=lambda: self.cmd_q.put("chpw")).pack(side="left", padx=6)
        tk.Button(btns, text="Очистить лог UI",
                  command=self.clear_log).pack(side="left", padx=6)
        self.btn_on.focus_set()

        mid = tk.Frame(root, padx=10)
        mid.pack(fill="both", expand=True)
        self.txt = tk.Text(mid, wrap="word", state="disabled", font=("Consolas", 10),
                           background="#1e1e1e", foreground="#d4d4d4",
                           insertbackground="white", relief="flat", padx=8, pady=6)
        sb = tk.Scrollbar(mid, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(fill="both", expand=True)
        self.txt.tag_configure("switch", foreground="#f0e14a")
        self.txt.tag_configure("error", foreground="#f48771")
        self.txt.tag_configure("ok", foreground="#89d185")

        foot = tk.Label(root, text="Запуск приложения = «Включить»; «Выключить» — полный стоп "
                                   "(0 процессов, штатная связь); закрытие окна — сворачивает в трей\n"
                                   "Лог пишется также в switch-log.txt · kill-switch volatile: "
                                   "при обрыве ядра утечек нет, после ребута — всегда штатная связь",
                        anchor="w", fg="#777", padx=10, pady=4)
        foot.pack(fill="x")

    def hide(self):
        self.root.withdraw()

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def clear_log(self):
        with state.lock:
            state.events.clear()
        self.shown = 0
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")

    def refresh(self):
        with state.lock:
            up, node = state.core_up, state.node
            starting = state.starting
            events = list(state.events)
            ip_line, ip_fg = state.ip_line, state.ip_fg
            ks_rules = state.ks_rules
        if starting:
            self.lbl_mode.configure(text="РЕЖИМ: ВКЛЮЧЕНИЕ...", foreground=ST_AMBER)
        elif up:
            self.lbl_mode.configure(text="РЕЖИМ: ВКЛЮЧЕНО", foreground=ST_GREEN)
        else:
            self.lbl_mode.configure(text="РЕЖИМ: ВЫКЛЮЧЕНО", foreground=ST_RED)
        # --- §5.1 п.2: крупный статус одним словом (из логики опроса ядра)
        if starting:
            word, wfg = "ВКЛЮЧЕНИЕ…", ST_AMBER
        elif up:
            word, wfg = "ПОДКЛЮЧЕНО", ST_GREEN
        else:
            word, wfg = "ОТКЛЮЧЕНО", ST_RED
        self.lbl_status.configure(text=word, foreground=wfg)
        # --- §5.1 п.1: mtime конфига; пересчитывается каждый цикл — после
        #     «Обновить конфиг» строка обновляется сразу
        cfg = config_path()
        try:
            mtime = os.path.getmtime(cfg)
            if time.time() - mtime > CFG_STALE_SEC:
                ctext, cfg_fg = "Конфиг не обновлялся >24 ч — обновить", ST_AMBER
            else:
                ctext, cfg_fg = ("Конфиг обновлён "
                                 + datetime.datetime.fromtimestamp(mtime).strftime("%d.%m %H:%M"),
                                 "#777")
        except OSError:
            ctext, cfg_fg = "Конфиг не найден", "#888"
        self.lbl_cfg.configure(text=ctext, foreground=cfg_fg)
        # --- §5.1 п.4: объяснённое состояние kill-switch (по факту KS-правил)
        if starting or up:
            if ks_rules is None:
                ktext, kfg = "Блокировки: проверка…", "#777"
            elif ks_rules > 0:
                ktext, kfg = "Блокировка активна — защита от утечек", ST_GREEN
            else:
                ktext, kfg = "Блокировки нет", ST_AMBER
        else:
            ktext, kfg = "Блокировки нет — штатная связь", "#777"
        self.lbl_ks.configure(text=ktext, foreground=kfg)
        # --- §5.1 п.3: результат «Мой IP» (вне истории)
        self.lbl_ip.configure(text=ip_line, foreground=ip_fg)
        self.lbl_core.configure(text="Ядро: %s" % ("запущено" if up else "остановлено/не отвечает"))
        self.lbl_node.configure(text="Группа auto: %s" % node)
        # «Включить» доступен при готовом конфиге (§5.1 п.5)
        self.btn_on.configure(state="disabled"
                              if (up or starting or not os.path.isfile(cfg)) else "normal")
        self.btn_off.configure(state="disabled" if starting else "normal")
        self._write_snapshot({
            "status_word": word, "status_fg": wfg,
            "status_font": "%s %s %s" % STATUS_FONT,
            "config_line": ctext, "config_fg": cfg_fg,
            "ip_line": ip_line, "ip_fg": ip_fg,
            "ks_line": ktext, "ks_fg": kfg,
            "mode_small": self.lbl_mode.cget("text"),
            "core_small": self.lbl_core.cget("text"),
            "node_small": self.lbl_node.cget("text"),
            "btn_on_state": str(self.btn_on.cget("state")),
            # идентификация кнопок для smoke (кросспроцессный текст кнопок
            # tkinter не читается — hwnd берём из процесса приложения)
            "btn_myip_hwnd": int(self.btn_myip.winfo_id()),
            "root_hwnd": int(self.root.winfo_id()),
            # Tk-фокус (текст виджета) — smoke нажимает «Мой IP» только после
            # подтверждения фокуса (защита от случайного «Включить»)
            "tk_focus": self._tk_focus_text(),
            "buttons": [str(self.btn_on.cget("text")),
                        str(self.btn_off.cget("text")),
                        str(self.btn_myip.cget("text"))],
        })
        if len(events) > self.shown:
            self.txt.configure(state="normal")
            for line in events[self.shown:]:
                if "ПЕРЕКЛЮЧЕНИЕ" in line or "ВКЛЮЧЕНО" in line:
                    tag = "switch"
                elif ("ОШИБКА" in line or "НЕ отвечает" in line or "ROLLBACK" in line
                      or "УТЕЧКА" in line):
                    tag = "error"
                elif ("OK" in line or "утечек нет" in line or "подтверждён" in line
                      or "DONE" in line):
                    tag = "ok"
                else:
                    tag = ""
                self.txt.insert("end", line + "\n", tag)
            self.shown = len(events)
            self.txt.see("end")
            self.txt.configure(state="disabled")

    def _tk_focus_text(self):
        """Текст виджета с Tk-фокусом ('' если недоступен) — для smoke."""
        try:
            foc = self.root.focus_get()
            if foc is None:
                return ""
            return str(foc.cget("text"))
        except Exception:
            return ""

    def _write_snapshot(self, snap):
        """§5.1: снимок видимых строк UI в ui-state.json (для smoke-тестов);
        файл пишется только при изменении значений."""
        text = json.dumps(snap, ensure_ascii=False, indent=1)
        if text == self._last_snap:
            return
        try:
            with open(UI_STATE, "w", encoding="utf-8", newline="\n") as f:
                f.write(text + "\n")
            self._last_snap = text
        except OSError:
            pass

    def pump(self):
        try:
            while True:
                cmd = self.cmd_q.get_nowait()
                if cmd == "show":
                    self.show()
                elif cmd == "quit":
                    shutdown()
                    return
                elif cmd == "on":
                    if not state.unlocked:          # Г1: подстраховка (второй барьер)
                        state.log("«ВКЛЮЧИТЬ» отклонён: приложение заблокировано")
                    else:
                        threading.Thread(target=start_pipeline, daemon=True).start()
                elif cmd == "chpw":
                    ChangePasswordWindow(self.root)
                elif cmd == "off":
                    if messagebox.askyesno(
                            "Выключить VPN?",
                            "Будет выполнен полный стоп: процессы 0, kill-switch снят,\n"
                            "фаервол выключен — штатная связь (IP провайдера).\n"
                            "Оболочка завершится. Продолжить?"):
                        threading.Thread(target=stop_pipeline, daemon=True).start()
        except queue.Empty:
            pass
        self.refresh()
        self.root.after(400, self.pump)


# --------------------------------------------------------------------------- tray

def icons_dir():
    """Папка icons с PNG/ico: в бандле PyInstaller (sys._MEIPASS) или рядом
    со скриптом (запуск из исходников / раскладка mir-tray/_internal)."""
    bases = [b for b in (getattr(sys, "_MEIPASS", None), APP_DIR) if b]
    for base in bases:
        cand = os.path.join(base, "icons")
        if os.path.isdir(cand):
            return cand
    return os.path.join(APP_DIR, "icons")


def load_icon(name):
    """PNG из папки icons (копии экспортов «МИР»). None — файла нет."""
    try:
        with Image.open(os.path.join(icons_dir(), name)) as im:
            return im.convert("RGBA")
    except OSError:
        return None


def status_image(status):
    """Иконка состояния: статусный PNG «МИР» (узел связи перекрашен),
    запасной вариант — прежняя программная отрисовка (если PNG нет)."""
    img = load_icon(STATUS_FILES.get(status, STATUS_FILES["off"]))
    return img if img is not None else make_image(STATUS_FALLBACK.get(status, RED))


def make_image(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((3, 3, 61, 61), fill=color, outline=(255, 255, 255, 255), width=3)
    d.polygon([(26, 20), (26, 44), (46, 32)], fill=(255, 255, 255, 255))
    return img


def build_icon(cmd_q):
    menu = pystray.Menu(
        pystray.MenuItem("Открыть окно",
                         lambda: cmd_q.put("show"), default=True),
        pystray.MenuItem("Включить", lambda: cmd_q.put("on")),
        pystray.MenuItem("Выключить", lambda: cmd_q.put("off")),
        pystray.MenuItem("Смена пароля", lambda: cmd_q.put("chpw")),
        pystray.MenuItem("Выход (VPN остаётся включённым)",
                         lambda: cmd_q.put("quit")),
    )
    return pystray.Icon("vpn_client", status_image("off"), "МИР", menu)


icon = None
root = None


def shutdown():
    state.alive = False
    try:
        icon.stop()
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass


def main():
    global icon, root
    # Single-instance guard (С3): ручной запуск не должен порождать вторую копию.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW(None, False, "Local\\VPNClientTray_S4")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return
    cmd_q = queue.Queue()

    # Г1: сначала — модальное окно входа (первый запуск: задание мастер-пароля).
    # Главное окно, трей, мониторинг и авто-старт «Включить» — ТОЛЬКО после входа.
    root = tk.Tk()
    root.withdraw()
    first_run = auth_load() is None
    state.log("Г1: окно входа (%s)" % ("задание мастер-пароля" if first_run else "ввод пароля"))
    try:
        lock = AuthWindow(root, first_run)
    except Exception as e:
        state.log("ОШИБКА окна входа: %r" % e)
        raise
    root.wait_window(lock)
    if not lock.result:
        state.log("Г1: вход отменён — выход из приложения")
        try:
            root.destroy()
        except Exception:
            pass
        return
    state.unlocked = True
    state.log("Г1: вход выполнен — интерфейс разблокирован")

    # §5.1 п.5: подсказка первого запуска — только если доступ не настроен
    # (нет сохранённой capability-ссылки и нет локального конфига)
    if onboarding_needed():
        state.log("первый запуск: доступ не настроен — окно настройки (ссылка владельца)")
        ob = OnboardingWindow(root)
        root.wait_window(ob)
        if ob.result:
            state.log("доступ настроен: конфиг сохранён локально, «Включить» доступно")
        else:
            state.log("настройка доступа отложена — «Включить» без конфига недоступно")

    icon = build_icon(cmd_q)
    threading.Thread(target=icon.run, daemon=True).start()

    root.deiconify()
    app = App(root, cmd_q)
    threading.Thread(target=monitor, daemon=True).start()

    if "--change-password" in sys.argv[1:]:
        ChangePasswordWindow(root)

    # Запуск приложения = «Включить» (старт-логика; UAC запросит setup-s3.ps1).
    # Если ядро уже работает (оболочка перезапущена при «Включено») — просто мониторинг.
    # Без готового конфига авто-старт не запускается (§5.1 п.5) — ядро не поднялось бы.
    if not api_alive():
        if os.path.isfile(config_path()):
            cmd_q.put("on")
        else:
            state.log("авто-старт «Включить» пропущен: конфиг не настроен — "
                      "введите ссылку доступа при следующем запуске")
    else:
        state.log("режим «Включено» уже активен (ядро работает) — подключаю мониторинг")

    app.pump()
    root.mainloop()


if __name__ == "__main__":
    main()
