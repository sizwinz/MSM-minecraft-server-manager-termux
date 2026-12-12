<div align="center">

<img src="assets/MSM.svg" alt="MSM - Minecraft Server Manager" width="144" />

# MSM - Minecraft Server Manager

**Cross-platform terminal suite for deploying, supervising, and tunneling Minecraft servers.**

*Multi-OS Runtime • Process Backend Abstraction • Upstream API Provisioning • Playit & Ngrok Bridging • SQLite Telemetry*

<br/>

[![Version](https://img.shields.io/badge/version-6.0-6baa65?style=flat-square)](core/constants.py)
[![Python](https://img.shields.io/badge/python-3.10%2B-3b82f6?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20Termux%20%7C%20Windows%20%7C%20macOS%20%7C%20WSL%20%7C%20FreeBSD-ea580c?style=flat-square)](#platform-support-matrix)
[![CI](https://img.shields.io/github/actions/workflow/status/sizwinz/MSM-minecraft-server-manager-termux/ci.yml?branch=main&style=flat-square&label=ci)](https://github.com/sizwinz/MSM-minecraft-server-manager-termux/actions/workflows/ci.yml)
[![Code Style](https://img.shields.io/badge/code%20style-black-18181b?style=flat-square)](https://github.com/psf/black)
[![License](https://img.shields.io/badge/license-MIT-475569?style=flat-square)](LICENSE)

<br/>

<table>
  <tr>
    <th align="center">Desktop (Windows Terminal)</th>
    <th align="center">Mobile (Android Termux)</th>
  </tr>
  <tr>
    <td align="center" valign="middle">
      <img src="assets/msm-windows.png" alt="MSM v6.0 on Windows Terminal" width="560" />
    </td>
    <td align="center" valign="middle">
      <img src="assets/msm-termux.png" alt="MSM v6.0 on Android Termux" width="210" />
    </td>
  </tr>
</table>

<br/>

[Overview](#overview) ·
[Platforms](#platform-support-matrix) ·
[Flavors](#supported-server-flavors) ·
[Compatibility](#runtime-compatibility) ·
[Install](#installation) ·
[CLI Reference](#cli-reference) ·
[Architecture](#architecture) ·
[Configuration](#configuration-reference) ·
[Development](#development-and-verification)

</div>

---

## Overview

**MSM** is a zero-GUI, Python 3.10+ terminal management suite built to install, run, monitor, back up, and expose Minecraft server instances across desktop, server, and mobile environments: from **Android (Termux)** to **Linux**, **Windows 10/11**, **macOS**, **WSL1/WSL2**, and **FreeBSD**.

### Core Capabilities

- **Upstream Binary Provisioning**: Pulls official builds, loaders, and checksums from PaperMC Fill v3 (`paper`, `folia`), Purpur v2, Mojang Version Manifest v2 (`vanilla`), FabricMC Meta, QuiltMC Meta (with isolated multi-stage installer cleanup), and GitHub Releases (`PocketMine-MP`).
- **Process Backend Abstraction**: Abstracts lifecycle control across GNU `screen` sessions (with interactive attach), headless `native_posix` process groups, and `windows` process trees tracked via `.msm.process.json` and `.msm.pid`.
- **Strict Runtime Gating**: Enforces Minecraft-to-Java major-version compatibility (`8`, `17`, `21`, `25`) and verifies PocketMine-MP PHP builds for Zend Thread Safety (ZTS) and `pmmpthread` (including automatic `pmmp/PHP-Binaries` downloads and Termux `glibc-runner`/`grun` support).
- **Dual Public Tunneling**: Integrates `playit.gg` (browser-claim polling, automated API mapping, TCP/UDP support, and diagnostics) alongside `ngrok` (isolated per-server local inspection APIs, auto-download, and TCP forwarding).
- **Atomic State and Safe Backups**: Uses atomic `.tmp` configuration swaps with schema v2 migration, SQLite WAL telemetry (`msm.db`), RCON-coordinated live world saves (`save-off` / `save-all flush` / `save-on`), and Zip-Slip/symlink-safe archive extraction (`safe_extract_zip`, `safe_extract_tar`).

---

## Platform Support Matrix

| Platform | Target Environments and Architectures | Process Backend | Console and Command Control | Java Provisioning | PocketMine-MP PHP |
|---|---|---|---|---|---|
| **Linux** | Debian, Ubuntu, Arch, Fedora, Alpine, openSUSE, Void (`x86_64`, `arm64`, `armv7`) | `screen` (default if installed) or `native_posix` | Screen attach + live log tail + RCON | Adoptium JRE (`8`, `17`, `21`, `25`); OpenJDK `apk` packages on Alpine | Auto-provisioned ZTS PHP (`x86_64`, `arm64`) |
| **Android (Termux)** | Termux on Android 7+ (`arm64`, `armv7`, `x86_64`) | `screen` (default if installed) or `native_posix` | Screen attach + live log tail + RCON | Termux `pkg` (`openjdk-17`, `openjdk-21`, `openjdk-25`) | Termux `pkg` or `pmmp/PHP-Binaries` (`glibc-runner`/`grun` on `x86_64`) |
| **Windows** | Windows 10 and 11 (`x86_64`, `arm64`) | `windows` | Live log tail + RCON | Adoptium / `winget` / `PATH` | Auto-provisioned (`x86_64`); manual ZTS PHP on `arm64` |
| **macOS** | macOS 12+ (Intel `x86_64`, Apple Silicon `arm64`) | `native_posix` (default) or `screen` | Live log tail + RCON (+ Screen attach if installed) | Adoptium JRE / Homebrew | Auto-provisioned ZTS PHP (`arm64`, `x86_64`) |
| **WSL** | Ubuntu, Debian, Arch on WSL1 / WSL2 | `screen` or `native_posix` | Screen attach + live log tail + RCON | Adoptium JRE / distro packages | Auto-provisioned ZTS PHP (`x86_64`, `arm64`) |
| **FreeBSD** | FreeBSD 13+ (`amd64`, `aarch64`) | `native_posix` (default) or `screen` | Live log tail + RCON (+ Screen attach if installed) | FreeBSD `pkg` (`openjdk17`, `openjdk21`) | Custom ZTS + `pmmpthread` build required |

> [!NOTE]
> Automated CI validates the test suite on Ubuntu, Windows, and macOS (Python 3.10-3.13) and runs `install.sh` smoke installs in Alpine, Debian, and Arch containers. Physical Android/Termux and FreeBSD hardware coverage requires live device runs.

> [!IMPORTANT]
> Headless `native_posix` and `windows` backends do not retain a live `stdin` pipe; MSM automatically provisions local RCON (`127.0.0.1:25575`) to dispatch console commands and graceful `stop` signals. PocketMine-MP command input requires GNU `screen` or an independent RCON integration. Windows cleanup uses `psutil` recursive process-tree traversal rather than Job Objects.

---

## Supported Server Flavors

| Flavor | Runtime | Default Port | Min RAM | Snapshots | Upstream Binary Source |
|---|---|---|---|---|---|
| **PaperMC** | Java | `25565` (TCP) | 512 MB | Yes | PaperMC Fill v3 API (`fill.papermc.io/v3/projects/paper`) with SHA-256 verification |
| **Purpur** | Java | `25565` (TCP) | 512 MB | No | Purpur v2 API (`api.purpurmc.org/v2/purpur`) |
| **Folia** | Java | `25565` (TCP) | 1024 MB | No | PaperMC Fill v3 API (`fill.papermc.io/v3/projects/folia`) with SHA-256 verification |
| **Vanilla** | Java | `25565` (TCP) | 512 MB | Yes | Mojang Version Manifest v2 (`piston-meta.mojang.com`) with SHA-1 and size verification |
| **Fabric** | Java | `25565` (TCP) | 768 MB | Yes | FabricMC Meta v2 (`meta.fabricmc.net/v2/versions`) loader + server JAR |
| **Quilt** | Java | `25565` (TCP) | 768 MB | Yes | QuiltMC Meta v3 (`meta.quiltmc.org/v3/versions`) via isolated multi-stage installer |
| **PocketMine-MP** | PHP | `19132` (UDP) | 256 MB | Yes | GitHub Releases (`pmmp/PocketMine-MP`) official `.phar` |

---

## Runtime Compatibility

### Java Compatibility Matrix

MSM inspects `java -version` across custom `java_homes`, system `PATH`, and platform JDK directories, enforcing strict version rules before launch (`utils/system.py`):

| Minecraft Version | Required Java | Compatibility Policy |
|---|---|---|
| `<= 1.16.5` | **Java 8** | **Strict exact match only.** Java 17, 21, and 25 are rejected because legacy internal reflection breaks. |
| `1.17` to `1.20.4` | **Java 17** | **Java 17 preferred.** Java 21 or 25 permitted as a fallback with warning. Java 8 is rejected. |
| `1.20.5` to `25.x` | **Java 21** | **Java 21 preferred.** Java 25 permitted as a fallback with warning. Java 17 and older are rejected. |
| `>= 26.x` | **Java 25** | **Strict exact match.** Older Java runtimes are rejected. |

### PocketMine-MP PHP Requirements

- PocketMine-MP 5.x requires **PHP 8.2+ compiled with ZTS (Zend Thread Safety) and the `pmmpthread` extension** (plus `yaml` support). Standard NTS system PHP packages will fail validation and are rejected.
- On supported architectures, MSM automatically searches `php_path`, `<server>/bin/`, `COMMON_PHP_BASES`, and `PATH`, and can download prebuilt archives from `pmmp/PHP-Binaries` into the platform `php_dir`.
- On Termux `x86_64`, prebuilt `pmmp/PHP-Binaries` require `glibc-runner` (`pkg install glibc-repo -y && pkg install glibc-runner -y`) or a `proot-distro` Linux environment.

---

## Installation

### Linux, macOS, FreeBSD, and Termux (Android)

```bash
curl -fsSL https://raw.githubusercontent.com/sizwinz/MSM-minecraft-server-manager-termux/main/install.sh | bash
```

On minimal Alpine Linux containers that only ship `ash` and `wget`, install `bash` and `curl` first:

```sh
apk add --no-cache bash curl
```

#### Installer Flags and Environment Variables

| Option / Variable | Purpose |
|---|---|
| `-d`, `--dir`, `--install-dir <path>` / `MSM_INSTALL_DIR` | Install into a custom directory (running inside an existing checkout reuses it automatically). |
| `-v`, `--verbose` / `VERBOSE=1` | Stream live command output during installation. |
| `-n`, `--dry-run` / `MSM_INSTALL_DRY_RUN=1` | Preview planned package, Java, clone, and venv actions with zero filesystem mutations. |
| `MSM_INSTALL_LOG=<path>` | Override the installation log file path. |
| `NO_COLOR=1` | Disable ANSI escape sequences in installer and MSM output. |

Re-running `install.sh` reuses valid checkouts and Python virtual environments without touching server data or `config.json`. Optional packages (such as `playit` or `php-cli`) emit warnings without aborting setup, and fatal errors print the failed step, log path, and recent log lines.

### Windows 10 and 11 (PowerShell)

```powershell
irm https://raw.githubusercontent.com/sizwinz/MSM-minecraft-server-manager-termux/main/install.ps1 | iex
```

`install.ps1` verifies Python 3.10+, Git, and Java availability, provisions `.venv`, installs `requirements.txt`, and generates `msm.cmd` and `msm.ps1` launchers in `%USERPROFILE%\MSM-minecraft-server-manager-termux` (or the current checkout directory).

<details>
<summary>Manual Installation (All Platforms)</summary>

```bash
git clone https://github.com/sizwinz/MSM-minecraft-server-manager-termux.git
cd MSM-minecraft-server-manager-termux

python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python msm.py
```

</details>

---

## CLI Reference

### Entry-Point Flags

| Command | Behavior |
|---|---|
| `python msm.py` | Launch the interactive server picker and HUD. |
| `python msm.py --diagnostics` (or `-d`) | Print host detection, storage paths, and `PlatformCapabilities` as JSON and exit. |
| `python msm.py --debug` (or `-v`) | Start the interactive CLI with verbose `DEBUG` terminal logging enabled. |

### Interactive HUD Controls and Commands

| Shortcut / Command | Action |
|---|---|
| `1` / `start` / `stop` | Start the active server or perform a graceful stop (RCON/Screen `stop`, escalating to terminate/kill). |
| `2` / `console` / `logs` | Open live log tail viewer with inline command send (`s`) and GNU Screen attach (`a`). |
| `3` / `restart` | Gracefully stop and restart the active server. |
| `4` / `kill` | Force-terminate the server process tree immediately. |
| `5` / `tunnels` | Open the Tunnel Manager (`playit.gg` claim/mapping wizard, `ngrok` wizard, diagnostics, protocol/host settings). |
| `6` / `properties` | Quick-toggle top `server.properties` keys (`online-mode`, `pvp`, `difficulty`, `gamemode`, `white-list`, `max-players`, `view-distance`, `motd`) or set custom `key=value`. |
| `7` / `backups` | Create manual world backups, list/restore/delete ZIP archives, and configure scheduled auto-backup intervals. |
| `s` / `switch` | Switch active server context (`use <name>` or `use <index>` also works directly). |
| `n` / `new` | Launch the server creation wizard (flavor, version/snapshot selection, RAM, port, EULA). |
| `d` / `delete` | Permanently delete the active server directory and configuration after `DELETE` confirmation. |
| `cmd <command>` / `rcon <command>` | Dispatch a server console command immediately via RCON or GNU Screen. |
| `set <key>=<value>` | Update a key in `server.properties` and sync `config.json` from the prompt. |
| `q` / `quit` / `exit` | Exit MSM (optionally leaving running servers active in the background). |

<details>
<summary>Example Output: <code>python msm.py --diagnostics</code></summary>

```json
{
  "system": "Windows",
  "os_type": "windows",
  "variant": "standard",
  "architecture": "x86_64",
  "raw_arch": "amd64",
  "release": "11",
  "python_version": "3.14.10",
  "is_wsl": false,
  "wsl_version": null,
  "is_termux": false,
  "is_windows": true,
  "is_macos": false,
  "is_linux": false,
  "is_freebsd": false,
  "package_manager": "winget",
  "terminal_interactive": false,
  "supports_ansi_colors": false,
  "supports_unicode_glyphs": true,
  "terminal_width": 60,
  "capabilities": {
    "supported_backends": [
      "windows"
    ],
    "default_backend": "windows",
    "supports_screen": false,
    "supports_posix_signals": false,
    "supports_windows_process_groups": true,
    "supports_job_objects": false,
    "supports_java_provisioning": true,
    "supports_pocketmine_binary": true,
    "supports_file_permissions": false,
    "supports_rcon": true,
    "supported_tunnels": [
      "playit",
      "ngrok"
    ],
    "supports_console_attachment": false,
    "notes": [
      "Windows native process backend active.",
      "Console attach unsupported on Windows without screen."
    ]
  }
}
```

</details>

---

## Architecture

### System Flow

```text
+-----------------------------------------------------------------------------+
|                          msm.py  ->  ui/cli.py                              |
|        Interactive HUD, Wizards, Live Log Tail, --diagnostics / --debug     |
+--------------------------------------+--------------------------------------+
                                       |
                                       v
+-----------------------------------------------------------------------------+
|                              RuntimeManager                                 |
|             Manages isolated ServerInstance objects per server              |
+--------------------------------------+--------------------------------------+
                                       |
        +------------------------------+------------------------------+
        |                              |                              |
        v                              v                              v
+---------------+             +-----------------+             +---------------+
| FlavorAdapter |             | ProcessManager  |             | Tunnel Layer  |
| paper, purpur,|             | ScreenBackend   |             | playit.gg API |
| folia, vanilla|             | NativePosix     |             | + daemon      |
| fabric, quilt,|             | WindowsBackend  |             | ngrok + local |
| pocketmine    |             | (.msm.pid /     |             | inspect API   |
+---------------+             |  .msm.process)  |             +---------------+
                              +--------+--------+
                                       |
         +-----------------------------+-----------------------------+
         |                             |                             |
         v                             v                             v
+-----------------+           +-----------------+           +-----------------+
| Monitor Thread  |           | Auto-Restart    |           | Backup Thread   |
| (60s CPU/RAM -> |           | Thread (crash   |           | (RCON flush +   |
|  msm.db)        |           |  recovery)      |           |  safe ZIP)      |
+--------+--------+           +-----------------+           +--------+--------+
         |                                                           |
         +-----------------------------+-----------------------------+
                                       |
                                       v
+-----------------------------------------------------------------------------+
|                    ConfigManager  +  DatabaseManager  +  PathService        |
|    config.json (Atomic swap, v2)  |  msm.db (SQLite WAL)  |  msm.log        |
+-----------------------------------------------------------------------------+
```

### Repository Structure

```text
MSM-minecraft-server-manager-termux/
├── msm.py              # CLI entry point
├── core/               # RuntimeManager, ServerInstance, ConfigManager, constants
│   └── adapters/       # Flavor-specific install/validate/launch adapters
├── platforms/          # OS/arch/WSL/Termux detection, capability flags, PathService
├── process/            # ProcessBackend abstraction (screen, native_posix, windows)
├── db/                 # SQLite WAL persistence (sessions, metrics, backups, errors)
├── ui/                 # Terminal HUD, menus, ANSI colors, ASCII/NO_COLOR fallback
├── utils/              # HTTP catalogs, RCON, Playit/Ngrok, ZIP/TAR safety, Java/PHP checks
├── tests/              # Pytest regression and integration test suite
├── install.sh          # Cross-platform POSIX installer (Linux, Termux, macOS, FreeBSD)
└── install.ps1         # Windows PowerShell installer + msm.cmd / msm.ps1 launchers
```

---

## Configuration Reference

### Platform Storage Layout (`PathService`)

| Platform | Config and Credentials | Server Data and Database | Logs and Cache |
|---|---|---|---|
| **Termux (Android)** | `~/.config/msm/` | `~/minecraft-<name>/`, `~/.config/msm/msm.db` | `~/.config/msm/msm.log`, `~/.config/msm/cache/` |
| **Linux / WSL / FreeBSD** | `$XDG_CONFIG_HOME/msm/` (fallback `~/.config/msm/`) | `~/minecraft-<name>/` (or `$XDG_DATA_HOME/msm/servers/<name>/`), `~/.local/share/msm/msm.db` | `~/.local/share/msm/logs/msm.log`, `~/.cache/msm/` |
| **Windows** | `%APPDATA%\MSM\config.json` | `%LOCALAPPDATA%\MSM\servers\<name>\`, `msm.db` | `%LOCALAPPDATA%\MSM\logs\msm.log`, `cache\` |
| **macOS** | `~/Library/Application Support/MSM/config.json` | `~/Library/Application Support/MSM/servers/<name>/` | `~/Library/Logs/MSM/msm.log`, `~/Library/Caches/MSM/` |

Existing legacy `~/.config/msm/` configs and `~/minecraft-<name>/` server directories are detected and preserved automatically across upgrades.

### Key Configuration Fields (`config.json`)

- **Global keys (`DEFAULT_CONFIG`)**: `schema_version` (`2`), `current_server`, `java_homes` (map of major version `"8"`, `"17"`, `"21"`, `"25"` to JDK paths), `php_path`, and `tunnel_defaults`.
- **Per-server keys (`DEFAULT_SERVER_CONFIG`)**: `server_flavor`, `server_version`, `ram_mb` (default `2048`), `process_backend` (`auto`, `screen`, `native_posix`, `windows`), `server_dir`, `auto_restart`, `runtime.launch_arguments`, `backup_settings` (`enabled`, `interval_hours`), `tunnel` (`enabled`, `provider`, `protocol`, `local_host`, `local_port`, `playit_tunnel_id`, `ngrok_config_path`), `rcon`, and `server_settings`.

### Per-Server Runtime Files

Each managed server directory stores ephemeral and provider state alongside world data:

- `.msm.process.json` and `.msm.pid`: Active process metadata and PID ownership verification.
- `.msm.session`: Active SQLite session ID for uptime and crash tracking.
- `.msm.tunnel.pid`, `.msm.<provider>.log`: Isolated tunnel process tracking and logs.
- `.msm.playit.secret`, `.msm.playit.endpoint`, `.msm.ngrok.endpoint`: Per-server tunnel credentials and cached endpoints.

---

## Development and Verification

Install development dependencies (`flake8`, `black`, `pytest`) alongside runtime dependencies:

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
```

Run the CI-equivalent checks before submitting changes:

```bash
# Linting (100-char line limit)
python -m flake8 --jobs=1 .

# Formatting check
python -m black --check .

# Test suite
python -m pytest

# Bytecode syntax and import verification
python -m compileall msm.py core db ui utils tests platforms process
```

When modifying `install.sh`, also validate shell syntax and static analysis:

```bash
bash -n install.sh
shellcheck -S info install.sh
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for architectural invariants, commit conventions, and pull request guidelines.

---

## License

MSM is licensed under the [MIT License](LICENSE).
