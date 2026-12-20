r"""
PC Game & RAM Optimizer v8.0 — Universal (Monitor de juego activo + Cierre Total real)
Guarda como: game_ram_optimizer_gui.py

Compilar:
  & ".\.venv\Scripts\python.exe" -m PyInstaller --onefile --uac-admin --windowed --name PC_Game_RAM_Optimizer_v8 game_ram_optimizer_gui.py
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
# Normalización de nombres
# ---------------------------------------------------------------------------
def norm_text(s: str) -> str:
    return re.sub(r"[\s_.-]+", "", (s or "").lower())


# ---------------------------------------------------------------------------
# Familias de emuladores (frontends + VMs reales)
# ---------------------------------------------------------------------------
EMULATOR_FAMILIES = {
    "GameLoop / CODM": {
        "frontend": [norm_text(x) for x in ["gameloop.exe", "gamelooplauncher.exe", "gameloopemulator.exe"]],
        "vm": [norm_text(x) for x in ["glaxbox", "gameloopemulator", "aow_exe", "hd-player"]],
        "helpers": [norm_text(x) for x in ["gameloopdldsvr.exe", "gameloopassistant.exe", "gameloopvfs.exe", "gameloopservice.exe"]],
        "path_hints": ["gameloop", "tencent"],
    },
    "MuMu Player": {
        "frontend": [norm_text(x) for x in ["mumuplayer.exe", "mumuplayerremotebackend.exe", "mumunxmain.exe", "mumulauncher.exe"]],
        "vm": [norm_text(x) for x in ["mumuandroiddevice", "mumuvmheadless", "mumunxdevice", "mumu vm headless"]],
        "helpers": [norm_text(x) for x in ["mumuassist.exe", "mumuplayerremotebackend.exe"]],
        "path_hints": ["mumu", "netease"],
    },
    "BlueStacks": {
        "frontend": [norm_text(x) for x in ["bluestacks.exe", "bstk.exe", "bluestacksfrontend.exe"]],
        "vm": [norm_text(x) for x in ["hd-player.exe", "bstksvc.exe", "bluestacksnetworking"]],
        "helpers": [norm_text(x) for x in ["bstknotification.exe", "bluestacksnetworking.exe"]],
        "path_hints": ["bluestacks", "bstk"],
    },
    "LDPlayer": {
        "frontend": [norm_text(x) for x in ["dnplayer.exe", "ldconsole.exe", "ldmultiplayer.exe"]],
        "vm": [norm_text(x) for x in ["dnplayer.exe", "ldvboxheadless.exe", "ld9boxheadless.exe"]],
        "helpers": [norm_text(x) for x in ["ldconsole.exe", "ldmultiplayer.exe", "dnplayer.exe"]],
        "path_hints": ["ldplayer", "leidian", "dnplayer"],
    },
}

# Procesos críticos de Windows (exactos, normalizados)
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

# Drivers / audio / GPU / input / seguridad base (normalizados)
DRIVER_EXACT_RAW = [
    "amdrsserv.exe", "radeonsoftware.exe", "atiesrxx.exe", "ati2evxx.exe",
    "amdow.exe", "amdexternal events client module.exe",
    "rtkauduservice64.exe", "rtkbtmaniconnect.exe", "realtek",
    "nvcontainer.exe", "nvdisplay.container.exe", "nvidia",
    "igfx", "intelcp", "amdkmdag",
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

# Procesos de sistema que SÍ se deben cerrar (Búsqueda/Widgets/GameBar)
KILL_SYSTEM_BG_NORM = [
    norm_text(x) for x in [
        "searchhost.exe", "searchapp.exe", "searchprotocolhost.exe",
        "searchfilterhost.exe", "widgets.exe", "widgetservice.exe",
        "widgetsapp.exe", "gamebar.exe", "xboxgamebarwidgets.exe",
        "gamebarftserver.exe", "yourphone.exe", "phoneexperiencehost.exe",
        "cortana.exe", "peopleexperiencehost.exe",
    ]
]

# Apps de usuario/fondo que siempre se intentan cerrar
KILL_APP_NORM = [
    norm_text(x) for x in [
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
        "vivaldi.exe", "msedgewebview2.exe", "webview2",
        "code.exe", "devenv.exe", "pycharm", "idea64", "webstorm",
        "figma agent", "node.exe", "java.exe", "npm", "git",
        "teams.exe", "ms-teams.exe", "discord.exe", "telegram.exe",
        "whatsapp.exe", "slack.exe", "zoom.exe", "skype.exe",
        "spotify.exe", "spotify widget", "vlc.exe", "obs64.exe", "obs32.exe",
        "epicgameslauncher", "epicwebhelper", "steam.exe", "steamwebhelper",
        "riotclient", "battle.net", "galaxyclient", "origin.exe",
        "eadesktop", "eabackgroundservice", "ubisoftconnect", "upc.exe",
        "xbox.exe", "xboxpcapp", "gamingservices", "xboxapp",
        "utorrent", "utweb", "qbittorrent", "bittorrent",
        "sqlservr.exe", "sqltelemetry", "sql server telemetry",
        "mysqld.exe", "httpd.exe", "apache",
        "docker.exe", "dockerd.exe", "com.docker.backend", "vpnkit",
        "onedrive.exe", "microsoft onedrive sync", "filecoauth.exe",
        "dropbox.exe", "googledrivefs",
        "msiafterburner", "rtss", "rivatuner",
        "googleupdate", "googleupdater", "edgeupdate", "microsoftedgeupdate",
        "360tray.exe", "360sd.exe", "360rp.exe", "zhudongfangyu.exe",
        "qhactive", "qhsafetray",
        "mumuplayerremotebackend", "gameloopdldsvr.exe",
        "gameloopassistant.exe", "gameloopvfs.exe", "gameloopservice.exe",
        "mumuplayer.exe", "gameloop.exe",
    ]
]

# Apps que no deben considerarse "juego" en primer plano
NON_GAME_FOREGROUND_NORM = [
    norm_text(x) for x in [
        "explorer.exe", "taskmgr.exe", "systemsettings.exe", "calculatorapp.exe",
        "notepad.exe", "snippingtool.exe", "searchhost.exe",
        "startmenuexperiencehost.exe", "shellexperiencehost.exe",
        "applicationframehost.exe", "textinputhost.exe",
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
        "vivaldi.exe", "msedgewebview2.exe",
        "code.exe", "devenv.exe", "pycharm", "idea64", "webstorm",
        "powershell.exe", "pwsh.exe", "windowsterminal.exe", "cmd.exe", "conhost.exe",
        "teams.exe", "ms-teams.exe", "discord.exe", "telegram.exe",
        "whatsapp.exe", "slack.exe", "zoom.exe", "skype.exe",
        "spotify.exe", "vlc.exe", "obs64.exe", "obs32.exe",
        "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe",
        "epicwebhelper.exe", "riotclient.exe", "riotclientux.exe",
        "battle.net.exe", "galaxyclient.exe", "origin.exe", "eadesktop.exe",
        "ubisoftconnect.exe", "upc.exe", "xbox.exe", "xboxpcapp.exe",
        "msiafterburner.exe", "rtss.exe", "regedit.exe", "mmc.exe", "control.exe",
        "pcgameramoptimizer", "python.exe", "pythonw.exe",
    ]
]

# Lanzadores que sí deben protegerse si el juego objetivo depende de ellos
LAUNCHER_PROTECT_RULES = [
    (["steamapps", "\\steam\\"], ["steam.exe", "steamwebhelper.exe", "gameoverlayui.exe"]),
    (["epic games"], ["epicgameslauncher.exe", "epicwebhelper.exe"]),
    (["riot games"], ["riotclientservices.exe", "riotclientux.exe"]),
    (["ea games", "origin games"], ["origin.exe", "eadesktop.exe", "eabackgroundservice.exe"]),
    (["ubisoft"], ["ubisoftconnect.exe", "upc.exe"]),
    (["gog galaxy"], ["galaxyclient.exe"]),
    (["xboxgames"], ["xbox.exe", "gamingservices.exe", "gameinputsvc.exe", "gameinput host service.exe"]),
    (["battlenet", "blizzard"], ["battle.net.exe", "agent.exe"]),
]

SERVICES_TO_STOP = ["SysMain", "WSearch", "DiagTrack", "MapsBroker", "RetailDemo", "Fax"]
HIGH_PERF_ALIAS = "SCHEME_MIN"
CREATE_NO_WINDOW = 0x08000000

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


def run_cmd(cmd: str, timeout=5):
    try:
        return subprocess.run(
            cmd, shell=True, capture_output=True, text=True,
            creationflags=CREATE_NO_WINDOW, timeout=timeout
        )
    except Exception as e:
        class R: returncode = 1; stdout = ""; stderr = str(e)
        return R()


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


def pid_alive(pid: int) -> bool:
    try:
        return psutil.pid_exists(pid)
    except Exception:
        return False


def get_self_family_pids() -> set[int]:
    pids = {os.getpid()}
    try:
        me = psutil.Process(os.getpid())
        for pp in me.parents():
            pids.add(pp.pid)
        for cc in me.children(recursive=True):
            pids.add(cc.pid)
    except Exception:
        pass
    return pids


def is_self_name(name: str) -> bool:
    n = norm_text(name)
    return n.startswith("pcgameramoptimizer") or n in ("python.exe", "pythonw.exe")


def is_self_window_pid(pid: int) -> bool:
    try:
        p = psutil.Process(pid)
        return is_self_name(p.name())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Hardware info (cualquier PC)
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
# Ventanas / proceso en primer plano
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


def get_foreground_details():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None, "", "", ""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    length = user32.GetWindowTextLengthW(hwnd)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
    pid_val = pid.value if pid.value else None
    if not pid_val:
        return None, "", "", title
    try:
        p = psutil.Process(pid_val)
        return pid_val, p.name(), p.exe(), title
    except Exception:
        return pid_val, "", "", title


# ---------------------------------------------------------------------------
# Resolución de objetivo (juego/emulador)
# ---------------------------------------------------------------------------
def build_target(pid, name, exe, kind, title="", cpu=0.0, mem_mb=0.0):
    return {
        "pid": pid, "name": name, "exe": exe or "", "kind": kind,
        "title": title or "", "cpu": cpu, "mem_mb": mem_mb,
    }


def find_best_emulator_vm(family_name: str):
    fam = EMULATOR_FAMILIES.get(family_name)
    if not fam:
        return None
    candidates = []
    for p in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
        try:
            pid = p.info["pid"]
            name = p.info["name"] or ""
            exe = p.info["exe"] or ""
            n_name = norm_text(name)
            # ¿Coincide con VM o frontend/helper de esta familia?
            if not (matches(name, fam["vm"]) or matches(name, fam["frontend"])):
                continue
            # Si es un backend/helper y no es la VM principal, ignorar si hay VM
            mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
            cpu = p.info["cpu_percent"] or 0.0
            if mem < 50 and cpu < 2:
                continue
            score = mem + cpu * 20.0
            # Bonus si el exe está en la carpeta de la familia
            low_exe = exe.lower()
            if any(h in low_exe for h in fam["path_hints"]):
                score += 100.0
            # Bonus si coincide con VM real
            if matches(name, fam["vm"]):
                score += 80.0
            candidates.append((score, pid, name, exe, cpu, mem))
        except Exception:
            continue
    if not candidates:
        return None
    candidates.sort(reverse=True)
    _, pid, name, exe, cpu, mem = candidates[0]
    return build_target(pid, name, exe, f"Emulador ({family_name})", "", cpu, mem)


def resolve_target_from_foreground(pid, name, exe, title):
    if not pid or not name:
        return None
    n_name = norm_text(name)

    # 1. ¿Emulador frontend o VM?
    for fam_name, fam in EMULATOR_FAMILIES.items():
        if any(p in n_name for p in fam["frontend"]) or any(p in n_name for p in fam["vm"]):
            vm = find_best_emulator_vm(fam_name)
            if vm:
                return vm
            mem = 0.0
            try:
                mem = psutil.Process(pid).memory_info().rss / 1024**2
            except Exception:
                pass
            return build_target(pid, name, exe, f"Emulador ({fam_name} - Frontend)", title, 0.0, mem)

    # 2. ¿Juego nativo?
    if any(ng in n_name for ng in NON_GAME_FOREGROUND_NORM):
        return None
    if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
        return None

    # Cualquier otra ventana en primer plano con título se considera juego nativo
    mem = 0.0
    try:
        mem = psutil.Process(pid).memory_info().rss / 1024**2
    except Exception:
        pass
    return build_target(pid, name, exe, "Juego nativo", title, 0.0, mem)


def fallback_scan_game():
    """
    Cuando no hay juego en primer plano reciente:
      1. Busca ventanas grandes visibles no minimizadas de juegos nativos.
      2. Busca juegos nativos con CPU/RAM alta y pistas de ruta.
      3. Solo si no hay juego nativo, busca emulador activo (VM con CPU/RAM).
    """
    my_pid = os.getpid()
    windows = enum_visible_windows()
    win_by_pid = {}
    for w in windows:
        if w["minimized"] or not w["large"]:
            continue
        prev = win_by_pid.get(w["pid"])
        if prev is None or len(w["title"]) > len(prev["title"]):
            win_by_pid[w["pid"]] = w

    game_path_hints = [
        "steamapps", "epic games", "riot games", "gog galaxy", "ubisoft",
        "ea games", "origin games", "xboxgames", "minecraft", "roblox",
        "battlenet", "blizzard", "call of duty", "valorant", "fortnite",
        "apex", "cs2", "counter-strike", "dota", "league of legends",
        "gta", "cyberpunk", "witcher", "elden ring", "rockstar",
        "bethesda", "hoyoverse", "mihoyo", "genshin", "wuthering",
        "\\games\\", "\\game\\",
    ]
    game_exe_hints = [
        "shipping", "win64", "win32", "dx11", "dx12", "vulkan",
        "game.exe", "gameclient", "client-win64", "unityplayer",
    ]

    native = []
    emus = []

    for p in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
        try:
            pid = p.info["pid"]
            if pid == my_pid:
                continue
            name = p.info["name"] or ""
            exe = p.info["exe"] or ""
            n_name = norm_text(name)
            low_exe = exe.lower()
            low_name = name.lower()
            mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
            cpu = p.info["cpu_percent"] or 0.0

            if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
                continue
            if any(ng in n_name for ng in NON_GAME_FOREGROUND_NORM):
                continue

            # Emulador
            emu_fam = None
            for fam_name, fam in EMULATOR_FAMILIES.items():
                if matches(name, fam["vm"]):
                    emu_fam = fam_name
                    break
            if emu_fam:
                if mem >= 100 or cpu > 3:
                    score = mem + cpu * 20.0
                    if any(h in low_exe for h in EMULATOR_FAMILIES[emu_fam]["path_hints"]):
                        score += 50
                    emus.append((score, pid, name, exe, cpu, mem, emu_fam))
                continue

            # Juego nativo
            w = win_by_pid.get(pid)
            score = 0.0
            if w:
                score += 60  # ventana grande visible
                if w["title"]:
                    score += 5
            if any(h in low_exe for h in game_path_hints):
                score += 50
            if any(h in low_name for h in game_exe_hints):
                score += 30
            if mem > 300:
                score += 10
            if mem > 1000:
                score += 20
            if cpu > 3:
                score += 10
            if cpu > 10:
                score += 20
            if score >= 60 or (w and mem > 100):
                native.append((score, pid, name, exe, cpu, mem))
        except Exception:
            continue

    if native:
        native.sort(reverse=True)
        _, pid, name, exe, cpu, mem = native[0]
        return build_target(pid, name, exe, "Juego nativo", "", cpu, mem)
    if emus:
        emus.sort(reverse=True)
        _, pid, name, exe, cpu, mem, fam = emus[0]
        return build_target(pid, name, exe, f"Emulador ({fam})", "", cpu, mem)
    return None


def find_target_by_manual_exe(manual_exe: str):
    if not manual_exe or not os.path.exists(manual_exe):
        return None
    base = os.path.basename(manual_exe).lower()
    for p in psutil.process_iter(["pid", "name", "exe", "memory_info", "cpu_percent"]):
        try:
            if (p.info["exe"] or "").lower() == manual_exe.lower() or (p.info["name"] or "").lower() == base:
                mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
                return build_target(
                    p.info["pid"], p.info["name"], p.info["exe"],
                    "Manual", "", p.info["cpu_percent"] or 0.0, mem
                )
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Monitor en segundo plano (recuerda el último juego activo)
# ---------------------------------------------------------------------------
class GameMonitor(threading.Thread):
    def __init__(self, manual_ref, target_ref, lock, stop_event, log_fn=None):
        super().__init__(daemon=True)
        self.manual_ref = manual_ref
        self.target_ref = target_ref
        self.lock = lock
        self.stop_event = stop_event
        self.log_fn = log_fn or (lambda m: None)
        self.last_scan_time = 0.0
        self.last_target_pid = None

    def update_target(self, t, reason):
        with self.lock:
            old = self.target_ref.get("target")
            self.target_ref["target"] = t
            if t and (old is None or old.get("pid") != t.get("pid")):
                self.log_fn(f"[MONITOR] Objetivo activo ({reason}): {t['name']} [{t['pid']}] ({t['kind']})")

    def run(self):
        # Primar cpu_percent
        for p in psutil.process_iter(["pid"]):
            try:
                p.cpu_percent(None)
            except Exception:
                pass

        while not self.stop_event.is_set():
            try:
                # 1. Manual tiene prioridad
                manual = self.manual_ref.get("path")
                if manual:
                    t = find_target_by_manual_exe(manual)
                    if t:
                        self.update_target(t, "manual")
                        time.sleep(0.8)
                        continue

                # 2. Ventana en primer plano
                fg_pid, fg_name, fg_exe, fg_title = get_foreground_details()
                now = time.time()

                if fg_pid and is_self_window_pid(fg_pid):
                    # Estamos en nuestra propia app: NO sobreescribir el último juego activo
                    pass
                elif fg_pid and fg_name:
                    n_fg = norm_text(fg_name)
                    # Si es explorer/taskmgr/navegador/IDE/etc., no sobreescribir si el último juego sigue vivo
                    if any(ng in n_fg for ng in NON_GAME_FOREGROUND_NORM) and not any(
                        p in n_fg for fam in EMULATOR_FAMILIES.values() for p in fam["frontend"] + fam["vm"]
                    ):
                        with self.lock:
                            cur = self.target_ref.get("target")
                        if cur and pid_alive(cur["pid"]):
                            pass  # mantener último juego
                        else:
                            # Escaneo fallback periódico
                            if now - self.last_scan_time > 2.0:
                                self.last_scan_time = now
                                t = fallback_scan_game()
                                if t:
                                    self.update_target(t, "fallback")
                    else:
                        t = resolve_target_from_foreground(fg_pid, fg_name, fg_exe, fg_title)
                        if t:
                            self.update_target(t, "primer plano")
                        elif now - self.last_scan_time > 2.0:
                            self.last_scan_time = now
                            t = fallback_scan_game()
                            if t:
                                self.update_target(t, "fallback")
                else:
                    with self.lock:
                        cur = self.target_ref.get("target")
                    if cur and not pid_alive(cur["pid"]):
                        self.update_target(None, "juego cerrado")
                    if now - self.last_scan_time > 2.0:
                        self.last_scan_time = now
                        t = fallback_scan_game()
                        if t:
                            self.update_target(t, "fallback")

                # 3. Si el último objetivo murió, limpiar
                with self.lock:
                    cur = self.target_ref.get("target")
                if cur and not pid_alive(cur["pid"]):
                    self.update_target(None, "juego cerrado")

            except Exception:
                pass
            time.sleep(0.6)


# ---------------------------------------------------------------------------
# Privilegios / RAM / servicios / registro / GPU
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
    st_hex = [hex(s & 0xFFFFFFFF) for s in statuses]
    if ok:
        log_fn(f"[RAM] Standby/Modified/WorkingSets purgados OK (status={st_hex})")
    else:
        log_fn(f"[RAM] Purga devolvió status={st_hex} (si falla, 360/antivirus o política bloquea la API)")

    try:
        enable_privilege("SeIncreaseQuotaPrivilege")
        kernel32.SetSystemFileCacheSize(ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0)
    except Exception:
        pass

    trimmed = 0
    self_pids = get_self_family_pids()
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            n_name = norm_text(name)
            if pid in self_pids or pid == target_pid:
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

    time.sleep(0.25)
    vm_after = psutil.virtual_memory()
    after_mb = vm_after.available / 1024**2
    freed = max(0, after_mb - before_mb)
    log_fn(
        f"[RAM] Working sets recortados: {trimmed} | Después: {vm_after.percent:.0f}% usado | "
        f"Disponible: {after_mb:.0f} MB (Liberados: {freed:.0f} MB)"
    )
    return int(freed)


def stop_heavy_services(state: dict, log_fn=print):
    stopped = state.setdefault("stopped_services", [])
    for svc_name in SERVICES_TO_STOP:
        try:
            res_q = run_cmd(f"sc query {svc_name}")
            if "RUNNING" not in res_q.stdout.upper():
                continue
            run_cmd(f"sc stop {svc_name}", timeout=4)
            time.sleep(0.15)
            res_q2 = run_cmd(f"sc query {svc_name}")
            if "RUNNING" not in res_q2.stdout.upper() or svc_name not in stopped:
                if svc_name not in stopped:
                    stopped.append(svc_name)
                log_fn(f"[SERVICIO] Detenido temporalmente: {svc_name}")
        except Exception:
            continue


def start_heavy_services(state: dict, log_fn=print):
    for svc_name in list(state.get("stopped_services", [])):
        try:
            run_cmd(f"sc start {svc_name}", timeout=4)
            log_fn(f"[SERVICIO] Reiniciado: {svc_name}")
        except Exception:
            continue
    state["stopped_services"] = []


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
    log_fn("[REG] Red (Nagle/Throttling) + Memoria/Prioridad CPU...")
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
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, mem_key, "DisablePagingExecutive", 1 if total_ram_gb >= 8 else 0, backup, apply)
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


def optimize_gpu_and_power(target, state, apply, log_fn=print):
    log_fn("[GPU/ENERGÍA] Plan Alto rendimiento + Game DVR off + GPU dedicada...")
    current_plan = get_active_power_plan()
    if "original_power_plan" not in state and current_plan:
        state["original_power_plan"] = current_plan

    exes = set()
    if target and target.get("exe"):
        exes.add(target["exe"])
    # Añadir exes de la familia del emulador objetivo o de emuladores activos
    for p in psutil.process_iter(["name", "exe"]):
        try:
            name = p.info["name"] or ""
            exe = p.info["exe"] or ""
            if not exe:
                continue
            if target and target.get("kind", "").startswith("Emulador"):
                fam_name = target["kind"].replace("Emulador (", "").replace(")", "").split(" - ")[0]
                fam = EMULATOR_FAMILIES.get(fam_name)
                if fam and (matches(name, fam["vm"]) or matches(name, fam["frontend"]) or matches(name, fam["helpers"])):
                    exes.add(exe)
            elif target and target.get("kind") == "Juego nativo":
                pass
        except Exception:
            continue

    if apply:
        res = run_cmd(f"powercfg /setactive {HIGH_PERF_ALIAS}")
        if res.returncode != 0:
            run_cmd("powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c")
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", 0, {}, True)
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
# Protección y cierre real
# ---------------------------------------------------------------------------
def is_windows_core_dir(exe: str) -> bool:
    low = (exe or "").lower()
    return (
        "\\windows\\system32\\" in low
        or "\\windows\\syswow64\\" in low
        or "\\windows\\systemapps\\" in low
        or "\\windows\\winsxs\\" in low
    )


def build_protection(target):
    keep_pids = set()
    keep_dirs = set()
    keep_patterns = []
    launcher_patterns = []

    if not target:
        return keep_pids, keep_dirs, keep_patterns, launcher_patterns

    # 1. PID objetivo + descendientes
    try:
        p = psutil.Process(target["pid"])
        keep_pids.add(p.pid)
        for c in p.children(recursive=True):
            keep_pids.add(c.pid)
    except Exception:
        pass

    exe = target.get("exe") or ""
    low_exe = exe.lower()

    # 2. Carpeta exacta del juego/emulador
    if exe:
        try:
            exe_path = Path(exe).resolve()
            parent = exe_path.parent
            keep_dirs.add(str(parent).lower())
            # Si es emulador, proteger toda la carpeta de instalación de la familia
            if target.get("kind", "").startswith("Emulador"):
                fam_name = target["kind"].replace("Emulador (", "").replace(")", "").split(" - ")[0]
                fam = EMULATOR_FAMILIES.get(fam_name)
                if fam:
                    # subir hasta carpeta con path_hints
                    cur = parent
                    for _ in range(4):
                        s = str(cur).lower()
                        if any(h in s for h in fam["path_hints"]):
                            keep_dirs.add(s)
                            break
                        if cur.parent == cur:
                            break
                        cur = cur.parent
                    keep_dirs.add(str(parent).lower())
        except Exception:
            pass

    # 3. Patrones del objetivo
    if target.get("kind", "").startswith("Emulador"):
        fam_name = target["kind"].replace("Emulador (", "").replace(")", "").split(" - ")[0]
        fam = EMULATOR_FAMILIES.get(fam_name)
        if fam:
            keep_patterns.extend(fam["vm"])
            keep_patterns.extend(fam["frontend"])
            keep_patterns.extend(fam["helpers"])
    else:
        base = os.path.basename(exe or target.get("name") or "").lower()
        if base:
            keep_patterns.append(norm_text(base))

    # 4. Lanzadores necesarios según ruta del juego
    for path_hints, proc_names in LAUNCHER_PROTECT_RULES:
        if any(h in low_exe for h in path_hints):
            launcher_patterns.extend([norm_text(x) for x in proc_names])

    return keep_pids, keep_dirs, keep_patterns, launcher_patterns


def is_protected_process(pid, name, exe, target, keep_pids, keep_dirs, keep_patterns, launcher_patterns, kill_explorer, self_pids):
    if pid in self_pids:
        return True, "self"
    if is_self_name(name):
        return True, "self_name"

    n_name = norm_text(name)
    low_exe = (exe or "").lower()

    # Objetivo y árbol
    if pid in keep_pids:
        return True, "target_pid"
    if keep_patterns and matches(name, keep_patterns):
        return True, "target_pattern"
    if exe and any(low_exe.startswith(d) for d in keep_dirs):
        return True, "target_dir"

    # Lanzadores necesarios
    if launcher_patterns and matches(name, launcher_patterns):
        return True, "launcher"

    # Núcleo / drivers / anti-cheat / seguridad
    if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
        return True, "core_or_driver"

    # Explorer
    if n_name == norm_text("explorer.exe"):
        if kill_explorer:
            return False, "explorer_kill_requested"
        return True, "explorer"

    # 360 y seguridad de terceros: NO proteger por nombre para intentar cerrarlos, pero si bloquean se registrará
    # Procesos dentro de Windows System32/SystemApps: proteger salvo lista explícita
    if is_windows_core_dir(exe):
        if matches(name, KILL_SYSTEM_BG_NORM):
            return False, "system_bg_kill"
        return True, "windows_core"

    # Si no hay exe (acceso denegado) y es un nombre crítico desconocido, proteger
    if not exe:
        if n_name in CORE_EXACT or n_name in DRIVER_EXACT or matches(name, ANTICHEAT_NORM):
            return True, "unknown_core"
        # Si es un nombre conocido de app de fondo, permitir matar
        if matches(name, KILL_APP_NORM) or matches(name, KILL_SYSTEM_BG_NORM):
            return False, "known_bg"
        # Desconocido con exe None: mejor no matar para no tumbar Windows
        return True, "unknown_noexe"

    return False, ""


def kill_process_hard(pid: int, name: str, log_fn=print):
    """Intenta cerrar un proceso. Devuelve (killed_ok, blocked)."""
    # 1. psutil kill directo
    try:
        p = psutil.Process(pid)
        p.kill()
        time.sleep(0.03)
        if not p.is_running():
            log_fn(f"[CERRADO] [{pid}] {name}")
            return True, False
    except psutil.NoSuchProcess:
        return True, False
    except psutil.AccessDenied:
        pass
    except Exception:
        pass

    # 2. taskkill /F /T /PID
    res = run_cmd(f'taskkill /F /T /PID {pid}')
    time.sleep(0.05)
    if not pid_alive(pid) or res.returncode == 0:
        log_fn(f"[CERRADO taskkill] [{pid}] {name}")
        return True, False

    # 3. taskkill por imagen (solo si no es core/protegido)
    if name and not is_self_name(name):
        res2 = run_cmd(f'taskkill /F /T /IM "{name}"')
        time.sleep(0.05)
        if not pid_alive(pid) or res2.returncode == 0:
            log_fn(f"[CERRADO taskkill/IM] [{pid}] {name}")
            return True, False

    # 4. Suspender + vaciar working set
    try:
        p = psutil.Process(pid)
        p.suspend()
        trim_process_working_set(pid)
        log_fn(f"[SUSPENDIDO*] [{pid}] {name} (no se pudo cerrar; RAM recortada)")
        return True, False
    except Exception:
        pass

    log_fn(f"[BLOQUEADO] [{pid}] {name} (autoprotección/antivirus o permisos)")
    return False, True


def close_background_total(target, state, apply, aggressive, kill_explorer, allow_stop_services, log_fn=print):
    log_fn("[PROCESOS] Iniciando cierre total de fondo...")

    # 1. Detener servicios pesados primero para que no recrezcan
    if apply and allow_stop_services:
        stop_heavy_services(state, log_fn)

    # 2. Priorizar objetivo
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
                log_fn(f"[OBJETIVO] [{target['pid']}] {target['name']} -> HIGH ✅")
            else:
                log_fn(f"-> Objetivo [{target['pid']}] {target['name']} -> HIGH")
        except Exception as e:
            log_fn(f"[AVISO] Objetivo: {e}")

    keep_pids, keep_dirs, keep_patterns, launcher_patterns = build_protection(target)
    self_pids = get_self_family_pids()

    total_killed = 0
    total_blocked = 0
    total_kept = 0
    suspended_for_state = state.setdefault("suspended", [])

    if apply:
        for pass_num in range(1, 4):
            to_kill = []
            kept_this_pass = 0

            for proc in psutil.process_iter(["pid", "name", "exe"]):
                try:
                    pid = proc.info["pid"]
                    name = proc.info["name"] or ""
                    exe = proc.info["exe"] or ""

                    if pid in self_pids or is_self_name(name):
                        kept_this_pass += 1
                        continue

                    protected, reason = is_protected_process(
                        pid, name, exe, target,
                        keep_pids, keep_dirs, keep_patterns, launcher_patterns,
                        kill_explorer, self_pids
                    )
                    if protected:
                        kept_this_pass += 1
                        continue

                    # Modo no agresivo: solo cerrar lista conocida
                    if not aggressive:
                        if not matches(name, KILL_APP_NORM) and not matches(name, KILL_SYSTEM_BG_NORM):
                            kept_this_pass += 1
                            continue

                    to_kill.append((pid, name))
                except Exception:
                    continue

            total_kept = kept_this_pass
            if not to_kill:
                break

            log_fn(f"[PASADA {pass_num}] Procesos a cerrar: {len(to_kill)}")
            for pid, name in to_kill:
                if not pid_alive(pid):
                    continue
                ok, blocked = kill_process_hard(pid, name, log_fn)
                if ok:
                    total_killed += 1
                    # Si quedó suspendido, guardar en estado para restaurar
                    try:
                        p = psutil.Process(pid)
                        if p.status() == psutil.STATUS_STOPPED:
                            suspended_for_state.append({"pid": pid, "name": name})
                    except Exception:
                        pass
                elif blocked:
                    total_blocked += 1

            time.sleep(0.25)
    else:
        # Simulación
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                pid = proc.info["pid"]
                name = proc.info["name"] or ""
                exe = proc.info["exe"] or ""
                if pid in self_pids or is_self_name(name):
                    continue
                protected, _ = is_protected_process(
                    pid, name, exe, target,
                    keep_pids, keep_dirs, keep_patterns, launcher_patterns,
                    kill_explorer, self_pids
                )
                if protected:
                    continue
                if not aggressive:
                    if not matches(name, KILL_APP_NORM) and not matches(name, KILL_SYSTEM_BG_NORM):
                        continue
                log_fn(f"-> Se cerraría [{pid}] {name}")
            except Exception:
                continue

    if apply:
        save_json(STATE_FILE, state)

    log_fn(f"[OK] Cerrados: {total_killed} | Bloqueados: {total_blocked} | Protegidos/Sistema: {total_kept}")
    if total_blocked > 0:
        log_fn("⚠️ Si hay bloqueados, es casi seguro 360 Total Security u otro antivirus.")
        log_fn("   Añade esta carpeta a exclusiones de 360 o desactiva temporalmente su autoprotección.")
    return total_killed, total_blocked


def restore_all(log_fn=print):
    state = load_json(STATE_FILE, {})
    if not state:
        log_fn("No hay estado guardado para restaurar.")
        return
    log_fn("[RESTORE] Restaurando servicios, plan de energía y procesos suspendidos...")
    start_heavy_services(state, log_fn)

    resumed = 0
    for item in state.get("suspended", []):
        try:
            p = psutil.Process(item["pid"])
            if p.name().lower() == item["name"].lower() and p.status() == psutil.STATUS_STOPPED:
                p.resume()
                resumed += 1
        except Exception:
            continue

    if state.get("original_power_plan"):
        run_cmd(f"powercfg /setactive {state['original_power_plan']}")
        log_fn("[OK] Plan de energía restaurado.")

    if state.get("explorer_killed"):
        try:
            subprocess.Popen("explorer.exe", shell=True)
            log_fn("[OK] Explorer reiniciado.")
        except Exception:
            pass

    try:
        STATE_FILE.unlink()
    except Exception:
        pass
    log_fn(f"Restaurado. Suspendidos reanudados: {resumed}. Las apps cerradas deben abrirse de nuevo.")


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def launch_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, scrolledtext

    root = tk.Tk()
    root.title("PC Game & RAM Optimizer v8.0 — Universal")
    root.geometry("900x760")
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

    manual_ref = {"path": None}
    target_ref = {"target": None}
    lock = threading.Lock()
    stop_event = threading.Event()
    refresh_job = {"id": None}

    # Primer pase para cpu_percent
    for _p in psutil.process_iter(["pid"]):
        try:
            _p.cpu_percent(None)
        except Exception:
            pass

    header = ttk.Frame(root, padding=(16, 12, 16, 4))
    header.pack(fill="x")
    ttk.Label(header, text="PC Game & RAM Optimizer v8.0 — Universal", style="Title.TLabel").pack(side="left")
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

    lbl_game_name = ttk.Label(col_g, text="Detectando juego en ejecución...", style="Game.TLabel")
    lbl_game_name.pack(anchor="w")
    lbl_game_info = ttk.Label(col_g, text="Abre tu juego nativo o emulador; el monitor lo recordará aunque hagas clic aquí.", style="Sub.TLabel")
    lbl_game_info.pack(anchor="w", pady=(2, 0))

    def choose_manual():
        path = filedialog.askopenfilename(
            title="Seleccionar ejecutable del juego",
            filetypes=[("Ejecutables", "*.exe"), ("Todos", "*.*")],
        )
        if path:
            manual_ref["path"] = path
            log(f"[MANUAL] Ejecutable fijado: {path}")

    def reset_manual():
        manual_ref["path"] = None
        log("[AUTO] Volviendo a detección automática por monitor.")

    ttk.Button(row_g, text="Seleccionar .exe", command=choose_manual).pack(side="right", padx=(6, 0))
    ttk.Button(row_g, text="Auto", command=reset_manual).pack(side="right")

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
        text="🔥 Modo Cierre Total: cerrar TODOS los procesos de fondo no esenciales (Chrome, Edge, VS Code, Teams, Epic, uTorrent, MySQL, SQL, MuMu/GameLoop inactivo, WebView2, Widgets, OneDrive, etc.)",
        variable=var_extreme,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🧹 Optimizar RAM real (purgar Standby/Modified/WorkingSets + vaciar caché de archivos)",
        variable=var_ram,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="⚙️ Detener servicios pesados (SysMain, WSearch, DiagTrack, MapsBroker, RetailDemo, Fax)",
        variable=var_services,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🌐 Optimizar Red (Nagle/Throttling), GPU dedicada y Plan de Energía",
        variable=var_net,
    ).pack(anchor="w")
    ttk.Checkbutton(
        card_opts,
        text="🖥️ Cerrar también Explorer/escritorio (libera ~150MB extra; se reinicia al restaurar)",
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
            optimize_gpu_and_power(target, state, True, ui_log)

        apply_dynamic_affinity(target)

        killed, blocked = close_background_total(
            target=target,
            state=state,
            apply=True,
            aggressive=var_extreme.get(),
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
            # Segunda purga tras cerrar procesos
            optimize_ram(target_pid, ui_log)

        ui_log(f"✅ Terminado. Cerrados: {killed} | Bloqueados: {blocked}.")
        ui_log("Pulsa 'Restaurar servicios/plan' al acabar de jugar.")
        root.after(0, refresh_ui_once)

    def start_optimize():
        pause_refresh()
        with lock:
            target = target_ref.get("target")
        if not target and manual_ref["path"]:
            target = find_target_by_manual_exe(manual_ref["path"])
        if not target:
            target = fallback_scan_game()
        if not target:
            log("[AVISO] No hay juego/emulador activo. Se cerrará todo el fondo y se limpiará RAM igualmente.")
        else:
            log(f"[TARGET] {target['name']} ({target['kind']}) PID {target['pid']} | RAM {target['mem_mb']:.0f} MB")
        thread_run(lambda: do_optimize(target))

    def clean_ram_only():
        def worker():
            with lock:
                target = target_ref.get("target")
            optimize_ram(target.get("pid") if target else None, ui_log)
            root.after(0, refresh_ui_once)
        thread_run(worker)

    def do_restore():
        def worker():
            restore_all(ui_log)
            root.after(0, refresh_ui_once)
        thread_run(worker)

    def do_revert_reg():
        thread_run(lambda: revert_registry(ui_log))

    def update_admin_label():
        if is_admin():
            lbl_admin.configure(text="Administrador ✅", foreground="#00e676")
        else:
            lbl_admin.configure(text="Sin permisos admin ❌", foreground="#ff5252")

    def refresh_ui_once():
        pause_refresh()
        vm = psutil.virtual_memory()
        used_gb = vm.used / 1024**3
        total_gb = vm.total / 1024**3
        avail_gb = vm.available / 1024**3
        pct_used = vm.percent
        lbl_ram_txt.configure(text=f"RAM: {used_gb:.1f} GB / {total_gb:.1f} GB usados ({pct_used:.0f}%)")
        lbl_ram_free.configure(text=f"Disponible: {avail_gb:.1f} GB")
        bar_ram["value"] = pct_used

        with lock:
            target = target_ref.get("target")

        if target:
            lbl_dot.configure(fg="#00e676")
            lbl_game_name.configure(text=f"{target['name']}")
            prio_txt = ""
            cpu_txt = ""
            try:
                proc = psutil.Process(target["pid"])
                prio_val = proc.nice()
                prio_txt = PRIORITY_CLASS_NAMES.get(prio_val, str(prio_val))
                cpu_txt = f"  |  CPU: {proc.cpu_percent(interval=None):.1f}%"
                target["mem_mb"] = proc.memory_info().rss / 1024**2
            except Exception:
                pass
            extra = f"Tipo: {target['kind']}  |  PID: {target['pid']}  |  RAM: {target.get('mem_mb', 0):.0f} MB"
            if prio_txt:
                extra += f"  |  Prioridad: {prio_txt}"
            if cpu_txt:
                extra += cpu_txt
            if target.get("title"):
                extra += f"  |  {target['title'][:40]}"
            lbl_game_info.configure(text=extra)
        else:
            lbl_dot.configure(fg="#616161")
            lbl_game_name.configure(text="Ningún juego detectado")
            lbl_game_info.configure(text="Abre tu juego/emulador o pulsa 'Seleccionar .exe'.")

        update_admin_label()
        refresh_job["id"] = root.after(1000, refresh_ui_once)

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

    # Iniciar monitor en segundo plano
    monitor = GameMonitor(manual_ref, target_ref, lock, stop_event, ui_log)
    monitor.start()

    def on_close():
        stop_event.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    log("Bienvenido v8.0 Universal.")
    log("Monitor activo: recuerda el juego aunque hagas clic en esta ventana. Ya no se confunde con MuMu/GameLoop en segundo plano.")
    log("Modo Cierre Total: cierra todos los procesos de usuario/fondo fuera de Windows/anti-cheat/juego y hace 3 pasadas con taskkill.")
    log("Si usas 360 Total Security, añade esta carpeta a exclusiones o desactiva su autoprotección para que no bloquee el cierre.")
    load_hw_async()
    refresh_ui_once()
    root.mainloop()


if __name__ == "__main__":
    launch_gui()