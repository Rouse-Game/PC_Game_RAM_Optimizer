"""
Prototipo v0.2 — Optimizador de entorno para GameLoop / CODM
Cambios vs v0.1:
  - Patrones ajustados: SOLO GameLoopEmulator y aow_exe (el runtime del juego)
  - Verificación de privilegios de Administrador al inicio
  - Reporte claro de procesos ignorados a propósito
"""
import sys
import ctypes
import psutil

# --- Solo lo que realmente importa ---
PATTERNS = ["gameloopemulator", "aow_exe"]

# Procesos de GameLoop que IGNORAMOS deliberadamente (UI/servicios)
IGNORED = [
    "gameloop.exe",
    "gameloopservice.exe",
    "gameloopdldsvr.exe",
    "gameloopassistant.exe",
    "gameloopvfs.exe",
]

# Ryzen 5 2600 (6C/12T): LP 0-1 para el SO, LP 2-11 para el emulador
TARGET_AFFINITY = list(range(2, 12))
APPLY = "--apply" in sys.argv

PRIORITY_NAMES = {
    psutil.IDLE_PRIORITY_CLASS:         "IDLE",
    psutil.BELOW_NORMAL_PRIORITY_CLASS: "BELOW_NORMAL",
    psutil.NORMAL_PRIORITY_CLASS:       "NORMAL",
    psutil.ABOVE_NORMAL_PRIORITY_CLASS: "ABOVE_NORMAL",
    psutil.HIGH_PRIORITY_CLASS:         "HIGH",
    psutil.REALTIME_PRIORITY_CLASS:     "REALTIME",
}


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def fmt_priority(value):
    return PRIORITY_NAMES.get(value, str(value))


def main():
    admin = is_admin()
    print("=" * 60)
    print(f"  CODM Optimizer · Prototipo v0.2  [{'APPLY' if APPLY else 'DRY RUN'}]")
    print("=" * 60)
    print(f"Modo Administrador: {'✅ SÍ' if admin else '❌ NO'}")
    if APPLY and not admin:
        print("\n⚠️  Estás en modo --apply pero SIN privilegios de Administrador.")
        print("   Cierra esta ventana y abre PowerShell como Administrador.")
        print("   (Clic derecho en PowerShell → 'Ejecutar como administrador')")
        return

    vm = psutil.virtual_memory()
    print(f"Sistema: {psutil.cpu_count(logical=False)}C / "
          f"{psutil.cpu_count(logical=True)}T · "
          f"{vm.total / 1024**3:.1f} GB RAM")
    print(f"Afinidad objetivo: LP {TARGET_AFFINITY}\n")

    targets, ignored = [], []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info["name"] or "").lower()
            if any(p in name for p in PATTERNS):
                targets.append(proc)
            elif any(p in name for p in IGNORED):
                ignored.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if ignored:
        print(f"ℹ️  Ignorados a propósito ({len(ignored)}): "
              + ", ".join(p.name() for p in ignored) + "\n")

    if not targets:
        print("⚠️  No se encontró GameLoopEmulator.exe ni aow_exe.exe.")
        print("   Abre GameLoop y ejecuta CODM, luego vuelve a correr el script.\n")
        return

    print(f"Objetivos a optimizar ({len(targets)}):\n")

    for proc in targets:
        print(f"[{proc.pid:>6}] {proc.name()}")
        try:
            prio = proc.nice()
            aff = proc.cpu_affinity()
            print(f"   prioridad actual : {fmt_priority(prio)}")
            print(f"   afinidad actual  : {aff}")

            changed = False
            if prio != psutil.HIGH_PRIORITY_CLASS:
                if APPLY:
                    proc.nice(psutil.HIGH_PRIORITY_CLASS)
                print(f"   → prioridad    : {fmt_priority(prio)} → HIGH"
                      f"{'' if APPLY else '  (simulado)'}")
                changed = True

            if aff != TARGET_AFFINITY:
                if APPLY:
                    proc.cpu_affinity(TARGET_AFFINITY)
                print(f"   → afinidad     : {aff} → {TARGET_AFFINITY}"
                      f"{'' if APPLY else '  (simulado)'}")
                changed = True

            if not changed:
                print("   ✓ ya estaba óptimo")

        except psutil.AccessDenied:
            print("   ⚠️  Acceso denegado — ¿ejecutaste como Administrador?")
        except Exception as e:
            print(f"   ⚠️  {e}")
        print()

    print("✅ Listo.")


if __name__ == "__main__":
    main()