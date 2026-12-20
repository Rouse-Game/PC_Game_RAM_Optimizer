# 🎮 PC Game & RAM Optimizer

**Optimizador universal de entorno para juegos nativos de PC y emuladores Android (GameLoop, MuMu, BlueStacks, LDPlayer).**  
Cierra procesos de fondo no esenciales, purga la memoria RAM real (Standby/Modified/Working Sets), prioriza el juego activo, fuerza la GPU dedicada y aplica tweaks de red y energía.  
**100 % ban-safe:** no inyecta memoria, no modifica archivos del juego ni toca anti-cheats.

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?logo=windows)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Version](https://img.shields.io/badge/Version-v8.0-00c853)
![License](https://img.shields.io/badge/License-MIT-green)

---

## ✨ Características principales

### 🎯 Detección automática universal
- **Juegos nativos de PC** (Steam, Epic, Riot, EA, Ubisoft, GOG, Xbox, Battle.net, standalone).
- **Emuladores Android**: GameLoop (CODM, PUBG Mobile, Free Fire), MuMu Player, BlueStacks, LDPlayer.
- **Monitor en segundo plano** que recuerda el juego activo aunque hagas clic en la ventana del optimizador o cambies de ventana.
- Prioriza la ventana en primer plano / ventana grande visible y **no se confunde** con emuladores inactivos en segundo plano.
- Selección manual opcional (`Seleccionar .exe`) y modo `Auto`.

### 🔥 Modo Cierre Total de fondo
- Cierra Chrome, Edge, Firefox, VS Code, Teams, Discord, Epic, uTorrent, MySQL, SQL Server, Apache, Docker, OneDrive, Widgets, SearchHost, WebView2, Xbox/GameInput, backends de emuladores inactivos, etc.
- **3 pasadas** con `psutil.kill()` + `taskkill /F /T /PID` + `taskkill /F /T /IM` para vencer procesos multihilo que se recrean.
- **Protección estricta** de:
  - Núcleo de Windows (`System`, `svchost`, `dwm`, `lsass`, etc.).
  - Drivers de GPU/audio/input y seguridad base.
  - Anti-cheats: EAC, BattlEye, Vanguard, ACE/Tencent Protect, XignCode, GameGuard, FACEIT, ESEA, Denuvo, Ricochet.
  - Lanzadores necesarios según la ruta del juego (Steam, Epic, Riot, EA, Ubisoft, GOG, Xbox, Battle.net).
  - El juego objetivo y su árbol de procesos / carpeta de instalación.

### 🧹 Optimización real de RAM
- Purga **Standby List**, **Low Priority Standby List**, **Modified Page List** y **Working Sets** vía `NtSetSystemInformation` con privilegios elevados.
- Vacía caché de archivos del sistema (`SetSystemFileCacheSize`).
- Recorta Working Sets de procesos de fondo.
- Doble pasada de purga tras cerrar procesos.

### ⚙️ Servicios pesados (independiente del idioma)
- Detiene temporalmente `SysMain` (Superfetch), `WSearch` (Indexador), `DiagTrack` (Telemetría), `MapsBroker`, `RetailDemo`, `Fax`.
- Se restauran al pulsar **Restaurar**.

### 🌐 Red, GPU y Energía
- Deshabilita **Nagle** (`TcpAckFrequency`, `TCPNoDelay`, `TcpDelAckTicks`) en interfaces activas.
- Ajusta `NetworkThrottlingIndex`, `SystemResponsiveness`, `Win32PrioritySeparation`.
- Activa `DisablePagingExecutive` (solo si RAM ≥ 8 GB) y `LargeSystemCache=0`.
- Plan de energía **Alto rendimiento** usando `SCHEME_MIN` (funciona en cualquier idioma de Windows).
- **Game DVR / capturas en segundo plano OFF**.
- Fuerza **GPU dedicada** (`GpuPreference=2`) para el juego y los ejecutables de su emulador/lanzador.
- `ipconfig /flushdns`.

### 🖥️ Interfaz gráfica (Tkinter)
- Tarjeta con el **juego activo detectado** (nombre, tipo, PID, RAM, prioridad, CPU, título de ventana).
- Monitor de **RAM en tiempo real** con barra y GB disponibles.
- Información de hardware: CPU (núcleos/hilos), RAM total, GPU.
- Botón principal **⚡ CERRAR FONDO Y OPTIMIZAR JUEGO + RAM**.
- Botones secundarios: **Limpiar RAM**, **Restaurar servicios/plan**, **Revertir registro**.
- Consola de registro en vivo.
- Opciones configurables:
  - Modo Cierre Total.
  - Optimizar RAM real.
  - Detener servicios pesados.
  - Optimizar red / GPU / energía.
  - Cerrar Explorer (avanzado).
  - Reservar núcleo 0 para Windows (solo CPUs con 8+ hilos).

---

## 💻 Requisitos

| Componente | Requisito |
|---|---|
| SO | Windows 10 / 11 (64 bits) |
| Python | 3.10 o superior |
| Dependencias | `psutil`, `pyinstaller` (solo para compilar `.exe`) |
| Permisos | **Administrador** para aplicar cambios |
| Disco | ~15 MB (`.exe` empaquetado) |

---

## 🚀 Instalación y ejecución

### 1. Clonar el repositorio

```powershell
git clone https://github.com/TU_USUARIO/pc-game-ram-optimizer.git
cd pc-game-ram-optimizer
```

### 2. Crear entorno virtual e instalar dependencias

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install psutil
```

### 3. Ejecutar directamente

```powershell
# Como Administrador (recomendado para que los botones funcionen)
.\.venv\Scripts\python.exe game_ram_optimizer_gui.py
```

### 4. Compilar a `.exe` con UAC automático

```powershell
pip install pyinstaller
python -m PyInstaller --onefile --uac-admin --windowed --name PC_Game_RAM_Optimizer_v8 game_ram_optimizer_gui.py
```

El ejecutable quedará en:

```text
dist\PC_Game_RAM_Optimizer_v8.exe
```

Ábrelo con doble clic desde el Explorador; pedirá permisos de Administrador automáticamente.

---

## 🎮 Uso rápido

1. **Abre tu juego** (nativo de PC o emulador con el juego ya cargado).
2. Abre `PC_Game_RAM_Optimizer_v8.exe` (acepta el UAC).
3. Verifica en la tarjeta superior que se detectó el juego correcto:
   - `Cyberpunk2077.exe (Juego nativo)`
   - `GLAXBox Headless Frontend.exe (Emulador (GameLoop / CODM))`
   - `MuMu Android Device (Emulador (MuMu Player))`
4. Pulsa **⚡ CERRAR FONDO Y OPTIMIZAR JUEGO + RAM**.
5. Juega.
6. Al terminar, pulsa **🔄 Restaurar servicios/plan**.  
   *(Las apps cerradas en Modo Cierre Total deben abrirse de nuevo; guarda tu trabajo antes.)*
7. Opcionalmente, pulsa **↩️ Revertir registro** para restaurar los tweaks de red/memoria.

---

## 🧠 Cómo decide qué cerrar y qué proteger

```
┌──────────────────────────────────────────────────────────────┐
│  1. Objetivo (PID + hijos + carpeta de instalación)          │
│  2. Lanzadores necesarios según ruta del juego (Steam/Epic…) │
│  3. Núcleo de Windows (System32/SystemApps) + drivers        │
│  4. Anti-cheats (EAC, BattlEye, Vanguard, ACE, XignCode…)    │
│  5. Explorer (protegido salvo que marques "Cerrar Explorer") │
└──────────────────────────────────────────────────────────────┘
            ▼
   Todo lo demás fuera de System32 se cierra (Modo Cierre Total)
```

- **Detección**: primero ventana en primer plano; si estás en tu propia app, se mantiene el último juego activo (monitor en segundo plano). Después fallback a ventanas grandes visibles y, solo si no hay juego nativo, a emuladores activos.
- **Cierre**: 3 pasadas con `kill()` + `taskkill /F /T`; si un proceso resiste, se suspende y se recorta su Working Set.

---

## 🌍 Compatibilidad universal

Funciona en **cualquier PC con Windows 10/11 x64**:

| Elemento | Cómo se adapta |
|---|---|
| **CPU** | Detecta núcleos físicos/hilos con `psutil`. La afinidad opcional solo se aplica si hay ≥ 4 hilos y se reserva núcleo 0 solo con ≥ 8 hilos. |
| **RAM** | `DisablePagingExecutive=1` solo si hay ≥ 8 GB; si no, se deja en `0`. |
| **GPU** | `GpuPreference=2` (Alto rendimiento) para cualquier GPU dedicada AMD/NVIDIA/Intel en portátiles híbridos o sobremesa. |
| **Idioma de Windows** | `powercfg /setactive SCHEME_MIN` y servicios vía `sc`/`psutil` sin depender de nombres localizados. |
| **Emuladores** | Familias integradas: GameLoop, MuMu, BlueStacks, LDPlayer. |
| **Lanzadores de juegos** | Protección automática según la ruta: Steam, Epic, Riot, EA, Ubisoft, GOG, Xbox, Battle.net. |
| **Anti-cheats** | Lista integrada y no modificable accidentalmente. |

---

## ⚠️ Limitaciones conocidas y avisos

- **360 Total Security / antivirus con autoprotección**: puede bloquear `TerminateProcess` y `NtSetSystemInformation`.  
  → Añade la carpeta del `.exe` a exclusiones o desactiva temporalmente la autoprotección.
- **Modo Cierre Total cierra aplicaciones sin guardar** (Chrome, VS Code, Teams, etc.). Guarda tu trabajo antes.
- **Cerrar Explorer** oculta el escritorio/barra de tareas hasta que pulses *Restaurar* o se reinicie Explorer.
- **No modifica** archivos de configuración internos del emulador (RAM/núcleos virtuales/motor). Eso se ajusta en la UI de cada emulador.
- **No inyecta memoria** ni modifica el juego. Es **ban-safe**.
- **Solo Windows** (usa Win32 API, Registro, `powercfg`, `sc`, `taskkill`).
- **Servicios detenidos**: si cierras el optimizador sin pulsar *Restaurar*, los servicios (`SysMain`, `WSearch`, `DiagTrack`…) seguirán detenidos hasta que los reinicies manualmente o reinicies Windows.

---

## 🗂️ Estructura del proyecto

```text
pc-game-ram-optimizer/
├── game_ram_optimizer_gui.py   # Aplicación principal (GUI + lógica)
├── README.md                   # Este archivo
├── LICENSE                     # MIT
└── .gitignore
```

Al ejecutarse, crea en la misma carpeta:

```text
optimizer_state.json      # Estado de servicios/procesos para restaurar
backup_registry.json      # Backup de claves de registro modificadas
```

---

## 🛠️ Roadmap

- [ ] Perfiles personalizados por juego (`profiles.json`).
- [ ] Modo CLI (`--apply`, `--restore`, `--revert-reg`, `--game "ruta.exe"`).
- [ ] Monitor de FPS/ping integrado (RTSS/ETW opcional).
- [ ] Watchdog automático: aplicar al detectar arranque de juego.
- [ ] Empaquetado MSI / winget.
- [ ] Traducción a inglés.

---

## 🧪 Solución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| Siempre detecta MuMu/GameLoop y no el juego | Estás haciendo clic en el optimizador y antes se elegía por CPU/RAM | v8.0 usa monitor en segundo plano y ventana en primer plano; actualiza a v8.0. |
| `[BLOQUEADO]` en varios procesos | 360 Total Security u otro antivirus con autoprotección | Añade la carpeta a exclusiones o desactiva la autoprotección. |
| `[RAM] Purga devolvió status=0xc0000022` | Sin privilegios o política bloqueando la API | Ejecuta como Administrador; revisa antivirus. |
| No se cierra Chrome/Edge completamente | Procesos multihilo/WebView2 | v8.0 hace 3 pasadas con `taskkill /F /T`; si persiste, cierra el navegador manualmente. |
| El `.exe` no se abre | PyInstaller `--windowed` oculta errores | Compila sin `--windowed` para ver el error, o ejecuta el `.py` con Python. |
| `pyinstaller no se reconoce` | No está en PATH | Usa `python -m PyInstaller ...`. |
| El juego se cierra al optimizar | Se protegió mal el proceso objetivo | Usa `Seleccionar .exe` o reporta el nombre exacto en Issues. |

---

## 🤝 Contribuir

1. Haz fork del repositorio.
2. Crea una rama: `git checkout -b feature/nueva-funcion`.
3. Commit: `git commit -m "feat: añade ..."`.
4. Push: `git push origin feature/nueva-funcion`.
5. Abre un Pull Request.

---

## 📜 Licencia

MIT © 2025 — Ver [`LICENSE`](LICENSE).

---

## ⚖️ Descargo de responsabilidad

Esta herramienta **no modifica archivos del juego, no inyecta código y no interactúa con anti-cheats**. Solo gestiona procesos de Windows, plan de energía, preferencia de GPU y claves de registro documentadas. El uso de tweaks del sistema es bajo tu propio riesgo; algunos juegos competitivos pueden requerir configuraciones específicas. No está afiliada a Tencent, NetEase, Roblox, Valve, Epic Games ni a ningún desarrollador de juegos.
