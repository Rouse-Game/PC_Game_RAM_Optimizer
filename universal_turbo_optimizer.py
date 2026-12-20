"""
Universal Turbo Optimizer v2.0 (Ban-Safe)
========================================
Escalable a múltiples emuladores y juegos nativos.
No toca memoria del juego ni anti-cheats.

Soporta perfiles integrados:
  - gameloop (CODM, PUBG Mobile, Free Fire, etc.)
  - bluestacks
  - ldplayer
  - mumu
  - custom (cualquier .exe vía --exe o --auto)

Uso (PowerShell como Administrador):
  python universal_turbo_optimizer.py --list-profiles
  python universal_turbo_optimizer.py --profile gameloop
  python universal_turbo_optimizer.py --profile gameloop --apply
  python universal_turbo_optimizer.py --auto --apply
  python universal_turbo_optimizer.py --profile bluestacks --apply --watch
  python universal_turbo_optimizer.py --exe "C:\ruta\juego.exe" --apply
  python universal_turbo_optimizer.py --restore
  python universal_turbo_optimizer.py --revert-reg
  python universal_turbo_optimizer.py --full-restore
"""
import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
import winreg
from pathlib import Path

try:
    import psutil
except ImportError:
    print("Falta psutil. Instálalo con: py -m pip install psutil")
    sys.exit(1)

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if os.name != "nt":
    print("Solo Windows.")
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "optimizer_state.json"
REG_BACKUP_FILE = BASE_DIR / "backup_registry.json"
CUSTOM_PROFILES_FILE = BASE_DIR / "custom_profiles.json"

# ---------------- PERFILES INTEGRADOS ----------------
BUILTIN_PROFILES = {
    "gameloop": {
        "patterns": ["glaxbox", "gameloopemulator", "aow_exe", "hd-player"],
        "low_prio": ["gameloopdldsvr", "gameloopassistant", "gameloopvfs"],
        "reserve_lps": 2,
    },
    "bluestacks": {
        "patterns": ["hd-player", "bstksvc", "bluestacks"],
        "low_prio": ["bluestacksnetworking", "bstknotification"],
        "reserve_lps": 2,
    },
    "ldplayer": {
        "patterns": ["dnplayer", "ldvboxheadless", "ld9boxheadless"],
        "low_prio": ["ldconsole", "ldmultiplayer"],
        "reserve_lps": 2,
    },
    "mumu": {
        "patterns": ["mumuvmheadless", "mumuplayer"],
        "low_prio": ["mumuassist"],
        "reserve_lps": 2,
    },
    "custom": {
        "patterns": [],
        "low_prio": [],
        "reserve_lps": 2,
    },
}

SUSPEND_PATTERNS = [
    "torrent", "utweb", "sqlservr", "mysqld", "httpd", "apache",
    "docker", "dockerd", "com.docker.backend", "vpnkit",
]
DEPRIORITIZE_PATTERNS = ["code", "chrome", "msedge", "firefox", "brave", "whatsapp", "discord", "telegram"]

# CRÍTICO al escalar: nunca tocar anti-cheats ni procesos de sistema
PROTECTED_PATTERNS = [
    "system", "system idle process", "registry", "smss", "csrss", "wininit",
    "services", "lsass", "winlogon", "explorer", "dwm", "audiodg",
    "msmpeng", "securityhealthservice", "radeonsoftware", "amdrsserv",
    "powershell", "pwsh", "windowsterminal", "conhost", "cmd",
    "easyanticheat", "eac", "battleye", "beservice", "vgc", "vgtray",
    "riotclient", "ace-guard", "tencentprotect", "anticheat", "xigncode",
    "nprotect", "gameguard",
]

PRIORITY_MAP = {
    "IDLE": psutil.IDLE_PRIORITY_CLASS,
    "BELOW_NORMAL": psutil.BELOW_NORMAL_PRIORITY_CLASS,
    "NORMAL": psutil.NORMAL_PRIORITY_CLASS,
    "ABOVE_NORMAL": psutil.ABOVE_NORMAL_PRIORITY_CLASS,
    "HIGH": psutil.HIGH_PRIORITY_CLASS,
}
PRIORITY_NAMES = {v: k for k, v in PRIORITY_MAP.items()}

CREATE_NO_WINDOW = 0x08000000
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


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


# ---------------- TOPOLOGÍA DINÁMICA ----------------
def get_dynamic_affinity(reserve_lps: int = 2, all_cores: bool = False):
    if all_cores:
        return []
    total_lp = psutil.cpu_count(logical=True) or 1
    if total_lp <= 2:
        return []
    reserve = min(reserve_lps, max(1, total_lp - 2))
    return list(range(reserve, total_lp))


# ---------------- PERFILES ----------------
def load_all_profiles() -> dict:
    profiles = {k: dict(v) for k, v in BUILTIN_PROFILES.items()}
    custom = load_json(CUSTOM_PROFILES_FILE, {})
    if isinstance(custom, dict):
        profiles.update(custom)
    return profiles


def get_profile(name: str, exe_override: str | None = None) -> dict:
    profiles = load_all_profiles()
    prof = dict(profiles.get(name, profiles["custom"]))
    if exe_override:
        base = os.path.basename(exe_override).lower()
        stem = os.path.splitext(base)[0]
        prof["patterns"] = [base, stem]
    return prof


# ---------------- AUTO-DETECCIÓN DE VENTANA ----------------
def get_foreground_exe() -> str | None:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            return psutil.Process(pid.value).name()
    except Exception:
        pass
    return None


def auto_detect_profile_and_patterns(profiles: dict):
    """Intenta detectar emulador o juego activo por ventana en primer plano o procesos vivos."""
    fg = get_foreground_exe()
    if fg and not is_protected(fg):
        for pname, prof in profiles.items():
            if pname != "custom" and match_any(fg, prof.get("patterns", [])):
                return pname, prof.get("patterns", [])
        # Juego nativo no listado: usar su propio nombre como patrón
        if fg.lower().endswith(".exe"):
            return "custom", [fg.lower(), os.path.splitext(fg.lower())[0]]

    # Si la ventana activa es el lanzador, buscar procesos de emuladores conocidos vivos
    for pname, prof in profiles.items():
        if pname == "custom":
            continue
        for p in psutil.process_iter(["name"]):
            try:
                if match_any(p.info["name"] or "", prof.get("patterns", [])):
                    return pname, prof.get("patterns", [])
            except Exception:
                continue
    return "gameloop", profiles["gameloop"]["patterns"]


# ---------------- REGISTRO ----------------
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
            print(f"   [AVISO] Registro {name}: {e}")


def revert_registry():
    backup = load_reg_backup()
    if not backup:
        print("No hay backup de registro.")
        return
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
            print(f"   [AVISO] Revertir {item['name']}: {e}")
    try:
        REG_BACKUP_FILE.unlink()
    except Exception:
        pass
    run_cmd("ipconfig /flushdns")
    print("Registro revertido.")


# ---------------- RED ----------------
def optimize_network(backup: dict, apply: bool):
    print("\n[RED] Nagle / NetworkThrottling / Win32PrioritySeparation...")
    profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "NetworkThrottlingIndex", 0xFFFFFFFF, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "SystemResponsiveness", 10, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\PriorityControl",
                  "Win32PrioritySeparation", 38, backup, apply)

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
        print(f"   [AVISO] Interfaces: {e}")

    if apply:
        run_cmd("ipconfig /flushdns")
    print(f"   [OK] Red: {tuned} interfaz(es) activa(s)" + ("" if apply else " (simulado)"))


# ---------------- GPU / ENERGÍA ----------------
def get_active_power_plan() -> str | None:
    res = run_cmd("powercfg /getactivescheme")
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", res.stdout)
    return m.group(1) if m else None


def optimize_gpu_and_power(patterns: list[str], state: dict, apply: bool):
    print("\n[GPU/ENERGÍA] Plan Alto rendimiento + Game DVR off + GPU dedicada...")
    current_plan = get_active_power_plan()
    if "original_power_plan" not in state and current_plan:
        state["original_power_plan"] = current_plan

    exes = set()
    for p in psutil.process_iter(["name", "exe"]):
        try:
            if match_any(p.info["name"] or "", patterns) and p.info["exe"]:
                exes.add(p.info["exe"])
        except Exception:
            continue

    if apply:
        run_cmd(f"powercfg /setactive {HIGH_PERF_GUID}")
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                      "AppCaptureEnabled", 0, {}, True)
        gpu_key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        for exe in exes:
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, gpu_key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, "GpuPreference=2;")
            except Exception:
                pass
        print(f"   [OK] Plan Alto rendimiento + Game DVR off + GPU dedicada en {len(exes)} exe(s)")
    else:
        print(f"   -> Cambiaría plan energía, Game DVR y fijaría GPU para {len(exes)} exe(s)")


# ---------------- PROCESOS ----------------
def optimize_processes(patterns: list[str], low_prio_patterns: list[str],
                       affinity: list[int], state: dict, apply: bool, allow_suspend: bool):
    print("\n[PROCESOS] Optimizando objetivos y liberando recursos...")
    suspended = state.setdefault("suspended", [])
    suspended_pids = {i["pid"] for i in suspended}
    deprioritized = state.setdefault("deprioritized", [])
    dep_pids = {i["pid"] for i in deprioritized}
    targets_found = 0
    self_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            ctime = proc.info["create_time"]
            if pid == self_pid or is_protected(name):
                continue

            if match_any(name, patterns):
                targets_found += 1
                print(f"   [OBJETIVO] [{pid}] {name}")
                if apply:
                    try:
                        if proc.nice() != psutil.HIGH_PRIORITY_CLASS:
                            proc.nice(psutil.HIGH_PRIORITY_CLASS)
                    except Exception as e:
                        print(f"      [AVISO] Prioridad: {e}")
                    if affinity:
                        try:
                            if proc.cpu_affinity() != affinity:
                                proc.cpu_affinity(affinity)
                        except Exception as e:
                            print(f"      [AVISO] Afinidad: {e}")
                    print(f"      [OK] HIGH + afinidad {affinity if affinity else 'todos'}")
                else:
                    print(f"      -> HIGH + afinidad {affinity if affinity else 'todos'}")
                continue

            if match_any(name, low_prio_patterns):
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
                        print(f"   [SUSPENDIDO] [{pid}] {name}")
                    except Exception:
                        pass
                else:
                    print(f"   -> Suspendería [{pid}] {name}")
                continue

            if match_any(name, DEPRIORITIZE_PATTERNS) and pid not in dep_pids:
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
        print("   [INFO] No se encontraron procesos objetivo vivos. Abre el emulador/juego.")
    print(f"   [OK] Objetivos: {targets_found} | Suspendidos: {len(suspended)}")


# ---------------- RESTORE ----------------
def restore_all():
    state = load_json(STATE_FILE, {})
    if not state:
        print("No hay estado guardado.")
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
    try:
        STATE_FILE.unlink()
    except Exception:
        pass
    print(f"Restaurado. Procesos reanudados: {resumed}")


# ---------------- WATCH ----------------
def watch_loop(patterns, low_patterns, affinity, args, state):
    print("\n[WATCH] Vigilando cambios cada 3 s. Ctrl+C para salir.\n")
    applied = set()
    reg_done = False
    reg_backup = load_reg_backup()
    try:
        while True:
            current = set()
            for p in psutil.process_iter(["pid", "name"]):
                try:
                    if match_any(p.info["name"] or "", patterns):
                        current.add(p.info["pid"])
                except Exception:
                    continue
            if (current - applied) or not reg_done:
                if not reg_done and not args.no_network:
                    optimize_network(reg_backup, True)
                    save_reg_backup(reg_backup)
                    reg_done = True
                optimize_gpu_and_power(patterns, state, True)
                optimize_processes(patterns, low_patterns, affinity, state, True, not args.no_suspend)
                applied = current
                print(f"[{time.strftime('%H:%M:%S')}] Optimizado ({len(applied)} objetivos vivos).\n")
            time.sleep(3)
    except KeyboardInterrupt:
        print("\n[WATCH] Detenido.")


# ---------------- MAIN ----------------
def main():
    parser = argparse.ArgumentParser(description="Universal Turbo Optimizer v2.0")
    parser.add_argument("--list-profiles", action="store_true")
    parser.add_argument("--profile", default="gameloop", help="gameloop | bluestacks | ldplayer | mumu | custom")
    parser.add_argument("--exe", default=None, help="Ruta o nombre de .exe para perfil custom")
    parser.add_argument("--auto", action="store_true", help="Detectar automáticamente juego/emulador activo")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--revert-reg", action="store_true")
    parser.add_argument("--full-restore", action="store_true")
    parser.add_argument("--all-cores", action="store_true")
    parser.add_argument("--no-network", action="store_true")
    parser.add_argument("--no-suspend", action="store_true")
    args = parser.parse_args()

    if args.list_profiles:
        for k, v in load_all_profiles().items():
            print(f"{k}: {v.get('patterns')}")
        return
    if args.full_restore:
        restore_all()
        revert_registry()
        return
    if args.restore:
        restore_all()
        return
    if args.revert_reg:
        revert_registry()
        return
    if (args.apply or args.watch) and not is_admin():
        print("ERROR: Ejecuta PowerShell como Administrador.")
        sys.exit(1)

    profiles = load_all_profiles()
    if args.auto:
        pname, patterns = auto_detect_profile_and_patterns(profiles)
        low_patterns = profiles.get(pname, {}).get("low_prio", [])
        reserve_lps = profiles.get(pname, {}).get("reserve_lps", 2)
        print(f"[AUTO] Perfil detectado: {pname} | Patrones: {patterns}")
    else:
        prof = get_profile(args.profile, args.exe)
        patterns = prof.get("patterns", [])
        low_patterns = prof.get("low_prio", [])
        reserve_lps = prof.get("reserve_lps", 2)
        pname = args.profile

    if not patterns:
        print("No hay patrones de proceso. Usa --exe o crea custom_profiles.json")
        sys.exit(1)

    affinity = get_dynamic_affinity(reserve_lps, args.all_cores)
    state = load_json(STATE_FILE, {})

    print("=" * 64)
    print(f"  Universal Turbo Optimizer v2.0 · Perfil: {pname}")
    print(f"  CPU: {psutil.cpu_count(logical=False)}C/{psutil.cpu_count(logical=True)}T | Afinidad: {affinity or 'todos'}")
    print("=" * 64)

    if args.watch:
        watch_loop(patterns, low_patterns, affinity, args, state)
        return

    if not args.no_network:
        backup = load_reg_backup()
        optimize_network(backup, args.apply)
        if args.apply:
            save_reg_backup(backup)
    optimize_gpu_and_power(patterns, state, args.apply)
    optimize_processes(patterns, low_patterns, affinity, state, args.apply, not args.no_suspend)

    if args.apply:
        print("\nListo. Al terminar: python universal_turbo_optimizer.py --restore")
    else:
        print("\nDry Run. Usa --apply como Administrador.")


if __name__ == "__main__":
    main()