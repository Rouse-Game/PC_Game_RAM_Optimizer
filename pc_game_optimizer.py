r"""
PC Game & RAM Optimizer v4.0 — GUI con detección en vivo del juego
==================================================================
- Detecta automáticamente el juego/emulador en ejecución.
- Un botón principal: Optimizar juego + RAM.
- Monitor de RAM en tiempo real.
- Ban-safe: no toca memoria del juego ni anti-cheats.

Ejecutar directo:
    python game_ram_optimizer_gui.py

Compilar a .exe con UAC automático (usar -m PyInstaller):
    python -m PyInstaller --onefile --uac-admin --windowed --name PC_Game_RAM_Optimizer game_ram_optimizer_gui.py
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
# Patrones y constantes
# ---------------------------------------------------------------------------
EMULATOR_PATTERNS = {
    "GameLoop / CODM": ["glaxbox", "gameloopemulator", "aow_exe", "hd-player"],
    "BlueStacks": ["bstksvc", "bluestacks", "hd-player"],
    "LDPlayer": ["dnplayer", "ldvboxheadless", "ld9boxheadless"],
    "MuMu Player": ["mumuvmheadless", "mumuplayer"],
}

GAMELOOP_LOW_PRIO = ["gameloopdldsvr", "gameloopassistant", "gameloopvfs"]

SUSPEND_PATTERNS = [
    "torrent", "utweb", "qbittorrent", "bittorrent",
    "sqlservr", "mysqld", "httpd", "apache",
    "docker", "dockerd", "com.docker.backend", "vpnkit",
]

DEPRIORITIZE_PATTERNS = [
    "code", "chrome", "msedge", "firefox", "brave",
    "whatsapp", "discord", "telegram", "slack", "opera",
]

NON_GAME_EXES = {
    "explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    "code.exe", "devenv.exe", "pycharm64.exe", "idea64.exe", "notepad.exe",
    "powershell.exe", "pwsh.exe", "windowsterminal.exe", "cmd.exe", "conhost.exe",
    "taskmgr.exe", "discord.exe", "telegram.exe", "whatsapp.exe", "spotify.exe",
    "vlc.exe", "obs64.exe", "steam.exe", "steamwebhelper.exe",
    "epicgameslauncher.exe", "riotclient.exe", "gameloop.exe", "gamelooplauncher.exe",
    "python.exe", "pythonw.exe", "regedit.exe", "msiexec.exe",
}

PROTECTED_PATTERNS = [
    "system", "system idle process", "registry", "smss", "csrss", "wininit",
    "services", "lsass", "winlogon", "explorer", "dwm", "audiodg",
    "msmpeng", "securityhealthservice", "radeonsoftware", "amdrsserv",
    "powershell", "pwsh", "windowsterminal", "conhost", "cmd", "python", "pythonw",
    "easyanticheat", "eac", "battleye", "beservice", "vgc", "vgtray",
    "riotclient", "ace-guard", "tencentprotect", "anticheat", "xigncode",
    "nprotect", "gameguard", "denuvo", "richochet",
]

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
CREATE_NO_WINDOW = 0x08000000


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def run_cmd(cmd: str):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)


def match_any(name: str, patterns) -> bool:
    low = (name or "").lower()
    return any(p.lower() in low for p in patterns)


def is_protected(name: str) -> bool:
    low = (name or "").lower()
    return any(low == p or low.startswith(p + ".") or p in low for p in PROTECTED_PATTERNS)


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
# Win32: ventanas visibles y primer plano
# ---------------------------------------------------------------------------
class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def enum_visible_windows():
    """Devuelve lista de dicts: {pid, title, hwnd, w, h, large}."""
    result = []
    user32 = ctypes.windll.user32

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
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
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w = rect.right - rect.left
            h = rect.bottom - rect.top

            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            large = (w >= sw * 0.65 and h >= sh * 0.65) and w > 200 and h > 200

            result.append({
                "pid": pid.value,
                "title": title,
                "hwnd": hwnd,
                "w": w,
                "h": h,
                "large": large,
            })
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(callback), 0)
    except Exception:
        pass
    return result


def get_foreground_pid() -> int | None:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value if pid.value else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Detección del juego en ejecución
# ---------------------------------------------------------------------------
def detect_running_game(manual_exe: str | None = None) -> dict | None:
    """
    Devuelve dict:
      {name, exe, pid, kind, title, cpu, mem_mb, source}
    Prioridad:
      1. manual_exe si está vivo
      2. Emulador conocido con proceso vivo
      3. Ventana grande/primer plano que no sea app de sistema/navegador
      4. Proceso con nombre típico de juego (*-Shipping.exe, game.exe)
    """
    my_pid = os.getpid()

    # 1. Manual
    if manual_exe and os.path.exists(manual_exe):
        base = os.path.basename(manual_exe).lower()
        for p in psutil.process_iter(["pid", "name", "exe", "cpu_percent", "memory_info"]):
            try:
                if (p.info["exe"] or "").lower() == manual_exe.lower() or (p.info["name"] or "").lower() == base:
                    return {
                        "name": p.info["name"],
                        "exe": p.info["exe"],
                        "pid": p.info["pid"],
                        "kind": "Manual",
                        "title": "",
                        "cpu": p.info["cpu_percent"] or 0.0,
                        "mem_mb": (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2,
                        "source": "manual",
                    }
            except Exception:
                continue

    # 2. Emuladores conocidos (VM/headless primero)
    for emu_name, pats in EMULATOR_PATTERNS.items():
        best = None
        for p in psutil.process_iter(["pid", "name", "exe", "memory_info"]):
            try:
                name = p.info["name"] or ""
                if match_any(name, pats):
                    # Priorizar glaxbox / vboxheadless sobre el lanzador
                    score = 2 if any(k in name.lower() for k in ("glaxbox", "headless", "emulator", "aow_exe")) else 1
                    mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2
                    cand = {
                        "name": name,
                        "exe": p.info["exe"],
                        "pid": p.info["pid"],
                        "kind": emu_name,
                        "title": "",
                        "cpu": 0.0,
                        "mem_mb": mem,
                        "source": "emulator",
                        "_score": score,
                    }
                    if best is None or cand["_score"] > best["_score"] or (cand["_score"] == best["_score"] and cand["mem_mb"] > best["mem_mb"]):
                        best = cand
            except Exception:
                continue
        if best:
            best.pop("_score", None)
            try:
                best["cpu"] = psutil.Process(best["pid"]).cpu_percent(interval=None) or 0.0
            except Exception:
                pass
            return best

    # 3. Ventanas visibles
    windows = enum_visible_windows()
    fg_pid = get_foreground_pid()
    candidates = []

    for w in windows:
        if w["pid"] == my_pid:
            continue
        try:
            p = psutil.Process(w["pid"])
            name = p.name()
            exe = p.exe()
        except Exception:
            continue
        low = name.lower()
        if low in NON_GAME_EXES or is_protected(name):
            continue
        if "optimizer" in w["title"].lower():
            continue

        mem = 0.0
        cpu = 0.0
        try:
            mem = p.memory_info().rss / 1024**2
            cpu = p.cpu_percent(interval=None) or 0.0
        except Exception:
            pass

        score = 0
        if w["large"]:
            score += 3
        if fg_pid and w["pid"] == fg_pid:
            score += 2
        if mem > 300:
            score += 1
        if cpu > 3:
            score += 1
        if any(k in low for k in ("shipping", "game", "win64", "dx11", "dx12", "vulkan")):
            score += 2

        if score >= 3:
            candidates.append({
                "name": name,
                "exe": exe,
                "pid": w["pid"],
                "kind": "Juego nativo",
                "title": w["title"],
                "cpu": cpu,
                "mem_mb": mem,
                "source": "window",
                "_score": score,
            })

    if candidates:
        candidates.sort(key=lambda x: (x["_score"], x["mem_mb"]), reverse=True)
        best = candidates[0]
        best.pop("_score", None)
        return best

    # 4. Procesos con nombre típico de juego aunque no tengan ventana grande
    for p in psutil.process_iter(["pid", "name", "exe", "cpu_percent", "memory_info"]):
        try:
            name = p.info["name"] or ""
            low = name.lower()
            if low in NON_GAME_EXES or is_protected(name):
                continue
            if any(k in low for k in ("shipping", "gamelauncher", "game.exe")):
                return {
                    "name": name,
                    "exe": p.info["exe"],
                    "pid": p.info["pid"],
                    "kind": "Juego nativo",
                    "title": "",
                    "cpu": p.info["cpu_percent"] or 0.0,
                    "mem_mb": (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024**2,
                    "source": "process",
                }
        except Exception:
            continue

    return None


# ---------------------------------------------------------------------------
# RAM: purga y working sets
# ---------------------------------------------------------------------------
class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [
        ("PrivilegeCount", wintypes.DWORD),
        ("Privileges", LUID_AND_ATTRIBUTES * 1),
    ]


def enable_privilege(priv_name: str) -> bool:
    try:
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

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

        ok = advapi32.AdjustTokenPrivileges(
            h_token, False, ctypes.byref(tp), ctypes.sizeof(tp), None, None
        )
        err = kernel32.GetLastError()
        kernel32.CloseHandle(h_token)
        return bool(ok) and err == 0
    except Exception:
        return False


def purge_standby_list() -> bool:
    try:
        enable_privilege("SeProfileSingleProcessPrivilege")
        ntdll = ctypes.windll.ntdll
        SystemMemoryListInformation = 80
        success = False
        for cmd_val in (4, 5):  # Purge Standby List / Low Priority Standby List
            cmd = ctypes.c_int(cmd_val)
            status = ntdll.NtSetSystemInformation(
                SystemMemoryListInformation, ctypes.byref(cmd), ctypes.sizeof(cmd)
            )
            if status == 0:
                success = True
        return success
    except Exception:
        return False


def trim_process_working_set(pid: int) -> bool:
    try:
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_QUERY_INFORMATION = 0x0400
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi

        h = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
        if not h:
            return False
        ok = bool(psapi.EmptyWorkingSet(h))
        kernel32.CloseHandle(h)
        return ok
    except Exception:
        return False


def optimize_ram(target_pid: int | None = None, log_fn=print):
    before = psutil.virtual_memory().available / 1024**2
    log_fn("[RAM] Purgando Standby List...")
    ok = purge_standby_list()
    log_fn(f"      Standby List: {'OK' if ok else 'sin privilegios / no disponible'}")

    trimmed = 0
    self_pid = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            if pid in (self_pid, target_pid) or is_protected(name):
                continue
            rss = (proc.info["memory_info"].rss if proc.info["memory_info"] else 0) / 1024**2
            if rss < 30:
                continue
            if match_any(name, SUSPEND_PATTERNS) or match_any(name, DEPRIORITIZE_PATTERNS):
                if trim_process_working_set(pid):
                    trimmed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    try:
        enable_privilege("SeIncreaseQuotaPrivilege")
        ctypes.windll.kernel32.SetSystemFileCacheSize(ctypes.c_size_t(-1), ctypes.c_size_t(-1), 0)
    except Exception:
        pass

    time.sleep(0.2)
    after = psutil.virtual_memory().available / 1024**2
    freed = max(0, after - before)
    log_fn(f"[RAM] Working sets recortados: {trimmed} | Disponible: {before:.0f} MB -> {after:.0f} MB (Liberados: {freed:.0f} MB)")
    return int(freed)


# ---------------------------------------------------------------------------
# Registro / red / GPU / procesos
# ---------------------------------------------------------------------------
def load_reg_backup() -> dict:
    return load_json(REG_BACKUP_FILE, {})


def save_reg_backup(backup: dict):
    save_json(REG_BACKUP_FILE, backup)


def set_reg_dword(root: int, subkey: str, name: str, value: int, backup: dict, apply: bool):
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


def optimize_registry_and_network(backup: dict, apply: bool, log_fn=print):
    log_fn("[REG] Red (Nagle/Throttling) + Memoria/Prioridad de CPU...")
    profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "NetworkThrottlingIndex", 0xFFFFFFFF, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "SystemResponsiveness", 10, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\PriorityControl",
                  "Win32PrioritySeparation", 38, backup, apply)
    mem_key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, mem_key, "DisablePagingExecutive", 1, backup, apply)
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
    log_fn(f"[OK] Red en {tuned} interfaz(es) activa(s) + ajustes de memoria" + ("" if apply else " (simulado)"))


def get_active_power_plan() -> str | None:
    res = run_cmd("powercfg /getactivescheme")
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", res.stdout)
    return m.group(1) if m else None


def optimize_gpu_and_power(target_exe: str | None, state: dict, apply: bool, log_fn=print):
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
            if any(match_any(name, pats) for pats in EMULATOR_PATTERNS.values()) and p.info["exe"]:
                exes.add(p.info["exe"])
        except Exception:
            continue

    if apply:
        run_cmd(f"powercfg /setactive {HIGH_PERF_GUID}")
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", 0, {}, True)
        gpu_key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        for exe in exes:
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, gpu_key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, "GpuPreference=2;")
                log_fn(f"[OK] GPU dedicada: {os.path.basename(exe)}")
            except Exception as e:
                log_fn(f"[AVISO] GPU {exe}: {e}")
        log_fn("[OK] Plan Alto rendimiento + Game DVR off")
    else:
        log_fn(f"-> Plan Alto rendimiento, Game DVR off y GPU dedicada en {len(exes)} exe(s) (simulado)")


def optimize_processes(target: dict | None, state: dict, apply: bool,
                       allow_suspend: bool, deprioritize_apps: bool, log_fn=print):
    log_fn("[PROCESOS] Optimizando juego/emulador y liberando recursos...")
    suspended = state.setdefault("suspended", [])
    suspended_pids = {i["pid"] for i in suspended}
    deprioritized = state.setdefault("deprioritized", [])
    dep_pids = {i["pid"] for i in deprioritized}
    targets_found = 0
    self_pid = os.getpid()

    game_patterns = []
    if target:
        base = os.path.basename(target.get("exe") or target.get("name") or "").lower()
        stem = os.path.splitext(base)[0]
        game_patterns = [base, stem]
        if target.get("source") == "emulator":
            for pats in EMULATOR_PATTERNS.values():
                if any(match_any(target["name"], pats) for _ in [0]):
                    game_patterns = pats
                    break

    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            ctime = proc.info["create_time"]
            if pid == self_pid or is_protected(name):
                continue

            if game_patterns and match_any(name, game_patterns):
                targets_found += 1
                log_fn(f"[OBJETIVO] [{pid}] {name}")
                if apply:
                    try:
                        proc.nice(psutil.HIGH_PRIORITY_CLASS)
                    except Exception as e:
                        log_fn(f"[AVISO] Prioridad: {e}")
                    log_fn("[OK] Prioridad HIGH (todos los núcleos para el juego)")
                else:
                    log_fn("-> HIGH (simulado)")
                continue

            if match_any(name, GAMELOOP_LOW_PRIO):
                if apply:
                    try:
                        proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    except Exception:
                        pass
                continue

            if allow_suspend and match_any(name, SUSPEND_PATTERNS) and pid not in suspended_pids:
                if apply:
                    try:
                        proc.suspend()
                        suspended.append({"pid": pid, "name": name, "create_time": ctime})
                        suspended_pids.add(pid)
                        log_fn(f"[SUSPENDIDO] [{pid}] {name}")
                    except Exception:
                        pass
                else:
                    log_fn(f"-> Suspendería [{pid}] {name}")
                continue

            if deprioritize_apps and match_any(name, DEPRIORITIZE_PATTERNS) and pid not in dep_pids:
                if apply:
                    try:
                        proc.nice(psutil.IDLE_PRIORITY_CLASS)
                        deprioritized.append({"pid": pid, "name": name, "create_time": ctime})
                        dep_pids.add(pid)
                    except Exception:
                        pass
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if apply:
        save_json(STATE_FILE, state)
    if targets_found == 0:
        log_fn("[INFO] No se encontraron procesos del juego objetivo.")
    log_fn(f"[OK] Objetivos: {targets_found} | Suspendidos: {len(suspended)}")


def restore_all(log_fn=print):
    state = load_json(STATE_FILE, {})
    if not state:
        log_fn("No hay estado guardado.")
        return
    resumed = 0
    for item in state.get("suspended", []):
        try:
            p = psutil.Process(item["pid"])
            if item.get("create_time") and abs(p.create_time() - item["create_time"]) > 1.0:
                continue
            if p.name().lower() == item["name"].lower():
                p.resume()
                resumed += 1
        except Exception:
            continue
    for item in state.get("deprioritized", []):
        try:
            p = psutil.Process(item["pid"])
            if item.get("create_time") and abs(p.create_time() - item["create_time"]) > 1.0:
                continue
            if p.name().lower() == item["name"].lower():
                p.nice(psutil.NORMAL_PRIORITY_CLASS)
        except Exception:
            continue
    if state.get("original_power_plan"):
        run_cmd(f"powercfg /setactive {state['original_power_plan']}")
        log_fn("[OK] Plan de energía restaurado.")
    try:
        STATE_FILE.unlink()
    except Exception:
        pass
    log_fn(f"Restaurado. Procesos reanudados: {resumed}")


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def launch_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, scrolledtext

    root = tk.Tk()
    root.title("PC Game & RAM Optimizer")
    root.geometry("780x620")
    root.configure(bg="#121212")
    root.resizable(False, False)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Card.TFrame", background="#1e1e1e", relief="flat")
    style.configure("TLabel", background="#121212", foreground="#e0e0e0", font=("Segoe UI", 10))
    style.configure("Card.TLabel", background="#1e1e1e", foreground="#e0e0e0", font=("Segoe UI", 10))
    style.configure("Title.TLabel", background="#121212", foreground="#4fc3f7", font=("Segoe UI", 14, "bold"))
    style.configure("Game.TLabel", background="#1e1e1e", foreground="#ffffff", font=("Segoe UI", 13, "bold"))
    style.configure("Sub.TLabel", background="#1e1e1e", foreground="#9e9e9e", font=("Segoe UI", 9))
    style.configure("Green.TLabel", background="#1e1e1e", foreground="#00e676", font=("Segoe UI", 11, "bold"))
    style.configure("Warn.TLabel", background="#1e1e1e", foreground="#ffb74d", font=("Segoe UI", 10, "bold"))
    style.configure("Big.TButton", font=("Segoe UI", 12, "bold"), padding=12)
    style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=6)

    manual_exe = {"path": None}
    last_detected = {"target": None}

    # --- Cabecera ---
    header = ttk.Frame(root, padding=(16, 12, 16, 4))
    header.pack(fill="x")
    ttk.Label(header, text="PC Game & RAM Optimizer", style="Title.TLabel").pack(side="left")

    lbl_admin = ttk.Label(header, text="", style="TLabel")
    lbl_admin.pack(side="right")

    # --- Tarjeta de juego detectado ---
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

    lbl_game_info = ttk.Label(col_g, text="Abre tu juego o emulador; se detectará automáticamente.", style="Sub.TLabel")
    lbl_game_info.pack(anchor="w", pady=(2, 0))

    btn_manual = ttk.Button(row_g, text="Seleccionar .exe", command=lambda: choose_manual())
    btn_manual.pack(side="right", padx=(6, 0))

    btn_auto = ttk.Button(row_g, text="Auto", command=lambda: reset_manual())
    btn_auto.pack(side="right")

    # --- RAM ---
    card_ram = ttk.Frame(root, style="Card.TFrame", padding=14)
    card_ram.pack(fill="x", padx=16, pady=4)

    row_ram = ttk.Frame(card_ram, style="Card.TFrame")
    row_ram.pack(fill="x")

    lbl_ram_txt = ttk.Label(row_ram, text="RAM: --", style="Card.TLabel")
    lbl_ram_txt.pack(side="left")

    lbl_ram_free = ttk.Label(row_ram, text="", style="Green.TLabel")
    lbl_ram_free.pack(side="right")

    bar_ram = ttk.Progressbar(card_ram, orient="horizontal", mode="determinate", maximum=100)
    bar_ram.pack(fill="x", pady=(8, 0))

    # --- Botones principales ---
    actions = ttk.Frame(root, padding=(16, 8, 16, 4))
    actions.pack(fill="x")

    btn_opt = tk.Button(
        actions,
        text="⚡  OPTIMIZAR JUEGO + RAM",
        bg="#00c853", fg="#000000",
        activebackground="#00e676", activeforeground="#000000",
        font=("Segoe UI", 13, "bold"),
        relief="flat", padx=16, pady=12,
        cursor="hand2",
        command=lambda: start_optimize(),
    )
    btn_opt.pack(fill="x")

    sub_actions = ttk.Frame(root, padding=(16, 4, 16, 8))
    sub_actions.pack(fill="x")
    ttk.Button(sub_actions, text="🧹 Limpiar RAM", command=lambda: thread_run(clean_ram_only)).pack(side="left", padx=(0, 6))
    ttk.Button(sub_actions, text="🔄 Restaurar sistema", command=lambda: thread_run(do_restore)).pack(side="left", padx=6)
    ttk.Button(sub_actions, text="↩️ Revertir registro", command=lambda: thread_run(do_revert_reg)).pack(side="left", padx=6)

    # --- Log ---
    card_log = ttk.Frame(root, padding=(16, 0, 16, 12))
    card_log.pack(fill="both", expand=True)
    txt_log = scrolledtext.ScrolledText(
        card_log, bg="#0d0d0d", fg="#cfcfcf", font=("Consolas", 9),
        state="disabled", wrap="word", height=12, relief="flat"
    )
    txt_log.pack(fill="both", expand=True)

    def log(msg: str):
        txt_log.configure(state="normal")
        txt_log.insert("end", msg + "\n")
        txt_log.see("end")
        txt_log.configure(state="disabled")

    def ui_log(msg: str):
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
            refresh_loop_once()

    def reset_manual():
        manual_exe["path"] = None
        log("[AUTO] Volviendo a detección automática.")
        refresh_loop_once()

    def do_optimize(target: dict | None):
        if not is_admin():
            ui_log("ERROR: Se necesitan permisos de Administrador para aplicar cambios.")
            return
        state = load_json(STATE_FILE, {})
        backup = load_reg_backup()

        optimize_registry_and_network(backup, True, ui_log)
        save_reg_backup(backup)

        optimize_gpu_and_power(target.get("exe") if target else None, state, True, ui_log)
        optimize_processes(target, state, True, allow_suspend=True, deprioritize_apps=True, log_fn=ui_log)

        target_pid = target.get("pid") if target else None
        optimize_ram(target_pid, ui_log)
        ui_log("✅ Optimización completada. Pulsa 'Restaurar sistema' al terminar de jugar.")

    def start_optimize():
        target = last_detected["target"] or detect_running_game(manual_exe["path"])
        if not target:
            log("[AVISO] No se detectó juego. Se optimizará sistema + RAM.")
        else:
            log(f"[TARGET] {target['name']} ({target['kind']}) PID {target['pid']}")
        thread_run(lambda: do_optimize(target))

    def clean_ram_only():
        target = last_detected["target"]
        optimize_ram(target.get("pid") if target else None, ui_log)

    def do_restore():
        restore_all(ui_log)

    def do_revert_reg():
        revert_registry(ui_log)

    def update_admin_label():
        if is_admin():
            lbl_admin.configure(text="Administrador ✅", foreground="#00e676")
        else:
            lbl_admin.configure(text="Sin permisos admin ❌", foreground="#ff5252")

    def refresh_loop_once():
        # RAM
        vm = psutil.virtual_memory()
        used_gb = vm.used / 1024**3
        total_gb = vm.total / 1024**3
        avail_gb = vm.available / 1024**3
        pct_used = vm.percent
        lbl_ram_txt.configure(text=f"RAM: {used_gb:.1f} GB / {total_gb:.1f} GB usados ({pct_used:.0f}%)")
        lbl_ram_free.configure(text=f"Disponible: {avail_gb:.1f} GB")
        bar_ram["value"] = pct_used

        # Juego
        target = detect_running_game(manual_exe["path"])
        last_detected["target"] = target

        if target:
            lbl_dot.configure(fg="#00e676")
            lbl_game_name.configure(text=f"{target['name']}")
            extra = f"Tipo: {target['kind']}  |  PID: {target['pid']}"
            if target.get("title"):
                extra += f"  |  Ventana: {target['title'][:40]}"
            extra += f"  |  RAM: {target['mem_mb']:.0f} MB"
            lbl_game_info.configure(text=extra)
        else:
            lbl_dot.configure(fg="#616161")
            lbl_game_name.configure(text="Ningún juego detectado")
            lbl_game_info.configure(text="Abre un juego nativo o emulador, o pulsa 'Seleccionar .exe'.")

        update_admin_label()
        root.after(2000, refresh_loop_once)

    # Inicio
    log("Bienvenido. Abre tu juego y pulsa 'OPTIMIZAR JUEGO + RAM'.")
    log("La detección se actualiza cada 2 segundos.")
    refresh_loop_once()
    root.mainloop()


if __name__ == "__main__":
    launch_gui()