r"""
PC Game & RAM Optimizer v7.0 — Universal (Cualquier PC / Juego nativo + Emuladores)
Guarda como: game_ram_optimizer_gui.py

Compilar:
  & ".\.venv\Scripts\python.exe" -m PyInstaller --onefile --uac-admin --windowed --name PC_Game_RAM_Optimizer_v7 game_ram_optimizer_gui.py
"""
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import winreg
from pathlib import Path

try:
    import psutil
except ImportError:
    ctypes.windll.user32.MessageBoxW(
        0, "Falta psutil. Instálalo con:\npy -m pip install psutil", "Error", 0x10
    )
    sys.exit(1)

if os.name != "nt":
    print("Solo Windows.")
    sys.exit(1)

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

STATE_FILE = BASE_DIR / "optimizer_state.json"
REG_BACKUP_FILE = BASE_DIR / "backup_registry.json"

# ---------------------------------------------------------------------------
# Win32 APIs 64-bit
# ---------------------------------------------------------------------------
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.SetSystemFileCacheSize.argtypes = [ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
kernel32.SetSystemFileCacheSize.restype = wintypes.BOOL
kernel32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL

psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
psapi.EmptyWorkingSet.restype = wintypes.BOOL

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]

user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [
        ("PrivilegeCount", wintypes.DWORD),
        ("Privileges", LUID_AND_ATTRIBUTES * 1),
    ]

advapi32.OpenProcessToken.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.LookupPrivilegeValueW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)
]
advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
advapi32.AdjustTokenPrivileges.argtypes = [
    wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
    wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p
]
advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

ntdll.NtSetSystemInformation.argtypes = [
    ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong
]
ntdll.NtSetSystemInformation.restype = ctypes.c_ulong

# ---------------------------------------------------------------------------
# Normalización de nombres (ignora espacios, guiones, puntos)
# ---------------------------------------------------------------------------
def norm_text(s: str) -> str:
    return re.sub(r"[\s_.-]+", "", (s or "").lower())


# ---------------------------------------------------------------------------
# Patrones de emuladores (normalizados)
# ---------------------------------------------------------------------------
EMULATOR_PATTERNS_RAW = {
    "GameLoop / CODM": ["glaxbox", "gameloopemulator", "aow_exe"],
    "BlueStacks": ["hd-player", "bluestacks"],
    "LDPlayer": ["dnplayer", "ldvboxheadless", "ld9boxheadless"],
    "MuMu Player": [
        "mumu android device",
        "mumuandroiddevice",
        "mumuvmheadless",
        "mumu vm headless",
        "mumunxdevice",
    ],
}
EMULATOR_NORM = {
    k: [norm_text(x) for x in v] for k, v in EMULATOR_PATTERNS_RAW.items()
}

EMULATOR_EXCLUDE_NORM = [
    norm_text(x) for x in [
        "remotebackend", "launcher", "service", "assistant",
        "updater", "helper", "reporter", "crash",
        "bstksvc", "mumuplayer.exe", "gameloop.exe",
    ]
]

# Núcleo exacto de Windows (se normaliza)
CORE_EXACT_RAW = [
    "system", "system idle process", "registry", "memory compression",
    "secure system", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "winlogon.exe", "svchost.exe", "dwm.exe", "audiodg.exe",
    "fontdrvhost.exe", "sihost.exe", "taskhostw.exe", "ctfmon.exe",
    "conhost.exe", "lsaiso.exe", "dasHost.exe", "userinit.exe",
    "logonui.exe", "spoolsv.exe", "wudfhost.exe", "dllhost.exe",
    "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe", "runtimebroker.exe",
    "lockapp.exe", "backgroundtaskhost.exe", "taskmgr.exe",
]
CORE_EXACT = {norm_text(x) for x in CORE_EXACT_RAW}

# Drivers / audio / GPU host / seguridad base (normalizados)
DRIVER_EXACT_RAW = [
    "amdrsserv.exe", "atiesrxx.exe", "ati2evxx.exe", "amdow.exe",
    "amdexternal events client module.exe",
    "rtkauduservice64.exe", "rtkbtmaniconnect.exe", "realtek",
    "nvcontainer.exe", "nvdisplay.container.exe", "nvidia",
    "igfx", "intelcp",
    "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "audiodg.exe",
    "gameinputsvc.exe", "gameinput host service.exe",
]
DRIVER_EXACT = {norm_text(x) for x in DRIVER_EXACT_RAW}

# Anti-cheats (nunca tocar)
ANTICHEAT_NORM = [
    norm_text(x) for x in [
        "easyanticheat", "easyanticheat_eos", "battleye", "beservice",
        "beclient", "vgc.exe", "vgtray.exe", "ace-guard", "sguard64",
        "tencentprotect", "xigncode", "nprotect", "gameguard",
        "denuvo", "ricochet", "faceit", "esea", "pnkbstra", "pnkbstrb",
    ]
]

# Procesos de Windows que SÍ se pueden cerrar para liberar RAM (Búsqueda/Widgets/GameBar)
KILL_SYSTEM_BG_NORM = [
    norm_text(x) for x in [
        "searchhost.exe", "searchapp.exe", "searchprotocolhost.exe",
        "searchfilterhost.exe", "widgets.exe", "widgetservice.exe",
        "gamebar.exe", "xboxgamebarwidgets.exe", "gamebarftserver.exe",
        "microsoft.photos.exe", "yourphone.exe", "phoneexperiencehost.exe",
        "cortana.exe", "peopleexperiencehost.exe",
    ]
]

# Bloatware / apps de usuario que siempre se intentan cerrar en Modo Extremo
KILL_APP_NORM = [
    norm_text(x) for x in [
        # Navegadores
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
        "vivaldi.exe", "msedgewebview2.exe",
        # Editores / desarrollo
        "code.exe", "devenv.exe", "pycharm", "idea64", "webstorm",
        "figma agent", "node.exe", "java.exe", "npm", "git",
        # Comunicación / multimedia
        "teams.exe", "ms-teams.exe", "discord.exe", "telegram.exe",
        "whatsapp.exe", "slack.exe", "zoom.exe", "skype.exe",
        "spotify.exe", "spotify widget", "vlc.exe", "obs64.exe", "obs32.exe",
        # Lanzadores / clientes de juego
        "epicgameslauncher", "epicwebhelper", "steam.exe", "steamwebhelper",
        "riotclient", "battle.net", "galaxyclient", "origin.exe",
        "eadesktop", "eabackgroundservice", "ubisoftconnect", "upc.exe",
        "xbox.exe", "xboxpcapp", "gamingservices", "xboxapp",
        # Torrents / DBs / servidores / contenedores
        "utorrent", "utweb", "qbittorrent", "bittorrent",
        "sqlservr.exe", "sqltelemetry", "sql server telemetry",
        "mysqld.exe", "httpd.exe", "apache",
        "docker.exe", "dockerd.exe", "com.docker.backend", "vpnkit",
        # Sincronización / overlays / utilidades
        "onedrive.exe", "microsoft onedrive sync", "filecoauth.exe",
        "dropbox.exe", "googledrivefs",
        "msiafterburner", "rtss", "rivatuner",
        "pnkbstra", "pnkbstrb",
        "googleupdate", "googleupdater", "edgeupdate", "microsoftedgeupdate",
        # 360 / seguridad de terceros (si bloquea, se registra)
        "360tray.exe", "360sd.exe", "360rp.exe", "zhudongfangyu.exe",
        "qhactive", "qhsafetray",
        # Backends de emuladores que no sean el objetivo
        "mumuplayerremotebackend", "gameloopdldsvr.exe",
        "gameloopassistant.exe", "gameloopvfs.exe", "gameloopservice.exe",
        # Widgets / WebView2 / otros
        "widgets.exe", "widgetservice.exe",
    ]
]

# Servicios pesados que se detienen temporalmente (se comprueba si existen)
SERVICES_TO_STOP = ["SysMain", "WSearch", "DiagTrack", "MapsBroker", "RetailDemo", "Fax"]

HIGH_PERF_ALIAS = "SCHEME_MIN"  # Funciona en cualquier idioma de Windows
CREATE_NO_WINDOW = 0x08000000

# Nombres de prioridad para mostrar en UI (sin depender de psutil.PRIORITY_CLASS_MAP)
PRIORITY_CLASS_NAMES = {
    0x00000040: "IDLE",
    0x00004000: "BELOW_NORMAL",
    0x00000020: "NORMAL",
    0x00008000: "ABOVE_NORMAL",
    0x00000080: "HIGH",
    0x00000100: "REALTIME",
}


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def run_cmd(cmd: str):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)


def matches(name: str, norm_patterns) -> bool:
    n = norm_text(name)
    return any(p in n for p in norm_patterns)


def load_json(path: Path, default):
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path: Path, data):
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Info de hardware (genérica para cualquier PC)
# ---------------------------------------------------------------------------
def get_gpu_name() -> str:
    try:
        res = run_cmd(
            'powershell -NoProfile -Command "(Get-CimInstance Win32_VideoController).Name -join \', \'"'
        )
        out = res.stdout.strip()
        if out:
            return out
    except Exception:
        pass
    try:
        res = run_cmd("wmic path win32_VideoController get name")
        lines = [l.strip() for l in res.stdout.splitlines()[1:] if l.strip()]
        if lines:
            return ", ".join(lines)
    except Exception:
        pass
    return "GPU no detectada"


# ---------------------------------------------------------------------------
# Detección de ventanas y juego activo
# ---------------------------------------------------------------------------
def enum_visible_windows():
    result = []
    sw = user32.GetSystemMetrics(0) or 1920
    sh = user32.GetSystemMetrics(1) or 1080

    def callback(hwnd, lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            large = (w >= sw * 0.5 and h >= sh * 0.5) and w > 200 and h > 200
            minimized = bool(user32.IsIconic(hwnd))
            result.append({
                "pid": pid.value, "title": title, "hwnd": hwnd,
                "w": w, "h": h, "large": large, "minimized": minimized,
            })
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(callback), 0)
    except Exception:
        pass
    return result


def get_foreground_info():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    length = user32.GetWindowTextLengthW(hwnd)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
    return (pid.value if pid.value else None), title


def is_emulator_name(name: str) -> bool:
    if matches(name, EMULATOR_EXCLUDE_NORM):
        return False
    return any(matches(name, pats) for pats in EMULATOR_NORM.values())


def detect_active_target(manual_exe=None):
    """
    Devuelve dict {name, exe, pid, kind, title, mem_mb, cpu, source} o None.
    Prioriza:
      1. Manual seleccionado (si está vivo)
      2. Juego nativo activo (ventana grande/primer plano/ruta de juego/CPU+RAM)
      3. Emulador con VM activa (CPU alta o primer plano)
      4. Emulador en segundo plano (solo si no hay juego nativo activo)
    """
    my_pid = os.getpid()

    # 1. Manual
    if manual_exe and os.path.exists(manual_exe):
        base = os.path.basename(manual_exe).lower()
        for p in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
            try:
                if (p.info["exe"] or "").lower() == manual_exe.lower() or (p.info["name"] or "").lower() == base:
                    mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
                    return {
                        "name": p.info["name"], "exe": p.info["exe"], "pid": p.info["pid"],
                        "kind": "Manual", "title": "", "cpu": p.info["cpu_percent"] or 0.0,
                        "mem_mb": mem, "source": "manual",
                    }
            except Exception:
                continue

    windows = enum_visible_windows()
    fg_pid, fg_title = get_foreground_info()
    sw = user32.GetSystemMetrics(0) or 1920
    sh = user32.GetSystemMetrics(1) or 1080

    # Mapa pid -> mejor ventana
    win_by_pid = {}
    for w in windows:
        prev = win_by_pid.get(w["pid"])
        if prev is None or (w["large"] and not prev["large"]) or (len(w["title"]) > len(prev["title"])):
            win_by_pid[w["pid"]] = w

    # 2. Evaluar juego nativo y emuladores
    native_candidates = []
    emu_candidates = []

    game_path_hints = [
        "steamapps", "epic games", "riot games", "gog galaxy", "ubisoft",
        "ea games", "origin games", "xboxgames", "minecraft", "roblox",
        "battlenet", "blizzard", "call of duty", "cod", "valorant",
        "fortnite", "apex", "cs2", "counter-strike", "dota", "league of legends",
        "gta", "cyberpunk", "witcher", "elden ring", "rockstar", "bethesda",
        "hoyoverse", "mihoyo", "genshin", "starrail", "wuthering",
        "\\games\\", "\\game\\",
    ]
    game_exe_hints = [
        "shipping", "win64", "win32", "dx11", "dx12", "vulkan",
        "game.exe", "gameclient", "client-win64", "unityplayer",
    ]
    non_game_names_norm = [
        norm_text(x) for x in [
            "explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe",
            "code.exe", "devenv.exe", "teams.exe", "ms-teams.exe",
            "discord.exe", "telegram.exe", "whatsapp.exe", "slack.exe",
            "spotify.exe", "vlc.exe", "obs64.exe", "taskmgr.exe",
            "powershell.exe", "pwsh.exe", "windowsterminal.exe", "cmd.exe",
            "mumuplayerremotebackend", "gameloop.exe", "gamelooplauncher",
            "optimizer", "pcgameramoptimizer", "systemsettings", "snippingtool",
            "searchhost", "widgets", "widgetservice", "msedgewebview2",
            "epicgameslauncher", "steam.exe", "steamwebhelper",
            "riotclient", "battle.net", "xbox.exe",
        ]
    ]

    for p in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
        try:
            pid = p.info["pid"]
            if pid == my_pid:
                continue
            name = p.info["name"] or ""
            exe = p.info["exe"] or ""
            low_name = name.lower()
            low_exe = exe.lower()
            n_name = norm_text(name)
            mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
            cpu = p.info["cpu_percent"] or 0.0

            if n_name in CORE_EXACT or n_name in DRIVER_EXACT:
                continue
            if matches(name, ANTICHEAT_NORM):
                continue
            if any(ng in n_name for ng in non_game_names_norm):
                continue

            w = win_by_pid.get(pid)
            is_fg = (pid == fg_pid)
            has_win = w is not None
            large = bool(w and w["large"])
            minimized = bool(w and w["minimized"])

            # ¿Es emulador?
            emu_kind = None
            if not matches(name, EMULATOR_EXCLUDE_NORM):
                for kind, pats in EMULATOR_NORM.items():
                    if matches(name, pats):
                        emu_kind = kind
                        break

            if emu_kind:
                # VM real requiere algo de RAM o CPU
                if mem < 60 and cpu < 2:
                    continue
                score = 15.0
                if mem >= 400:
                    score += 10
                if mem >= 1000:
                    score += 15
                if cpu > 3:
                    score += 10
                if cpu > 10:
                    score += 20
                if cpu > 20:
                    score += 25
                if is_fg:
                    score += 35
                if large:
                    score += 20
                # La ventana del emulador puede pertenecer al frontend (GameLoop.exe / MuMuPlayer.exe)
                # Si el frontend está en primer plano, dar bonus
                if fg_pid and fg_pid != pid:
                    try:
                        fg_name = psutil.Process(fg_pid).name()
                        if matches(fg_name, pats):
                            score += 30
                    except Exception:
                        pass
                emu_candidates.append({
                    "name": name, "exe": exe, "pid": pid, "kind": f"Emulador ({emu_kind})",
                    "title": w["title"] if w else "", "cpu": cpu, "mem_mb": mem,
                    "source": "emulator", "_score": score,
                })
                continue

            # Juego nativo
            if mem < 150 and cpu < 2 and not (has_win and large):
                continue
            score = 0.0
            if has_win:
                if large:
                    score += 25
                if is_fg:
                    score += 30
                if not minimized:
                    score += 5
                if w["title"]:
                    score += 2
            if any(h in low_exe for h in game_path_hints):
                score += 30
            if any(h in low_name for h in game_exe_hints):
                score += 20
            if mem > 250:
                score += 10
            if mem > 800:
                score += 15
            if mem > 2000:
                score += 20
            if cpu > 2:
                score += 8
            if cpu > 8:
                score += 15
            if cpu > 20:
                score += 20

            # Si tiene ventana grande o ruta de juego, considerar; o CPU/RAM alta
            if score >= 30 or (has_win and large and mem > 200):
                native_candidates.append({
                    "name": name, "exe": exe, "pid": pid, "kind": "Juego nativo",
                    "title": w["title"] if w else "", "cpu": cpu, "mem_mb": mem,
                    "source": "native", "_score": score,
                })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    native_candidates.sort(key=lambda x: (x["_score"], x["mem_mb"]), reverse=True)
    emu_candidates.sort(key=lambda x: (x["_score"], x["mem_mb"]), reverse=True)

    best_native = native_candidates[0] if native_candidates else None
    best_emu = emu_candidates[0] if emu_candidates else None

    if best_native and best_emu:
        # Si el juego nativo tiene ventana grande o está en primer plano, gana sobre emulador en segundo plano
        if best_native["_score"] >= best_emu["_score"]:
            best = best_native
        else:
            # Penalizar emulador si es de fondo y hay juego nativo con puntuación decente
            if best_native["_score"] >= 50 and best_emu["_score"] < 60:
                best = best_native
            else:
                best = best_emu
    elif best_native:
        best = best_native
    elif best_emu:
        best = best_emu
    else:
        best = None

    if best:
        best.pop("_score", None)
    return best


# ---------------------------------------------------------------------------
# Privilegios y RAM
# ---------------------------------------------------------------------------
def enable_privilege(priv_name: str) -> bool:
    try:
        TOKEN_ADJUST_PRIVILEGES = 0x0020
        TOKEN_QUERY = 0x0008
        SE_PRIVILEGE_ENABLED = 0x00000002

        h_token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(),
            TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
            ctypes.byref(h_token),
        ):
            return False

        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, priv_name, ctypes.byref(luid)):
            kernel32.CloseHandle(h_token)
            return False

        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED

        ctypes.set_last_error(0)
        ok = advapi32.AdjustTokenPrivileges(
            h_token, False, ctypes.byref(tp), ctypes.sizeof(tp), None, None
        )
        err = ctypes.get_last_error()
        kernel32.CloseHandle(h_token)
        return bool(ok) and err != 1300
    except Exception:
        return False


def enable_all_mem_privileges():
    for priv in (
        "SeProfileSingleProcessPrivilege",
        "SeIncreaseQuotaPrivilege",
        "SeDebugPrivilege",
    ):
        enable_privilege(priv)


def purge_standby_and_modified():
    statuses = []
    ok = False
    try:
        enable_all_mem_privileges()
        SystemMemoryListInformation = 80
        for cmd_val in (2, 3, 4, 5):
            cmd = ctypes.c_ulong(cmd_val)
            status = ntdll.NtSetSystemInformation(
                SystemMemoryListInformation, ctypes.byref(cmd), ctypes.sizeof(cmd)
            )
            statuses.append(int(status))
            if status == 0:
                ok = True
    except Exception:
        pass
    return ok, statuses


def trim_process_working_set(pid: int) -> bool:
    try:
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_QUERY_INFORMATION = 0x0400
        h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
        if not h:
            return False
        psapi.EmptyWorkingSet(h)
        kernel32.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        kernel32.CloseHandle(h)
        return True
    except Exception:
        return False


def optimize_ram(target_pid=None, log_fn=print):
    vm_before = psutil.virtual_memory()
    before_mb = vm_before.available / 1024**2
    log_fn(f"[RAM] Antes: {vm_before.percent:.0f}% usado | Disponible: {before_mb:.0f} MB")

    ok, statuses = purge_standby_and_modified()
    if ok:
        log_fn(f"[RAM] Standby/Modified/WorkingSets purgados OK (status={statuses})")
    else:
        log_fn(f"[RAM] Purga devolvió status={statuses} (puede estar bloqueado por antivirus/360)")

    try:
        enable_privilege("SeIncreaseQuotaPrivilege")
        kernel32.SetSystemFileCacheSize(ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0)
    except Exception:
        pass

    trimmed = 0
    self_pid = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            n_name = norm_text(name)
            if pid in (self_pid, target_pid):
                continue
            if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
                continue
            rss = (proc.info["memory_info"].rss if proc.info["memory_info"] else 0) / 1024**2
            if rss < 10:
                continue
            if trim_process_working_set(pid):
                trimmed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    time.sleep(0.3)
    vm_after = psutil.virtual_memory()
    after_mb = vm_after.available / 1024**2
    freed = max(0, after_mb - before_mb)
    log_fn(
        f"[RAM] Working sets recortados: {trimmed} | Después: {vm_after.percent:.0f}% usado | "
        f"Disponible: {after_mb:.0f} MB (Liberados: {freed:.0f} MB)"
    )
    return int(freed)


# ---------------------------------------------------------------------------
# Servicios pesados (independiente del idioma)
# ---------------------------------------------------------------------------
def stop_heavy_services(state: dict, log_fn=print):
    stopped = state.setdefault("stopped_services", [])
    for svc_name in SERVICES_TO_STOP:
        try:
            svc = psutil.win_service_get(svc_name)
            if svc.status() != "running":
                continue
            svc.stop()
            try:
                svc.wait(timeout=3)
            except Exception:
                pass
            if svc_name not in stopped:
                stopped.append(svc_name)
            log_fn(f"[SERVICIO] Detenido temporalmente: {svc_name}")
        except Exception:
            continue


def start_heavy_services(state: dict, log_fn=print):
    for svc_name in list(state.get("stopped_services", [])):
        try:
            svc = psutil.win_service_get(svc_name)
            if svc.status() != "running":
                svc.start()
                try:
                    svc.wait(timeout=3)
                except Exception:
                    pass
            log_fn(f"[SERVICIO] Reiniciado: {svc_name}")
        except Exception:
            continue
    state["stopped_services"] = []


# ---------------------------------------------------------------------------
# Registro / Red / GPU / Energía
# ---------------------------------------------------------------------------
def load_reg_backup():
    return load_json(REG_BACKUP_FILE, {})


def save_reg_backup(backup):
    save_json(REG_BACKUP_FILE, backup)


def set_reg_dword(root, subkey, name, value, backup, apply):
    full_key = f"{int(root)}|{subkey}|{name}"
    if full_key not in backup:
        old = {"root": int(root), "subkey": subkey, "name": name, "exists": False, "value": None, "type": None}
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
                v, t = winreg.QueryValueEx(k, name)
                old.update({"exists": True, "value": v, "type": t})
        except Exception:
            pass
        backup[full_key] = old
    if apply:
        try:
            with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)
        except Exception as e:
            print(f"[AVISO] Registro {name}: {e}")


def set_reg_sz(root, subkey, name, value, backup, apply):
    full_key = f"{int(root)}|{subkey}|{name}"
    if full_key not in backup:
        old = {"root": int(root), "subkey": subkey, "name": name, "exists": False, "value": None, "type": None}
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
                v, t = winreg.QueryValueEx(k, name)
                old.update({"exists": True, "value": v, "type": t})
        except Exception:
            pass
        backup[full_key] = old
    if apply:
        try:
            with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        except Exception as e:
            print(f"[AVISO] Registro {name}: {e}")


def revert_registry(log_fn=print):
    backup = load_reg_backup()
    if not backup:
        log_fn("No hay backup de registro.")
        return
    log_fn(f"Revirtiendo {len(backup)} valores de registro...")
    for item in backup.values():
        root = int(item["root"])
        try:
            with winreg.CreateKeyEx(root, item["subkey"], 0, winreg.KEY_SET_VALUE) as k:
                if item["exists"]:
                    winreg.SetValueEx(k, item["name"], 0, item["type"], item["value"])
                else:
                    try:
                        winreg.DeleteValue(k, item["name"])
                    except FileNotFoundError:
                        pass
        except Exception as e:
            log_fn(f"[AVISO] Revertir {item['name']}: {e}")
    try:
        REG_BACKUP_FILE.unlink()
    except Exception:
        pass
    run_cmd("ipconfig /flushdns")
    log_fn("Registro revertido.")


def optimize_registry_and_network(backup, apply, log_fn=print):
    log_fn("[REG] Red (Nagle/Throttling) + Memoria/Prioridad de CPU...")
    profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "NetworkThrottlingIndex", 0xFFFFFFFF, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "SystemResponsiveness", 10, backup, apply)
    set_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\PriorityControl",
        "Win32PrioritySeparation", 38, backup, apply,
    )
    total_ram_gb = psutil.virtual_memory().total / 1024**3
    mem_key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
    if total_ram_gb >= 8:
        set_reg_dword(winreg.HKEY_LOCAL_MACHINE, mem_key, "DisablePagingExecutive", 1, backup, apply)
    else:
        set_reg_dword(winreg.HKEY_LOCAL_MACHINE, mem_key, "DisablePagingExecutive", 0, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, mem_key, "LargeSystemCache", 0, backup, apply)

    ifaces_root = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
    tuned = 0
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ifaces_root) as root_k:
            idx = 0
            while True:
                try:
                    sub = winreg.EnumKey(root_k, idx)
                    idx += 1
                except OSError:
                    break
                path = f"{ifaces_root}\\{sub}"
                active = False
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as ik:
                        for val_name in ("DhcpIPAddress", "IPAddress"):
                            try:
                                v, _ = winreg.QueryValueEx(ik, val_name)
                                vals = v if isinstance(v, list) else [v]
                                if any(str(ip).strip() and not str(ip).startswith(("0.", "127.", "169.254.")) for ip in vals):
                                    active = True
                            except FileNotFoundError:
                                pass
                except Exception:
                    pass
                if not active:
                    continue
                set_reg_dword(winreg.HKEY_LOCAL_MACHINE, path, "TcpAckFrequency", 1, backup, apply)
                set_reg_dword(winreg.HKEY_LOCAL_MACHINE, path, "TCPNoDelay", 1, backup, apply)
                set_reg_dword(winreg.HKEY_LOCAL_MACHINE, path, "TcpDelAckTicks", 0, backup, apply)
                tuned += 1
    except Exception as e:
        log_fn(f"[AVISO] Interfaces: {e}")
    if apply:
        run_cmd("ipconfig /flushdns")
    log_fn(f"[OK] Red en {tuned} interfaz(es) activa(s) + ajustes de memoria")


def get_active_power_plan():
    res = run_cmd("powercfg /getactivescheme")
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", res.stdout)
    return m.group(1) if m else None


def optimize_gpu_and_power(target_exe, state, apply, log_fn=print):
    log_fn("[GPU/ENERGÍA] Plan Alto rendimiento + Game DVR off + GPU dedicada...")
    current_plan = get_active_power_plan()
    if "original_power_plan" not in state and current_plan:
        state["original_power_plan"] = current_plan

    exes = set()
    if target_exe:
        exes.add(target_exe)
    for p in psutil.process_iter(["name", "exe"]):
        try:
            name = p.info["name"] or ""
            if any(matches(name, pats) for pats in EMULATOR_NORM.values()) and p.info["exe"]:
                exes.add(p.info["exe"])
        except Exception:
            continue

    if apply:
        # SCHEME_MIN funciona en cualquier idioma; fallback a GUID estándar
        res = run_cmd(f"powercfg /setactive {HIGH_PERF_ALIAS}")
        if res.returncode != 0:
            run_cmd("powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c")

        set_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, {}, True)
        set_reg_dword(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
            "AppCaptureEnabled", 0, {}, True,
        )
        set_reg_dword(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
            "HistoricalCaptureEnabled", 0, {}, True,
        )

        gpu_key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        for exe in exes:
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, gpu_key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, "GpuPreference=2;")
                log_fn(f"[OK] GPU dedicada (GpuPreference=2): {os.path.basename(exe)}")
            except Exception as e:
                log_fn(f"[AVISO] GPU {exe}: {e}")
        log_fn("[OK] Plan Alto rendimiento + Game DVR off")
    else:
        log_fn(f"-> Se aplicaría plan Alto rendimiento, Game DVR off y GPU dedicada a {len(exes)} exe(s)")


# ---------------------------------------------------------------------------
# Protección estricta y cierre total de procesos
# ---------------------------------------------------------------------------
def is_system32_exe(exe: str) -> bool:
    low = (exe or "").lower()
    return (
        "\\windows\\system32\\" in low
        or "\\windows\\syswow64\\" in low
        or "\\windows\\systemapps\\" in low
    )


def build_protection(target):
    """
    Devuelve (keep_pids, keep_dirs, keep_patterns, keep_launchers)
    Protege solo el árbol del objetivo, su carpeta de instalación y lanzadores necesarios.
    """
    keep_pids = set()
    keep_dirs = set()
    keep_patterns = []
    launcher_patterns = []

    if not target:
        return keep_pids, keep_dirs, keep_patterns, launcher_patterns

    # 1. PID objetivo + hijos + padre directo (si es bootloader/launcher del mismo emulador/juego)
    try:
        p = psutil.Process(target["pid"])
        keep_pids.add(p.pid)
        for c in p.children(recursive=True):
            keep_pids.add(c.pid)
        try:
            parent = p.parent()
            if parent and parent.exe():
                # Mantener padre solo si es el mismo ejecutable/emulador
                if norm_text(parent.name()) in norm_text(p.name()) or matches(parent.name(), EMULATOR_EXCLUDE_NORM):
                    keep_pids.add(parent.pid)
        except Exception:
            pass
    except Exception:
        pass

    exe = target.get("exe")
    low_exe = (exe or "").lower()

    # 2. Carpeta de instalación
    if exe:
        try:
            exe_path = Path(exe).resolve()
            keep_dirs.add(str(exe_path.parent).lower())
            parent = exe_path.parent
            if any(k in str(parent).lower() for k in ("gameloop", "mumu", "bluestacks", "ldplayer")):
                keep_dirs.add(str(parent).lower())
                if parent.parent and any(
                    k in str(parent.parent).lower() for k in ("gameloop", "mumu", "bluestacks", "ldplayer")
                ):
                    keep_dirs.add(str(parent.parent).lower())
        except Exception:
            pass

    # 3. Patrones del objetivo
    if target.get("source") == "emulator":
        for kind, pats in EMULATOR_NORM.items():
            if kind in target.get("kind", ""):
                keep_patterns.extend(pats)
                break
        # Todos los procesos de la carpeta del emulador quedan protegidos por keep_dirs
    else:
        base = os.path.basename(exe or target.get("name") or "").lower()
        if base:
            keep_patterns.append(norm_text(base))

    # 4. Lanzadores necesarios según la ruta del juego
    if "steamapps" in low_exe or "\\steam\\" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["steam.exe", "steamwebhelper.exe", "gameoverlayui.exe"]])
    if "epic games" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["epicgameslauncher.exe", "epicwebhelper.exe"]])
    if "riot games" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["riotclientservices.exe", "riotclientux.exe"]])
    if "ea games" in low_exe or "origin games" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["origin.exe", "eadesktop.exe", "eabackgroundservice.exe"]])
    if "ubisoft" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["ubisoftconnect.exe", "upc.exe"]])
    if "gog galaxy" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["galaxyclient.exe"]])
    if "xboxgames" in low_exe:
        launcher_patterns.extend([norm_text(x) for x in ["xbox.exe", "gamingservices.exe"]])

    return keep_pids, keep_dirs, keep_patterns, launcher_patterns


def close_background_total(target, state, apply, aggressive_kill, kill_explorer, allow_stop_services, log_fn=print):
    log_fn("[PROCESOS] Cierre total de fondo (se conserva solo juego + sistema + anti-cheat)...")

    keep_pids, keep_dirs, keep_patterns, launcher_patterns = build_protection(target)
    self_pid = os.getpid()
    self_name_norm = norm_text(psutil.Process(self_pid).name())

    # Priorizar objetivo
    if target:
        try:
            p = psutil.Process(target["pid"])
            if apply:
                try:
                    p.nice(psutil.HIGH_PRIORITY_CLASS)
                except Exception:
                    pass
                try:
                    p.ionice(getattr(psutil, "IOPRIO_HIGH", 3))
                except Exception:
                    pass
                log_fn(f"[OBJETIVO] [{target['pid']}] {target['name']} -> HIGH + I/O HIGH ✅")
            else:
                log_fn(f"-> Objetivo [{target['pid']}] {target['name']} -> HIGH")
        except Exception as e:
            log_fn(f"[AVISO] Objetivo: {e}")

    killed = 0
    blocked = 0
    kept = 0

    # Snapshot para no iterar mientras matamos
    procs = list(psutil.process_iter(["pid", "name", "exe", "memory_info"]))
    for proc in procs:
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            exe = proc.info["exe"] or ""
            n_name = norm_text(name)
            low_exe = exe.lower()

            if pid == self_pid:
                continue
            # Bootloader de PyInstaller (mismo nombre)
            if n_name == self_name_norm or n_name.startswith("pcgameramoptimizer"):
                continue

            # 1. Whitelist del objetivo
            if pid in keep_pids:
                kept += 1
                continue
            if keep_patterns and matches(name, keep_patterns):
                kept += 1
                continue
            if exe and any(low_exe.startswith(d) for d in keep_dirs):
                kept += 1
                continue
            if launcher_patterns and matches(name, launcher_patterns):
                log_fn(f"[PROTEGIDO] [{pid}] {name} (lanzador necesario para el juego)")
                kept += 1
                continue

            # 2. Núcleo / drivers / anti-cheat
            if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
                kept += 1
                continue

            # 3. Explorer (opcional)
            if n_name == norm_text("explorer.exe"):
                if kill_explorer and apply:
                    try:
                        proc.terminate()
                        log_fn(f"[EXPLORER CERRADO] [{pid}] explorer.exe")
                        killed += 1
                    except Exception:
                        pass
                else:
                    kept += 1
                continue

            # 4. Sistema32/SystemApps: por defecto mantener, salvo lista explícita de fondo
            if is_system32_exe(exe):
                if matches(name, KILL_SYSTEM_BG_NORM):
                    pass  # se puede cerrar
                else:
                    kept += 1
                    continue

            # 5. Decidir si cerrar
            should_kill = False
            if aggressive_kill:
                # Fuera de System32: cualquier proceso de usuario/app/launcher/bloatware se cierra
                if not is_system32_exe(exe):
                    should_kill = True
                elif matches(name, KILL_SYSTEM_BG_NORM):
                    should_kill = True
            else:
                # Modo conservador: solo lista conocida
                if matches(name, KILL_APP_NORM):
                    should_kill = True

            # Si no es agresivo y no está en lista, mantener
            if not should_kill and not matches(name, KILL_APP_NORM):
                # Excepción: en agresivo queremos cerrar incluso apps desconocidas fuera de System32
                if not aggressive_kill:
                    kept += 1
                    continue

            if not apply:
                log_fn(f"-> Se cerraría [{pid}] {name}")
                continue

            # Cerrar
            try:
                proc.terminate()
            except psutil.AccessDenied:
                try:
                    proc.suspend()
                    trim_process_working_set(pid)
                    suspended = state.setdefault("suspended", [])
                    suspended.append({"pid": pid, "name": name, "create_time": proc.create_time()})
                    log_fn(f"[SUSPENDIDO*] [{pid}] {name} (acceso denegado a cerrar)")
                    killed += 1
                except Exception:
                    blocked += 1
                    log_fn(f"[BLOQUEADO] [{pid}] {name} (protegido/autoprotección)")
                continue
            except Exception:
                blocked += 1
                continue

            gone, alive = psutil.wait_procs([proc], timeout=0.15)
            if alive:
                for a in alive:
                    try:
                        a.kill()
                    except Exception:
                        pass
            log_fn(f"[CERRADO] [{pid}] {name}")
            killed += 1

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if apply and allow_stop_services:
        stop_heavy_services(state, log_fn)

    if apply:
        save_json(STATE_FILE, state)

    log_fn(f"[OK] Cerrados: {killed} | Bloqueados: {blocked} | Protegidos/Sistema: {kept}")
    if blocked > 0:
        log_fn("⚠️ Algunos procesos no se cerraron (normalmente 360 Total Security u otro antivirus).")
        log_fn("   Añade esta carpeta a exclusiones de 360 o desactiva su autoprotección temporalmente.")
    return killed, blocked


def restore_all(log_fn=print):
    state = load_json(STATE_FILE, {})
    if not state:
        log_fn("No hay estado guardado para restaurar.")
        return
    log_fn("[RESTORE] Restaurando servicios y plan de energía...")
    start_heavy_services(state, log_fn)

    # Reanudar procesos suspendidos (si los hubo)
    resumed = 0
    for item in state.get("suspended", []):
        try:
            p = psutil.Process(item["pid"])
            if p.name().lower() == item["name"].lower():
                p.resume()
                resumed += 1
        except Exception:
            continue

    if state.get("original_power_plan"):
        run_cmd(f"powercfg /setactive {state['original_power_plan']}")
        log_fn("[OK] Plan de energía restaurado.")

    try:
        STATE_FILE.unlink()
    except Exception:
        pass
    log_fn(f"Restaurado. Procesos reanudados: {resumed}. (Las apps cerradas deben abrirse de nuevo).")


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def launch_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, scrolledtext

    root = tk.Tk()
    root.title("PC Game & RAM Optimizer v7.0 — Universal")
    root.geometry("880x740")
    root.configure(bg="#121212")
    root.resizable(False, False)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Card.TFrame", background="#1e1e1e")
    style.configure("TLabel", background="#121212", foreground="#e0e0e0", font=("Segoe UI", 10))
    style.configure("Card.TLabel", background="#1e1e1e", foreground="#e0e0e0", font=("Segoe UI", 10))
    style.configure("Title.TLabel", background="#121212", foreground="#4fc3f7", font=("Segoe UI", 14, "bold"))
    style.configure("Game.TLabel", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 13, "bold"))
    style.configure("Sub.TLabel", background="#1e1e1e", foreground="#9e9e9e", font=("Segoe UI", 9))
    style.configure("Green.TLabel", background="#1e1e1e", foreground="#00e676", font=("Segoe UI", 11, "bold"))
    style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=6)
    style.configure("TCheckbutton", background="#1e1e1e", foreground="#e0e0e0", font=("Segoe UI", 9))

    manual_exe = {"path": None}
    last_detected = {"target": None}
    refresh_job = {"id": None}

    # Primar psutil cpu_percent para que la primera lectura no sea 0
    for _p in psutil.process_iter(["pid"]):
        try:
            _p.cpu_percent(None)
        except Exception:
            pass

    header = ttk.Frame(root, padding=(16, 12, 16, 4))
    header.pack(fill="x")
    ttk.Label(header, text="PC Game & RAM Optimizer v7.0 — Universal", style="Title.TLabel").pack(side="left")
    lbl_admin = ttk.Label(header, text="", style="TLabel")
    lbl_admin.pack(side="right")

    # --- Tarjeta juego ---
    card_game = ttk.Frame(root, style="Card.TFrame", padding=14)
    card_game.pack(fill="x", padx=16, pady=8)

    row_g = ttk.Frame(card_game, style="Card.TFrame")
    row_g.pack(fill="x")

    lbl_dot = tk.Label(row_g, text="●", bg="#1e1e1e", fg="#616161", font=("Segoe UI", 20))
    lbl_dot.pack(side="left", padx=(0, 10))

    col_g = ttk.Frame(row_g, style="Card.TFrame")
    col_g.pack(side="left", fill="x", expand=True)

    lbl_game_name = ttk.Label(col_g, text="Buscando juego en ejecución...", style="Game.TLabel")
    lbl_game_name.pack(anchor="w")
    lbl_game_info = ttk.Label(col_g, text="Abre tu juego/emulador; se detectará automáticamente.", style="Sub.TLabel")
    lbl_game_info.pack(anchor="w", pady=(2, 0))

    ttk.Button(row_g, text="Seleccionar .exe", command=lambda: choose_manual()).pack(side="right", padx=(6, 0))
    ttk.Button(row_g, text="Auto", command=lambda: reset_manual()).pack(side="right")

    # --- Tarjeta RAM/Hardware ---
    card_ram = ttk.Frame(root, style="Card.TFrame", padding=14)
    card_ram.pack(fill="x", padx=16, pady=4)

    lbl_hw = ttk.Label(card_ram, text="CPU/GPU: detectando...", style="Sub.TLabel")
    lbl_hw.pack(anchor="w", pady=(0, 6))

    row_ram = ttk.Frame(card_ram, style="Card.TFrame")
    row_ram.pack(fill="x")
    lbl_ram_txt = ttk.Label(row_ram, text="RAM: --", style="Card.TLabel")
    lbl_ram_txt.pack(side="left")
    lbl_ram_free = ttk.Label(row_ram, text="", style="Green.TLabel")
    lbl_ram_free.pack(side="right")

    bar_ram = ttk.Progressbar(card_ram, orient="horizontal", mode="determinate", maximum=100)
    bar_ram.pack(fill="x", pady=(8, 0))

    # --- Opciones ---
    card_opts = ttk.Frame(root, style="Card.TFrame", padding=10)
    card_opts.pack(fill="x", padx=16, pady=4)

    var_extreme = tk.BooleanVar(value=True)
    var_ram = tk.BooleanVar(value=True)
    var_services = tk.BooleanVar(value=True)
    var_net = tk.BooleanVar(value=True)
    var_explorer = tk.BooleanVar(value=False)
    var_reserve_core = tk.BooleanVar(value=False)

    ttk.Checkbutton(
        card_opts,
        text="🔥 Modo Cierre Total: cerrar TODOS los procesos de usuario/fondo no esenciales (Chrome, VS Code, Teams, Epic, uTorrent, MySQL, SQL, MuMu/GameLoop inactivo, etc.)",
        variable=var_extreme,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🧹 Optimizar RAM real (purgar Standby/Modified/WorkingSets + limpiar caché de archivos)",
        variable=var_ram,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="⚙️ Detener servicios pesados (SysMain, WSearch, DiagTrack, MapsBroker, etc.)",
        variable=var_services,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🌐 Optimizar Red (Nagle/Throttling), GPU dedicada y Plan de Energía",
        variable=var_net,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🖥️ Cerrar también Explorer/escritorio (avanzado; se reinicia al restaurar)",
        variable=var_explorer,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="⚡ Reservar núcleo 0 para Windows (solo CPUs con 8+ hilos)",
        variable=var_reserve_core,
    ).pack(anchor="w")

    # --- Botón principal ---
    actions = ttk.Frame(root, padding=(16, 8, 16, 4))
    actions.pack(fill="x")

    tk.Button(
        actions, text="⚡  CERRAR FONDO Y OPTIMIZAR JUEGO + RAM",
        bg="#00c853", fg="#000000",
        activebackground="#00e676", activeforeground="#000000",
        font=("Segoe UI", 13, "bold"),
        relief="flat", padx=16, pady=12,
        cursor="hand2",
        command=lambda: start_optimize(),
    ).pack(fill="x")

    sub_actions = ttk.Frame(root, padding=(16, 4, 16, 8))
    sub_actions.pack(fill="x")
    ttk.Button(sub_actions, text="🧹 Solo Limpiar RAM", command=lambda: thread_run(clean_ram_only)).pack(side="left", padx=(0, 6))
    ttk.Button(sub_actions, text="🔄 Restaurar servicios/plan", command=lambda: thread_run(do_restore)).pack(side="left", padx=6)
    ttk.Button(sub_actions, text="↩️ Revertir registro", command=lambda: thread_run(do_revert_reg)).pack(side="left", padx=6)

    # --- Log ---
    card_log = ttk.Frame(root, padding=(16, 0, 16, 12))
    card_log.pack(fill="both", expand=True)
    txt_log = scrolledtext.ScrolledText(
        card_log, bg="#0d0d0d", fg="#cfcfcf", font=("Consolas", 9),
        state="disabled", wrap="word", height=14, relief="flat"
    )
    txt_log.pack(fill="both", expand=True)

    def log(msg):
        txt_log.configure(state="normal")
        txt_log.insert("end", msg + "\n")
        txt_log.see("end")
        txt_log.configure(state="disabled")

    def ui_log(msg):
        root.after(0, log, msg)

    def thread_run(fn):
        threading.Thread(target=fn, daemon=True).start()

    def choose_manual():
        path = filedialog.askopenfilename(
            title="Seleccionar ejecutable del juego",
            filetypes=[("Ejecutables", "*.exe"), ("Todos", "*.*")],
        )
        if path:
            manual_exe["path"] = path
            log(f"[MANUAL] Ejecutable fijado: {path}")
            do_refresh_once()

    def reset_manual():
        manual_exe["path"] = None
        log("[AUTO] Volviendo a detección automática.")
        do_refresh_once()

    def pause_refresh():
        if refresh_job["id"]:
            try:
                root.after_cancel(refresh_job["id"])
            except Exception:
                pass
            refresh_job["id"] = None

    def apply_dynamic_affinity(target):
        if not var_reserve_core.get() or not target:
            return
        total_lp = psutil.cpu_count(logical=True) or 1
        if total_lp >= 8:
            aff = list(range(2, total_lp))
        elif total_lp >= 4:
            aff = list(range(1, total_lp))
        else:
            return
        try:
            psutil.Process(target["pid"]).cpu_affinity(aff)
            ui_log(f"[CPU] Afinidad aplicada al juego: LP {aff}")
        except Exception as e:
            ui_log(f"[AVISO] Afinidad: {e}")

    def do_optimize(target):
        if not is_admin():
            ui_log("ERROR: Se necesitan permisos de Administrador.")
            return

        state = load_json(STATE_FILE, {})
        backup = load_reg_backup()

        if var_net.get():
            optimize_registry_and_network(backup, True, ui_log)
            save_reg_backup(backup)
            optimize_gpu_and_power(target.get("exe") if target else None, state, True, ui_log)

        apply_dynamic_affinity(target)

        killed, blocked = close_background_total(
            target=target,
            state=state,
            apply=True,
            aggressive_kill=var_extreme.get(),
            kill_explorer=var_explorer.get(),
            allow_stop_services=var_services.get(),
            log_fn=ui_log,
        )

        if var_explorer.get():
            state["explorer_killed"] = True
            save_json(STATE_FILE, state)

        if var_ram.get():
            target_pid = target.get("pid") if target else None
            optimize_ram(target_pid, ui_log)

        ui_log(f"✅ Listo. Cerrados: {killed} | Bloqueados: {blocked}.")
        ui_log("Pulsa 'Restaurar servicios/plan' al terminar de jugar.")
        root.after(0, resume_refresh)

    def start_optimize():
        pause_refresh()
        target = last_detected["target"] or detect_active_target(manual_exe["path"])
        if not target:
            log("[AVISO] No se detectó juego/emulador activo. Se cerrará el fondo y se limpiará RAM igualmente.")
        else:
            log(f"[TARGET] {target['name']} ({target['kind']}) PID {target['pid']} | RAM {target['mem_mb']:.0f} MB")
        thread_run(lambda: do_optimize(target))

    def clean_ram_only():
        def worker():
            target = last_detected["target"]
            optimize_ram(target.get("pid") if target else None, ui_log)
            root.after(0, do_refresh_once)
        thread_run(worker)

    def do_restore():
        def worker():
            restore_all(ui_log)
            root.after(0, do_refresh_once)
        thread_run(worker)

    def do_revert_reg():
        thread_run(lambda: revert_registry(ui_log))

    def update_admin_label():
        if is_admin():
            lbl_admin.configure(text="Administrador ✅", foreground="#00e676")
        else:
            lbl_admin.configure(text="Sin permisos admin ❌", foreground="#ff5252")

    def do_refresh_once():
        pause_refresh()
        vm = psutil.virtual_memory()
        used_gb = vm.used / 1024**3
        total_gb = vm.total / 1024**3
        avail_gb = vm.available / 1024**3
        pct_used = vm.percent
        lbl_ram_txt.configure(text=f"RAM: {used_gb:.1f} GB / {total_gb:.1f} GB usados ({pct_used:.0f}%)")
        lbl_ram_free.configure(text=f"Disponible: {avail_gb:.1f} GB")
        bar_ram["value"] = pct_used

        target = detect_active_target(manual_exe["path"])
        last_detected["target"] = target

        if target:
            lbl_dot.configure(fg="#00e676")
            lbl_game_name.configure(text=f"{target['name']}")
            prio_txt = ""
            try:
                prio_val = psutil.Process(target["pid"]).nice()
                prio_txt = PRIORITY_CLASS_NAMES.get(prio_val, str(prio_val))
            except Exception:
                pass
            extra = f"Tipo: {target['kind']}  |  PID: {target['pid']}  |  RAM: {target['mem_mb']:.0f} MB"
            if prio_txt:
                extra += f"  |  Prioridad: {prio_txt}"
            if target.get("title"):
                extra += f"  |  {target['title'][:45]}"
            lbl_game_info.configure(text=extra)
        else:
            lbl_dot.configure(fg="#616161")
            lbl_game_name.configure(text="Ningún juego detectado")
            lbl_game_info.configure(text="Abre tu juego/emulador o pulsa 'Seleccionar .exe'.")

        update_admin_label()
        refresh_job["id"] = root.after(3000, do_refresh_once)

    def resume_refresh():
        pause_refresh()
        do_refresh_once()

    def load_hw_async():
        def worker():
            gpu = get_gpu_name()
            phys = psutil.cpu_count(logical=False) or 0
            logi = psutil.cpu_count(logical=True) or 0
            ram_gb = psutil.virtual_memory().total / 1024**3
            def update():
                lbl_hw.configure(text=f"CPU: {phys}C/{logi}T  |  RAM: {ram_gb:.1f} GB  |  GPU: {gpu}")
            root.after(0, update)
        threading.Thread(target=worker, daemon=True).start()

    log("Bienvenido v7.0 Universal.")
    log("Detecta automáticamente juegos nativos de PC y emuladores (GameLoop, MuMu, BlueStacks, LDPlayer).")
    log("En Modo Cierre Total se cierran todas las apps de fondo fuera de System32 y se conserva el juego + anti-cheat + lanzadores necesarios.")
    log("Si usas 360 Total Security, añade esta carpeta a exclusiones o desactiva su autoprotección.")
    load_hw_async()
    do_refresh_once()
    root.mainloop()


if __name__ == "__main__":
    launch_gui()