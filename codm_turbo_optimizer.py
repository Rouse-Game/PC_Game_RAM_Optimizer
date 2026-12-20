"""
CODM Turbo Optimizer v1.0 (Ban-Safe)
====================================
Optimiza el entorno de Windows para Call of Duty: Mobile en GameLoop
sin tocar la memoria del juego ni el anti-cheat.

Procesos objetivo reales (VM/Frontend y runtime de CODM):
  - GLAXBox Headless Frontend.exe  (el que ejecuta realmente el juego/VM)
  - GameLoopEmulator.exe
  - aow_exe.exe / HD-Player.exe

Uso (PowerShell como Administrador):
  python codm_turbo_optimizer.py                -> Auditoría + simulación (Dry Run)
  python codm_turbo_optimizer.py --apply        -> Aplicar Modo Turbo
  python codm_turbo_optimizer.py --watch        -> Aplicar + vigilar y auto-optimizar al abrir GameLoop
  python codm_turbo_optimizer.py --restore      -> Reanudar procesos, restaurar prioridades y plan energía
  python codm_turbo_optimizer.py --revert-reg   -> Revertir tweaks de registro (red/prioridad)
  python codm_turbo_optimizer.py --full-restore -> --restore + --revert-reg
  Opciones extra:
    --all-cores     No restringir afinidad a [2..11], usar todos los hilos
    --no-network    Omitir tweaks de red/registro
    --no-suspend    No suspender bloatware pesado (solo bajar prioridad)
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

# Forzar UTF-8 en consola Windows para evitar UnicodeEncodeError
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

if os.name != "nt":
    print("Este script solo funciona en Windows.")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "optimizer_state.json"
REG_BACKUP_FILE = BASE_DIR / "backup_registry.json"

# Patrones (minúsculas) de procesos que ejecutan realmente el emulador/juego
GAME_PROC_PATTERNS = [
    "glaxbox",          # GLAXBox Headless Frontend.exe (VM real en tu versión)
    "gameloopemulator", # GameLoopEmulator.exe
    "aow_exe",          # Runtime Android-on-Windows / juego
    "hd-player",        # Variante antigua del motor
]

# Ayudantes de GameLoop a los que SÍ podemos bajar prioridad (nunca al motor)
GAMELOOP_LOW_PRIO_PATTERNS = [
    "gameloopdldsvr",
    "gameloopassistant",
    "gameloopvfs",
]

# Bloatware pesado que se SUSPENDE temporalmente durante la partida
SUSPEND_PROC_PATTERNS = [
    "torrent",          # uTorrent, µTorrent, uTorrent Web, qBittorrent, BitTorrent
    "utweb",
    "sqlservr",         # SQL Server
    "mysqld",           # MySQL
    "httpd",            # Apache
    "apache",
    "docker",           # Docker
    "dockerd",
    "com.docker.backend",
    "vpnkit",
]

# Apps pesadas que solo se bajan a IDLE (no se suspenden para no perder trabajo)
DEPRIORITIZE_PATTERNS = [
    "code",             # VS Code
    "chrome",
    "msedge",
    "firefox",
    "brave",
    "whatsapp",
    "discord",
    "telegram",
]

# Nunca tocar estos procesos críticos
PROTECTED_PATTERNS = [
    "system", "system idle process", "registry", "smss", "csrss", "wininit",
    "services", "lsass", "winlogon", "explorer", "dwm", "audiodg",
    "msmpeng", "securityhealthservice", "radeonsoftware", "amdrsserv",
    "powershell", "pwsh", "windowsterminal", "conhost", "cmd",
]

# Ryzen 5 2600 (6C/12T): reservamos LP 0-1 (Core 0) para el SO -> [2..11]
DEFAULT_AFFINITY = list(range(2, 12))

PRIORITY_NAMES = {
    psutil.IDLE_PRIORITY_CLASS: "IDLE",
    psutil.BELOW_NORMAL_PRIORITY_CLASS: "BELOW_NORMAL",
    psutil.NORMAL_PRIORITY_CLASS: "NORMAL",
    psutil.ABOVE_NORMAL_PRIORITY_CLASS: "ABOVE_NORMAL",
    psutil.HIGH_PRIORITY_CLASS: "HIGH",
    psutil.REALTIME_PRIORITY_CLASS: "REALTIME",
}

CREATE_NO_WINDOW = 0x08000000
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------
def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def run_cmd(cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )


def fmt_priority(val: int) -> str:
    return PRIORITY_NAMES.get(val, str(val))


def match_any(name: str, patterns: list[str]) -> bool:
    low = (name or "").lower()
    return any(p in low for p in patterns)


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
# Registro de Windows (con backup y reversión)
# ---------------------------------------------------------------------------
def load_reg_backup() -> dict:
    return load_json(REG_BACKUP_FILE, {})


def save_reg_backup(backup: dict):
    save_json(REG_BACKUP_FILE, backup)


def set_reg_dword(root: int, subkey: str, name: str, value: int, backup: dict, apply: bool) -> bool:
    full_key = f"{int(root)}|{subkey}|{name}"
    if full_key not in backup:
        old = {"root": int(root), "subkey": subkey, "name": name, "exists": False, "value": None, "type": None}
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
                v, t = winreg.QueryValueEx(k, name)
                old.update({"exists": True, "value": v, "type": t})
        except FileNotFoundError:
            pass
        except Exception:
            pass
        backup[full_key] = old

    if apply:
        try:
            with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)
            return True
        except Exception as e:
            print(f"   [AVISO] Registro {name}: {e}")
            return False
    return True


def set_reg_sz(root: int, subkey: str, name: str, value: str, backup: dict, apply: bool) -> bool:
    full_key = f"{int(root)}|{subkey}|{name}"
    if full_key not in backup:
        old = {"root": int(root), "subkey": subkey, "name": name, "exists": False, "value": None, "type": None}
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
                v, t = winreg.QueryValueEx(k, name)
                old.update({"exists": True, "value": v, "type": t})
        except FileNotFoundError:
            pass
        except Exception:
            pass
        backup[full_key] = old

    if apply:
        try:
            with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
            return True
        except Exception as e:
            print(f"   [AVISO] Registro {name}: {e}")
            return False
    return True


def revert_registry():
    backup = load_reg_backup()
    if not backup:
        print("No hay backup de registro para revertir.")
        return
    print(f"Revirtiendo {len(backup)} valores de registro...")
    for item in backup.values():
        root = int(item["root"])
        subkey = item["subkey"]
        name = item["name"]
        try:
            with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
                if item["exists"]:
                    winreg.SetValueEx(k, name, 0, item["type"], item["value"])
                else:
                    try:
                        winreg.DeleteValue(k, name)
                    except FileNotFoundError:
                        pass
            print(f"   [OK] Revertido: {name}")
        except Exception as e:
            print(f"   [AVISO] No se pudo revertir {name}: {e}")
    try:
        REG_BACKUP_FILE.unlink()
    except Exception:
        pass
    run_cmd("ipconfig /flushdns")
    print("Registro revertido y DNS limpiado.")


# ---------------------------------------------------------------------------
# Red (Nagle, Throttling, Win32PrioritySeparation)
# ---------------------------------------------------------------------------
def optimize_network(backup: dict, apply: bool):
    print("\n[RED] Deshabilitando Nagle, NetworkThrottling y optimizando quantums...")

    # Multimedia SystemProfile
    profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "NetworkThrottlingIndex", 0xFFFFFFFF, backup, apply)
    set_reg_dword(winreg.HKEY_LOCAL_MACHINE, profile_key, "SystemResponsiveness", 10, backup, apply)

    # Win32PrioritySeparation = 38 (0x26): quantums cortos fijos + 3:1 primer plano
    set_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\PriorityControl",
        "Win32PrioritySeparation",
        38,
        backup,
        apply,
    )

    # Interfaces TCP/IP con IP válida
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
                                for ip in vals:
                                    ip_s = str(ip).strip()
                                    if ip_s and not ip_s.startswith(("0.", "127.", "169.254.")):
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
        print(f"   [AVISO] No se pudieron leer interfaces: {e}")

    if apply:
        run_cmd("ipconfig /flushdns")
        print(f"   [OK] Red optimizada en {tuned} interfaz(es) activa(s) + flushdns.")
    else:
        print(f"   -> Se aplicarían tweaks de red en {tuned} interfaz(es) activa(s).")


# ---------------------------------------------------------------------------
# GPU / Energía / Game DVR
# ---------------------------------------------------------------------------
def get_active_power_plan() -> str | None:
    res = run_cmd("powercfg /getactivescheme")
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", res.stdout)
    return m.group(1) if m else None


def candidate_game_exes() -> set[str]:
    exes = set()
    # 1. Desde procesos en ejecución
    for p in psutil.process_iter(["name", "exe"]):
        try:
            name = p.info["name"] or ""
            if match_any(name, GAME_PROC_PATTERNS) and p.info["exe"]:
                exes.add(p.info["exe"])
        except Exception:
            continue
    # 2. Búsqueda en rutas típicas de instalación de GameLoop (por si no está abierto)
    search_roots = [
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
        r"C:\ProgramData",
    ]
    target_names = {
        "glaxbox headless frontend.exe",
        "gameloopemulator.exe",
        "aow_exe.exe",
        "hd-player.exe",
    }
    for root in search_roots:
        if not root or not os.path.isdir(root):
            continue
        # Buscar en carpeta GameLoop / Tencent
        for sub in ("GameLoop", "Tencent"):
            base = os.path.join(root, sub)
            if not os.path.isdir(base):
                continue
            for dirpath, _, filenames in os.walk(base):
                for fn in filenames:
                    if fn.lower() in target_names:
                        exes.add(os.path.join(dirpath, fn))
    return exes


def optimize_gpu_and_power(state: dict, apply: bool):
    print("\n[GPU/ENERGÍA] Preferencia RX 6600, plan Alto rendimiento y Game DVR off...")

    # Guardar plan de energía actual
    current_plan = get_active_power_plan()
    if "original_power_plan" not in state and current_plan:
        state["original_power_plan"] = current_plan

    if apply:
        # Plan de energía Alto rendimiento
        run_cmd(f"powercfg /setactive {HIGH_PERF_GUID}")
        print("   [OK] Plan de energía: Alto rendimiento")

        # Game DVR / Capturas en segundo plano OFF
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0, {}, True)
        set_reg_dword(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", 0, {}, True)
        print("   [OK] Game DVR / captura en segundo plano desactivados")

        # Preferencia GPU dedicada (RX 6600) -> GpuPreference=2
        exes = candidate_game_exes()
        gpu_key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        for exe in sorted(exes):
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, gpu_key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, "GpuPreference=2;")
                print(f"   [OK] GPU Alto rendimiento: {os.path.basename(exe)}")
            except Exception as e:
                print(f"   [AVISO] GPU {exe}: {e}")
        if not exes:
            print("   [INFO] No se encontraron .exe de GameLoop aún; abre GameLoop y aplica de nuevo.")
    else:
        exes = candidate_game_exes()
        print(f"   -> Se cambiaría a plan Alto rendimiento (actual guardado: {current_plan})")
        print(f"   -> Se desactivaría Game DVR")
        print(f"   -> Se fijaría RX 6600 para {len(exes)} ejecutable(s) detectado(s)")


# ---------------------------------------------------------------------------
# Gestión de procesos
# ---------------------------------------------------------------------------
def is_protected(name: str) -> bool:
    low = (name or "").lower()
    return any(low == p or low.startswith(p + ".") for p in PROTECTED_PATTERNS)


def optimize_processes(state: dict, apply: bool, affinity: list[int], allow_suspend: bool):
    print("\n[PROCESOS] Priorizando motor del juego y liberando recursos...")

    suspended = state.setdefault("suspended", [])
    suspended_pids = {item["pid"] for item in suspended}
    deprioritized = state.setdefault("deprioritized", [])
    deprioritized_pids = {item["pid"] for item in deprioritized}

    game_found = 0
    self_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        try:
            pid = proc.info["pid"]
            name = proc.info["name"] or ""
            ctime = proc.info["create_time"]

            if pid == self_pid or is_protected(name):
                continue

            # 1. Procesos del juego / emulador -> máxima prioridad, nunca suspender
            if match_any(name, GAME_PROC_PATTERNS):
                game_found += 1
                print(f"   [OBJETIVO] [{pid}] {name}")
                if apply:
                    changed = False
                    try:
                        if proc.nice() != psutil.HIGH_PRIORITY_CLASS:
                            proc.nice(psutil.HIGH_PRIORITY_CLASS)
                            changed = True
                        print("      -> Prioridad: HIGH")
                    except psutil.AccessDenied:
                        print("      [AVISO] Acceso denegado en prioridad (¿anti-cheat/proceso protegido?)")
                    except Exception as e:
                        print(f"      [AVISO] Prioridad: {e}")

                    if affinity:
                        try:
                            if proc.cpu_affinity() != affinity:
                                proc.cpu_affinity(affinity)
                                changed = True
                            print(f"      -> Afinidad: LP {affinity}")
                        except psutil.AccessDenied:
                            print("      [AVISO] Acceso denegado en afinidad")
                        except Exception as e:
                            print(f"      [AVISO] Afinidad: {e}")
                    if not changed:
                        print("      [OK] Ya estaba óptimo")
                else:
                    aff_txt = f"LP {affinity}" if affinity else "todos los núcleos"
                    print(f"      -> Se aplicaría HIGH + afinidad {aff_txt}")
                continue

            # 2. Ayudantes secundarios de GameLoop -> BELOW_NORMAL
            if match_any(name, GAMELOOP_LOW_PRIO_PATTERNS):
                if apply:
                    try:
                        proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                        print(f"   [BAJA] [{pid}] {name} -> BELOW_NORMAL")
                    except Exception:
                        pass
                continue

            # 3. Bloatware pesado -> suspender (si está permitido)
            if allow_suspend and match_any(name, SUSPEND_PROC_PATTERNS):
                if pid in suspended_pids:
                    continue
                if apply:
                    try:
                        proc.suspend()
                        suspended.append({"pid": pid, "name": name, "create_time": ctime})
                        suspended_pids.add(pid)
                        print(f"   [SUSPENDIDO] [{pid}] {name}")
                    except psutil.NoSuchProcess:
                        pass
                    except psutil.AccessDenied:
                        print(f"   [AVISO] Sin permisos para suspender [{pid}] {name}")
                    except Exception as e:
                        print(f"   [AVISO] Suspender {name}: {e}")
                else:
                    print(f"   -> Se suspendería: [{pid}] {name}")
                continue

            # 4. Apps pesadas de trabajo/navegación -> IDLE
            if match_any(name, DEPRIORITIZE_PATTERNS):
                if pid in deprioritized_pids:
                    continue
                if apply:
                    try:
                        proc.nice(psutil.IDLE_PRIORITY_CLASS)
                        deprioritized.append({"pid": pid, "name": name, "create_time": ctime})
                        deprioritized_pids.add(pid)
                        print(f"   [IDLE] [{pid}] {name}")
                    except Exception:
                        pass

        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if apply:
        save_json(STATE_FILE, state)
        print(f"   [OK] Estado guardado ({len(suspended)} suspendidos, {len(deprioritized)} en IDLE).")

    if game_found == 0:
        print("   [INFO] No se detectó GLAXBox / GameLoopEmulator / aow_exe. Abre GameLoop/CODM y vuelve a ejecutar.")


def restore_all():
    state = load_json(STATE_FILE, {})
    if not state:
        print("No hay estado guardado para restaurar.")
        return

    print("\n[RESTORE] Reanudando procesos y restaurando prioridades...")

    # 1. Reanudar suspendidos verificando create_time
    resumed = 0
    for item in state.get("suspended", []):
        pid = item["pid"]
        name = item["name"]
        ctime = item.get("create_time")
        try:
            p = psutil.Process(pid)
            if ctime and abs(p.create_time() - ctime) > 1.0:
                continue
            if p.name().lower() == name.lower():
                p.resume()
                print(f"   [REANUDADO] [{pid}] {name}")
                resumed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    # 2. Restaurar prioridad NORMAL de los deprioritizados
    restored_prio = 0
    for item in state.get("deprioritized", []):
        pid = item["pid"]
        name = item["name"]
        ctime = item.get("create_time")
        try:
            p = psutil.Process(pid)
            if ctime and abs(p.create_time() - ctime) > 1.0:
                continue
            if p.name().lower() == name.lower():
                p.nice(psutil.NORMAL_PRIORITY_CLASS)
                restored_prio += 1
        except Exception:
            continue

    # 3. Restaurar plan de energía original
    orig_plan = state.get("original_power_plan")
    if orig_plan:
        run_cmd(f"powercfg /setactive {orig_plan}")
        print(f"   [OK] Plan de energía restaurado: {orig_plan}")

    try:
        STATE_FILE.unlink()
    except Exception:
        pass
    print(f"Restauración completada: {resumed} procesos reanudados, {restored_prio} prioridades restauradas.")


# ---------------------------------------------------------------------------
# Auditoría
# ---------------------------------------------------------------------------
def check_virtualization() -> str:
    try:
        out = run_cmd("systeminfo").stdout
        for line in out.splitlines():
            if "Hyper-V" in line or "Virtualización" in line:
                return line.strip()
    except Exception:
        pass
    return "No determinada"


def audit_system():
    print("=" * 68)
    print("  CODM Turbo Optimizer v1.0  ·  Auditoría del sistema")
    print("=" * 68)
    vm = psutil.virtual_memory()
    print(
        f"Sistema: {psutil.cpu_count(logical=False)}C / {psutil.cpu_count(logical=True)}T · "
        f"{vm.total / 1024**3:.1f} GB RAM (Disponible: {vm.available / 1024**3:.1f} GB)"
    )
    print(f"Plan de energía actual: {get_active_power_plan()}")
    print(f"Virtualización: {check_virtualization()}")

    # Prueba de procesos del juego activos
    active_games = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            if match_any(p.info["name"] or "", GAME_PROC_PATTERNS):
                active_games.append((p.info["pid"], p.info["name"]))
        except Exception:
            continue
    if active_games:
        print("Procesos del juego detectados ahora mismo:")
        for pid, name in active_games:
            print(f"  [{pid:>6}] {name}")
    else:
        print("Procesos del juego: ninguno en ejecución (abre GameLoop/CODM para detectarlos).")

    # Top 8 procesos por CPU (muestreo de 0.4s)
    procs = {}
    for p in psutil.process_iter(["pid", "name"]):
        try:
            p.cpu_percent(None)
            procs[p.pid] = p
        except Exception:
            pass
    time.sleep(0.4)
    rows = []
    for pid, p in procs.items():
        try:
            cpu = p.cpu_percent(None)
            mem = p.memory_info().rss / 1024**2
            rows.append((cpu, mem, pid, p.name()))
        except Exception:
            continue
    rows.sort(reverse=True)
    print("\nTop 8 procesos por CPU en este instante:")
    for cpu, mem, pid, name in rows[:8]:
        print(f"  {cpu:5.1f}% CPU | {mem:7.1f} MB | [{pid:>6}] {name}")
    print()


# ---------------------------------------------------------------------------
# Modo Watchdog
# ---------------------------------------------------------------------------
def watch_mode(args, affinity: list[int]):
    print("\n[MODO WATCH] Vigilando GameLoop cada 3 segundos. Pulsa Ctrl+C para salir.")
    print("Al salir, ejecuta: python codm_turbo_optimizer.py --restore\n")
    applied_for_pids = set()
    reg_done = False
    state = load_json(STATE_FILE, {})
    reg_backup = load_reg_backup()

    try:
        while True:
            current_game_pids = set()
            for p in psutil.process_iter(["pid", "name"]):
                try:
                    if match_any(p.info["name"] or "", GAME_PROC_PATTERNS):
                        current_game_pids.add(p.info["pid"])
                except Exception:
                    continue

            need_apply = bool(current_game_pids - applied_for_pids)
            if need_apply or not reg_done:
                print(f"[{time.strftime('%H:%M:%S')}] Cambio detectado en procesos del juego. Aplicando...")
                if not reg_done and not args.no_network:
                    optimize_network(reg_backup, apply=True)
                    save_reg_backup(reg_backup)
                    reg_done = True
                optimize_gpu_and_power(state, apply=True)
                optimize_processes(
                    state,
                    apply=True,
                    affinity=affinity,
                    allow_suspend=not args.no_suspend,
                )
                applied_for_pids = current_game_pids
                print(f"[{time.strftime('%H:%M:%S')}] Optimización aplicada a {len(applied_for_pids)} proceso(s) del juego.\n")
            time.sleep(3)
    except KeyboardInterrupt:
        print("\n[WATCH] Detenido por el usuario. Ejecuta --restore al terminar de jugar.")


# ---------------------------------------------------------------------------
# Main / CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="CODM Turbo Optimizer v1.0 (Ban-Safe)")
    parser.add_argument("--apply", action="store_true", help="Aplicar Modo Turbo")
    parser.add_argument("--watch", action="store_true", help="Aplicar y vigilar para auto-optimizar")
    parser.add_argument("--restore", action="store_true", help="Reanudar procesos y restaurar prioridades/plan energía")
    parser.add_argument("--revert-reg", action="store_true", help="Revertir tweaks de registro")
    parser.add_argument("--full-restore", action="store_true", help="--restore + --revert-reg")
    parser.add_argument("--all-cores", action="store_true", help="Usar todos los hilos (no restringir afinidad)")
    parser.add_argument("--no-network", action="store_true", help="Omitir tweaks de red/registro")
    parser.add_argument("--no-suspend", action="store_true", help="No suspender bloatware")
    args = parser.parse_args()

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
        print("ERROR: Debes abrir PowerShell como Administrador.")
        print("Cierra y abre 'Windows PowerShell' con clic derecho -> Ejecutar como administrador.")
        sys.exit(1)

    affinity = [] if args.all_cores else DEFAULT_AFFINITY

    if args.watch:
        watch_mode(args, affinity)
        return

    audit_system()

    if not args.apply:
        print("MODO SIMULACIÓN (Dry Run). Usa --apply como Administrador para aplicar cambios.")
        reg_backup = load_reg_backup()
        state = load_json(STATE_FILE, {})
        if not args.no_network:
            optimize_network(reg_backup, apply=False)
        optimize_gpu_and_power(state, apply=False)
        optimize_processes(state, apply=False, affinity=affinity, allow_suspend=not args.no_suspend)
        return

    # Aplicación real
    state = load_json(STATE_FILE, {})
    if not args.no_network:
        reg_backup = load_reg_backup()
        optimize_network(reg_backup, apply=True)
        save_reg_backup(reg_backup)
    optimize_gpu_and_power(state, apply=True)
    optimize_processes(state, apply=True, affinity=affinity, allow_suspend=not args.no_suspend)

    print("\nModo Turbo aplicado.")
    print("Al terminar de jugar, ejecuta:")
    print("   python codm_turbo_optimizer.py --restore")
    print("Y si quieres revertir también los tweaks de registro/red:")
    print("   python codm_turbo_optimizer.py --revert-reg")


if __name__ == "__main__":
    main()