from __future__ import annotations

from functools import lru_cache
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "install.sh"


@lru_cache(maxsize=1)
def _working_bash() -> str:
    if os.name == "nt":
        candidates = [
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files\Git\bin\bash.exe",
            shutil.which("bash"),
        ]
    else:
        candidates = [shutil.which("bash")]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            result = subprocess.run(
                [candidate, "-c", "exit 0"],
                check=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                return candidate
        except Exception:
            continue
    pytest.skip("a working bash executable is required for installer dry-run tests")


def _write_stub(bin_dir: Path, name: str, body: str = "") -> None:
    path = bin_dir / name
    script = "#!/bin/sh\n" + (body or "exit 0\n")
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def _build_env(
    fake_bin: Path,
    bash_path: str,
    extra_env: dict[str, str],
    include_system_path: bool = True,
) -> dict[str, str]:
    base_env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    path_parts = [str(fake_bin)]
    if include_system_path:
        sys_path = os.environ.get("PATH", "")
        if sys_path:
            path_parts.append(sys_path)
        if os.name == "nt":
            path_parts.append(str(Path(bash_path).parent))
    env = {
        **base_env,
        "PATH": os.pathsep.join(path_parts),
        **extra_env,
    }
    return env


def _write_sudo_stub(bin_dir: Path, log_path: Path | None = None) -> None:
    log_line = (
        f'printf "sudo %s\\n" "$*" >> "{log_path.as_posix()}"\n' if log_path else ""
    )
    _write_stub(
        bin_dir,
        "sudo",
        log_line + 'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )


def _setup_non_dry_toolchain(
    tmp_path: Path,
    *,
    distro: str = "alpine",
    python_version: str = "3.12.0",
    venv_fail: bool = False,
    dep_fail_code: int = 0,
    playit_fail: bool = False,
) -> tuple[Path, Path, Path, Path]:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    remote_repo = tmp_path / "remote-repo"
    remote_repo.mkdir(exist_ok=True)
    (remote_repo / "msm.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    (remote_repo / "requirements.txt").write_text(
        "psutil>=5.9\nrequests>=2.31\n", encoding="utf-8"
    )
    call_log = tmp_path / "calls.log"
    install_log = tmp_path / "install.log"

    for command in (
        "apt-cache",
        "tar",
        "gpg",
        "pacman",
        "yum",
        "zypper",
        "xbps-install",
        "brew",
    ):
        _write_stub(fake_bin, command)

    if distro == "debian":
        _write_stub(
            fake_bin,
            "curl",
            'printf "curl %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
            + ("exit 22\n" if playit_fail else "exit 0\n"),
        )
        _write_stub(fake_bin, "playit", "" if not playit_fail else "")
        if playit_fail and (fake_bin / "playit").exists():
            (fake_bin / "playit").unlink()
        _write_stub(
            fake_bin,
            "tee",
            'printf "tee %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\ncat >/dev/null\n',
        )
    else:
        _write_stub(fake_bin, "curl")

    dep_fail_body = f'printf "{distro}-pkg %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n' + (
        f"exit {dep_fail_code}\n" if dep_fail_code else "exit 0\n"
    )
    _write_stub(
        fake_bin,
        "apk",
        'printf "apk %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        'if [ "$1" = "add" ] && [ "${MSM_TEST_DEP_FAIL:-0}" -ne 0 ]; then\n'
        '  echo "ERROR: simulated apk failure" >&2\n'
        '  exit "${MSM_TEST_DEP_FAIL}"\n'
        "fi\n",
    )
    _write_stub(
        fake_bin,
        "apt-get",
        'printf "apt-get %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        'if [ "$1" = "install" ] && [ "${MSM_TEST_DEP_FAIL:-0}" -ne 0 ]; then\n'
        '  echo "E: simulated apt failure" >&2\n'
        '  exit "${MSM_TEST_DEP_FAIL}"\n'
        "fi\n",
    )
    _write_stub(fake_bin, "dnf", dep_fail_body)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_sudo_stub(fake_bin, call_log)
    _write_stub(
        fake_bin,
        "git",
        'printf "git %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        'if [ "$1" = "clone" ]; then\n'
        "  shift\n"
        '  dest=""\n'
        '  for a in "$@"; do dest="$a"; done\n'
        '  mkdir -p "$dest"\n'
        '  cp -R "$MSM_TEST_FAKE_REPO"/. "$dest"/\n'
        "fi\n",
    )

    major, minor, *_ = python_version.split(".")
    py_ok = (int(major), int(minor)) >= (3, 10)
    _write_stub(
        fake_bin,
        "python3",
        'printf "python3 %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        'if [ "$1" = "--version" ]; then\n'
        f'  printf "Python {python_version}\\n"\n'
        "  exit 0\n"
        "fi\n"
        'if [ "$1" = "-c" ]; then\n'
        f"  exit {0 if py_ok else 1}\n"
        "fi\n"
        'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then\n'
        '  dest=""\n'
        '  for a in "$@"; do dest="$a"; done\n'
        + (
            '  mkdir -p "$dest"\n'
            '  touch "$dest/partial"\n'
            '  echo "Error: ensurepip unavailable" >&2\n'
            "  exit 7\n"
            if venv_fail
            else '  mkdir -p "$dest/bin"\n'
            "  cat > \"$dest/bin/python\" <<'EOF'\n"
            "#!/bin/sh\n"
            'printf "venv-python %s (cwd=%s)\\n" "$*" "$(pwd)" >> "$MSM_TEST_CALL_LOG"\n'
            "exit 0\n"
            "EOF\n"
            '  chmod +x "$dest/bin/python"\n'
        )
        + "fi\n",
    )
    return fake_bin, remote_repo, call_log, install_log


def _run_installer(
    tmp_path: Path,
    fake_bin: Path,
    extra_env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    bash = _working_bash()
    install_dir = tmp_path / "MSM-minecraft-server-manager-termux"
    install_dir.mkdir(exist_ok=True)
    (install_dir / "msm.py").write_text("", encoding="utf-8")
    (install_dir / "requirements.txt").write_text("", encoding="utf-8")
    include_sys = "PATH" not in extra_env
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "1",
            "MSM_INSTALL_DIR": str(install_dir),
            **extra_env,
        },
        include_system_path=include_sys,
    )
    return subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_termux_install_does_not_require_sudo_or_use_apt_get(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("pkg", "git", "python", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '10070\\n'\n")

    result = _run_installer(
        tmp_path, fake_bin, {"PREFIX": "/data/data/com.termux/files/usr"}
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert "pkg update -y" in result.stdout
    assert "pkg upgrade -y" in result.stdout
    assert (
        "pkg install -y python git screen php python-psutil tur-repo playit"
    ) in result.stdout
    assert "sudo" not in result.stdout
    assert "apt-get" not in result.stdout


def test_debian_install_uses_sudo_only_for_system_packages(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in (
        "apt-get",
        "apt-cache",
        "curl",
        "gpg",
        "tee",
        "git",
        "python3",
        "chmod",
    ):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )

    result = _run_installer(tmp_path, fake_bin, {"PREFIX": ""})

    assert result.returncode == 0, result.stderr + result.stdout
    assert "sudo apt-get update -y" in result.stdout
    assert (
        "sudo apt-get install -y git screen python3 python3-pip "
        "python3-venv curl gnupg ca-certificates"
    ) in result.stdout
    assert "git clone" not in result.stdout
    assert "sudo git" not in result.stdout
    assert "sudo python" not in result.stdout


def test_installer_reuses_current_checkout(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("pkg", "git", "python", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '10070\\n'\n")
    (tmp_path / "msm.py").write_text("", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("", encoding="utf-8")

    result = _run_installer(
        tmp_path, fake_bin, {"PREFIX": "/data/data/com.termux/files/usr"}
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert "Preparing MSM codebase" in result.stdout
    assert "git clone" not in result.stdout


def test_arch_install_uses_pacman(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("pacman", "curl", "git", "python", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )

    result = _run_installer(tmp_path, fake_bin, {"PREFIX": "", "MSM_DISTRO": "arch"})

    assert result.returncode == 0, result.stderr + result.stdout
    assert "sudo pacman -Sy" in result.stdout
    assert (
        "sudo pacman -S --noconfirm --needed git screen python python-pip curl gnupg"
        in result.stdout
    )


def test_fedora_install_uses_dnf(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("dnf", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )

    result = _run_installer(tmp_path, fake_bin, {"PREFIX": "", "MSM_DISTRO": "fedora"})

    assert result.returncode == 0, result.stderr + result.stdout
    assert "sudo dnf check-update" in result.stdout
    assert (
        "sudo dnf install -y git screen python3 python3-pip curl gnupg" in result.stdout
    )


def test_alpine_install_uses_apk(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("apk", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )

    result = _run_installer(tmp_path, fake_bin, {"PREFIX": "", "MSM_DISTRO": "alpine"})

    assert result.returncode == 0, result.stderr + result.stdout
    assert "sudo apk update" in result.stdout
    assert (
        "sudo apk add --no-cache git screen python3 py3-pip py3-virtualenv "
        "curl gnupg bash tar"
    ) in result.stdout
    assert "apk add --no-cache openjdk21-jre-headless" in result.stdout
    assert "api.adoptium.net" not in result.stdout


def test_freebsd_installs_native_java_instead_of_linux_archive(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("pkg", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )
    result = _run_installer(tmp_path, fake_bin, {"PREFIX": "", "MSM_DISTRO": "freebsd"})
    assert result.returncode == 0, result.stderr + result.stdout
    assert "pkg install -y openjdk21" in result.stdout
    assert "api.adoptium.net" not in result.stdout


def test_suse_install_uses_zypper(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("zypper", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )

    result = _run_installer(tmp_path, fake_bin, {"PREFIX": "", "MSM_DISTRO": "suse"})

    assert result.returncode == 0, result.stderr + result.stdout
    assert "sudo zypper refresh -f" in result.stdout
    assert (
        "sudo zypper install -y git screen python3 python3-pip curl gpg2 tar"
        in result.stdout
    )


def test_macos_install_uses_brew_without_sudo(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("brew", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(
        fake_bin,
        "uname",
        'if [ "$1" = "-s" ]; then echo "Darwin"; else echo "arm64"; fi\n',
    )
    _write_stub(fake_bin, "id", "printf '501\\n'\n")

    result = _run_installer(
        tmp_path,
        fake_bin,
        {"PREFIX": "", "MSM_PLATFORM": "macos", "MSM_DISTRO": "macos"},
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert "Updating Homebrew" in result.stdout
    assert "brew install git screen python" in result.stdout
    assert "sudo" not in result.stdout


def test_unrecognized_distribution_proceeds_with_warning(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("id", "sh", "seq", "uname", "python3", "curl", "git", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")

    result = _run_installer(
        tmp_path,
        fake_bin,
        {"PREFIX": "", "MSM_DISTRO": "unsupported", "PATH": str(fake_bin)},
    )

    assert result.returncode == 0
    assert "Unsupported or unrecognized distribution" in result.stdout


def test_non_dry_run_fresh_install_creates_venv_in_target_dir(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    remote_repo = tmp_path / "remote-repo"
    remote_repo.mkdir()
    (remote_repo / "msm.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    (remote_repo / "requirements.txt").write_text(
        "psutil>=5.9\nrequests>=2.31\n", encoding="utf-8"
    )
    install_dir = tmp_path / "custom-install"
    call_log = tmp_path / "calls.log"
    install_log = tmp_path / "install.log"

    for command in ("apt-get", "apt-cache", "curl", "gpg", "tar", "playit"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_stub(
        fake_bin,
        "sudo",
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    -v|-n|-H) shift ;;\n"
        "    -u) shift 2 ;;\n"
        "    --) shift; break ;;\n"
        "    *) break ;;\n"
        "  esac\n"
        "done\n"
        'if [ "$#" -eq 0 ]; then exit 0; fi\n'
        'exec "$@"\n',
    )
    _write_stub(
        fake_bin,
        "git",
        'if [ "$1" = "clone" ]; then\n'
        "  shift\n"
        '  dest=""\n'
        '  for a in "$@"; do dest="$a"; done\n'
        '  mkdir -p "$dest"\n'
        '  cp -R "$MSM_TEST_FAKE_REPO"/. "$dest"/\n'
        "fi\n",
    )
    _write_stub(
        fake_bin,
        "python3",
        'printf "python3 %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then\n'
        '  dest=""\n'
        '  for a in "$@"; do dest="$a"; done\n'
        '  mkdir -p "$dest/bin"\n'
        "  cat > \"$dest/bin/python\" <<'EOF'\n"
        "#!/bin/sh\n"
        'printf "venv-python %s (cwd=%s)\\n" "$*" "$(pwd)" >> "$MSM_TEST_CALL_LOG"\n'
        "exit 0\n"
        "EOF\n"
        '  chmod +x "$dest/bin/python"\n'
        "fi\n",
    )

    bash = _working_bash()
    base_env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    path_parts = [str(fake_bin), os.environ.get("PATH", "")]
    if os.name == "nt":
        path_parts.append(str(Path(bash).parent))
    env = {
        **base_env,
        "HOME": str(tmp_path),
        "PATH": os.pathsep.join(p for p in path_parts if p),
        "MSM_INSTALL_DRY_RUN": "0",
        "MSM_DISTRO": "debian",
        "MSM_INSTALL_DIR": str(install_dir),
        "MSM_INSTALL_LOG": str(install_log),
        "MSM_TEST_FAKE_REPO": str(remote_repo),
        "MSM_TEST_CALL_LOG": str(call_log),
    }

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=outside_dir,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, (
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}\n"
        f"log:\n{install_log.read_text(encoding='utf-8') if install_log.exists() else ''}"
    )
    assert (install_dir / ".venv" / "bin" / "python").is_file()
    assert not (outside_dir / ".venv").exists()
    calls = call_log.read_text(encoding="utf-8")
    assert "requirements.txt" in calls
    assert "MSM installed successfully!" in result.stdout


def test_non_dry_run_existing_checkout_with_spaces_in_path(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    checkout_dir = tmp_path / "my msm dir"
    checkout_dir.mkdir()
    (checkout_dir / "msm.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    (checkout_dir / "requirements.txt").write_text("psutil>=5.9\n", encoding="utf-8")

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=checkout_dir,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (checkout_dir / ".venv" / "bin" / "python").is_file()
    calls = call_log.read_text(encoding="utf-8")
    assert "git clone" not in calls
    assert "my msm dir" in result.stdout
    assert "MSM installed successfully!" in result.stdout


def test_custom_install_dir_cli_flag_with_relative_space_path(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    outside = tmp_path / "workspace"
    outside.mkdir()

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER), "--dir", "custom dir/msm app"],
        cwd=outside,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    target = outside / "custom dir" / "msm app"
    assert result.returncode == 0, result.stdout + result.stderr
    assert (target / ".venv" / "bin" / "python").is_file()
    assert not (outside / ".venv").exists()
    assert "custom dir/msm app" in result.stdout


def test_verbose_mode_outputs_step_headers_and_logs(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    install_dir = tmp_path / "verbose-install"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER), "--verbose"],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "--> [4/5] Preparing MSM codebase..." in result.stdout
    assert "--> [5/5] Configuring Python virtual environment..." in result.stdout
    assert (install_dir / ".venv" / "bin" / "python").is_file()
    assert "=== STEP [5/5]:" in install_log.read_text(encoding="utf-8")


def test_dry_run_fresh_install_does_not_mutate_filesystem(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    scratch_tmp = tmp_path / "scratch_tmp"
    scratch_tmp.mkdir()
    target_dir = tmp_path / "never-created-dir"

    for command in ("apk", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_sudo_stub(fake_bin)

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "TMPDIR": str(scratch_tmp),
            "MSM_INSTALL_DRY_RUN": "1",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(target_dir),
        },
    )
    env.pop("MSM_INSTALL_LOG", None)

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=outside,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "git clone" in result.stdout
    assert not target_dir.exists()
    assert list(scratch_tmp.iterdir()) == []
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("verbose", ["0", "1"])
def test_failed_dependency_install_propagates_exit_code_and_shows_failure_card(
    tmp_path: Path, verbose: str
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    install_dir = tmp_path / "target"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "VERBOSE": verbose,
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
            "MSM_TEST_DEP_FAIL": "42",
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 42
    assert "Installation Error" in result.stdout
    assert "Failed step: Installing core dependencies" in result.stdout
    assert "simulated apk failure" in result.stdout
    assert "git clone" not in call_log.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "dnf_exit,expected_rc",
    [(100, 0), (1, 1)],
)
def test_fedora_check_update_exit_code_handling(
    tmp_path: Path, dnf_exit: int, expected_rc: int
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="fedora"
    )
    _write_stub(
        fake_bin,
        "dnf",
        'printf "dnf %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n'
        f'if [ "$1" = "check-update" ]; then exit {dnf_exit}; fi\n'
        "exit 0\n",
    )
    install_dir = tmp_path / "fedora-msm"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "fedora",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == expected_rc, result.stdout + result.stderr
    if expected_rc == 0:
        assert "Installation Error" not in result.stdout
        assert "MSM installed successfully!" in result.stdout
    else:
        assert "Installation Error" in result.stdout
        assert "Updating package repositories" in result.stdout


def test_missing_requirements_txt_fails_before_creating_venv(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    broken_dir = tmp_path / "broken-checkout"
    broken_dir.mkdir()
    (broken_dir / "msm.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(broken_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode != 0
    assert "Installation Error" in result.stdout
    assert not (broken_dir / ".venv").exists()
    assert "python3 -m venv" not in call_log.read_text(encoding="utf-8")


def test_venv_creation_failure_cleans_up_partial_venv(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine", venv_fail=True
    )
    install_dir = tmp_path / "venv-fail-dir"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode != 0
    assert "Installation Error" in result.stdout
    assert "Configuring Python virtual environment" in result.stdout
    assert not (install_dir / ".venv").exists()
    assert "venv-python" not in call_log.read_text(encoding="utf-8")


def test_python_older_than_3_10_is_rejected(tmp_path: Path) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine", python_version="3.9.18"
    )
    install_dir = tmp_path / "old-python-dir"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode != 0
    assert "requires Python 3.10 or newer" in result.stdout
    assert not (install_dir / ".venv").exists()


def test_repeated_installation_is_idempotent_and_preserves_user_data(
    tmp_path: Path,
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    install_dir = tmp_path / "repeat-install"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    first = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert first.returncode == 0, first.stdout + first.stderr

    world_marker = install_dir / "world" / "level.dat"
    world_marker.parent.mkdir(parents=True)
    world_marker.write_text("player-world-data", encoding="utf-8")
    venv_marker = install_dir / ".venv" / "custom-marker"
    venv_marker.write_text("keep-me", encoding="utf-8")

    call_log.write_text("", encoding="utf-8")
    second = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert second.returncode == 0, second.stdout + second.stderr
    assert world_marker.read_text(encoding="utf-8") == "player-world-data"
    assert venv_marker.read_text(encoding="utf-8") == "keep-me"
    assert "git clone" not in call_log.read_text(encoding="utf-8")


def test_partial_venv_recovers_and_nonempty_unrelated_dir_is_preserved(
    tmp_path: Path,
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    bash = _working_bash()

    # 1. Partial/corrupt .venv in a valid checkout is replaced and repaired.
    repair_dir = tmp_path / "repair-checkout"
    repair_dir.mkdir()
    (repair_dir / "msm.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    (repair_dir / "requirements.txt").write_text("psutil>=5.9\n", encoding="utf-8")
    (repair_dir / ".venv").mkdir()
    (repair_dir / ".venv" / "broken").write_text("incomplete", encoding="utf-8")

    env_repair = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(repair_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )
    res_repair = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env_repair,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_repair.returncode == 0, res_repair.stdout + res_repair.stderr
    assert (repair_dir / ".venv" / "bin" / "python").is_file()
    assert not (repair_dir / ".venv" / "broken").exists()

    # 2. Unrelated non-empty directory is rejected without deleting user files.
    unrelated = tmp_path / "user-files"
    unrelated.mkdir()
    important = unrelated / "important.txt"
    important.write_text("do not delete", encoding="utf-8")

    env_unrelated = {**env_repair, "MSM_INSTALL_DIR": str(unrelated)}
    res_unrelated = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env_unrelated,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_unrelated.returncode != 0
    assert important.read_text(encoding="utf-8") == "do not delete"
    assert "Refusing to modify existing files" in res_unrelated.stdout


def test_debian_optional_playit_failure_does_not_abort_install(
    tmp_path: Path,
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="debian", playit_fail=True
    )
    install_dir = tmp_path / "debian-no-playit"

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "debian",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    result = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (install_dir / ".venv" / "bin" / "python").is_file()
    assert "skipping Playit installation" in install_log.read_text(encoding="utf-8")


def test_normal_user_does_not_invoke_sudo_chown_and_sudo_user_drops_privileges(
    tmp_path: Path,
) -> None:
    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    install_dir = tmp_path / "ownership-check"
    bash = _working_bash()

    # Non-root user: sudo must never be called with chown.
    env_user = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )
    res_user = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env_user,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_user.returncode == 0, res_user.stdout + res_user.stderr
    assert "sudo chown" not in call_log.read_text(encoding="utf-8")

    # Root with SUDO_USER=alice: as_install_user drops privileges via sudo -u alice -H.
    alice_home = tmp_path / "alice_home"
    alice_home.mkdir()
    _write_stub(
        fake_bin,
        "id",
        'if [ "$1" = "-u" ] && [ "$2" = "alice" ]; then printf "1001\\n"; '
        'elif [ "$1" = "-g" ]; then printf "alice\\n"; '
        'else printf "0\\n"; fi\n',
    )
    _write_stub(
        fake_bin,
        "getent",
        f'printf "alice:x:1001:1001::%s:/bin/sh\\n" "{alice_home.as_posix()}"\n',
    )
    _write_stub(
        fake_bin,
        "chown",
        'printf "chown %s\\n" "$*" >> "$MSM_TEST_CALL_LOG"\n',
    )
    call_log.write_text("", encoding="utf-8")
    env_sudo = {
        **env_user,
        "SUDO_USER": "alice",
        "MSM_INSTALL_DIR": str(alice_home / "msm-dir"),
    }
    res_sudo = subprocess.run(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env_sudo,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_sudo.returncode == 0, res_sudo.stdout + res_sudo.stderr
    assert "sudo -u alice -H" in call_log.read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal and PTY checks")
def test_interrupted_install_cleans_up_temp_files_and_interactive_pty_works(
    tmp_path: Path,
) -> None:
    import pty
    import select
    import time

    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    scratch_tmp = tmp_path / "scratch_tmp"
    scratch_tmp.mkdir()
    install_dir = tmp_path / "interrupted-dir"

    _write_stub(fake_bin, "apk", "sleep 2\n")
    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "TMPDIR": str(scratch_tmp),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
        },
    )

    proc = subprocess.Popen(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.6)
    proc.terminate()
    out, err = proc.communicate(timeout=10)
    assert proc.returncode != 0
    assert not list(scratch_tmp.glob("msm-install.*"))

    # Interactive PTY smoke check with fast stub
    _write_stub(fake_bin, "apk", "exit 0\n")
    master_fd, slave_fd = pty.openpty()
    pty_proc = subprocess.Popen(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)
    chunks: list[bytes] = []
    while True:
        ready, _, _ = select.select([master_fd], [], [], 1.0)
        if ready:
            try:
                data = os.read(master_fd, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        elif pty_proc.poll() is not None:
            break
    os.close(master_fd)
    pty_rc = pty_proc.wait(timeout=10)
    pty_output = b"".join(chunks).decode("utf-8", errors="replace")
    assert pty_rc == 0, pty_output
    assert "MSM installed successfully!" in pty_output


def test_dry_run_preserves_preexisting_sentinel_files_and_reports_dry_run_banner(
    tmp_path: Path,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    scratch_tmp = tmp_path / "scratch_tmp"
    scratch_tmp.mkdir()
    target_dir = tmp_path / "never-created-dir"

    preexisting_dry_dir = scratch_tmp / "msm-install-dry-run"
    preexisting_dry_dir.mkdir()
    dir_sentinel = preexisting_dry_dir / "keep.txt"
    dir_sentinel.write_text("keep-dir-sentinel", encoding="utf-8")

    preexisting_log = scratch_tmp / "msm-install.log"
    preexisting_log.write_text("keep-log-sentinel", encoding="utf-8")

    for command in ("apk", "curl", "git", "python3", "chmod"):
        _write_stub(fake_bin, command)
    _write_stub(fake_bin, "id", "printf '1000\\n'\n")
    _write_sudo_stub(fake_bin)

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "TMPDIR": str(scratch_tmp),
            "MSM_INSTALL_DRY_RUN": "1",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(target_dir),
        },
    )
    env.pop("MSM_INSTALL_LOG", None)

    result = subprocess.run(
        [bash, str(INSTALLER), "--dry-run"],
        cwd=outside,
        env=env,
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert dir_sentinel.read_text(encoding="utf-8") == "keep-dir-sentinel"
    assert preexisting_log.read_text(encoding="utf-8") == "keep-log-sentinel"
    assert "MSM installed successfully!" not in result.stdout
    assert "Dry run complete" in result.stdout
    assert not target_dir.exists()

    # Also ensure explicit MSM_INSTALL_LOG is neither modified nor removed in dry-run.
    custom_log = tmp_path / "custom-existing.log"
    custom_log.write_text("keep-custom-log", encoding="utf-8")
    res_custom = subprocess.run(
        [bash, str(INSTALLER), "--dry-run"],
        cwd=outside,
        env={**env, "MSM_INSTALL_LOG": str(custom_log)},
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_custom.returncode == 0, res_custom.stdout + res_custom.stderr
    assert custom_log.read_text(encoding="utf-8") == "keep-custom-log"
    assert "Dry run complete" in res_custom.stdout


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal and PTY checks")
def test_interrupted_clone_cleans_up_staging_across_subshell_and_preserves_preexisting(
    tmp_path: Path,
) -> None:
    import pty
    import select
    import signal
    import time

    fake_bin, remote_repo, call_log, install_log = _setup_non_dry_toolchain(
        tmp_path, distro="alpine"
    )
    parent_dir = tmp_path / "targets"
    parent_dir.mkdir()
    preexisting_staging = parent_dir / ".msm-clone.preexisting"
    preexisting_staging.mkdir()
    preexisting_file = preexisting_staging / "keep.txt"
    preexisting_file.write_text("keep-preexisting-staging", encoding="utf-8")

    install_dir = parent_dir / "msm-app"
    clone_started = tmp_path / "clone-started"

    _write_stub(
        fake_bin,
        "git",
        'if [ "$1" = "clone" ]; then\n'
        "  shift\n"
        '  dest=""\n'
        '  for a in "$@"; do dest="$a"; done\n'
        '  mkdir -p "$dest"\n'
        '  touch "$dest/partial.txt"\n'
        '  touch "$MSM_TEST_CLONE_STARTED"\n'
        "  sleep 5\n"
        "fi\n",
    )

    bash = _working_bash()
    env = _build_env(
        fake_bin,
        bash,
        {
            "HOME": str(tmp_path),
            "MSM_INSTALL_DRY_RUN": "0",
            "MSM_DISTRO": "alpine",
            "MSM_INSTALL_DIR": str(install_dir),
            "MSM_INSTALL_LOG": str(install_log),
            "MSM_TEST_FAKE_REPO": str(remote_repo),
            "MSM_TEST_CALL_LOG": str(call_log),
            "MSM_TEST_CLONE_STARTED": str(clone_started),
        },
    )

    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        [bash, str(INSTALLER)],
        cwd=tmp_path,
        env=env,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)

    deadline = time.monotonic() + 10.0
    while not clone_started.exists() and time.monotonic() < deadline:
        ready, _, _ = select.select([master_fd], [], [], 0.05)
        if ready:
            try:
                os.read(master_fd, 4096)
            except OSError:
                break
        if proc.poll() is not None:
            break

    assert clone_started.exists(), "git clone did not start in time"
    proc.send_signal(signal.SIGTERM)
    while True:
        ready, _, _ = select.select([master_fd], [], [], 0.2)
        if ready:
            try:
                if not os.read(master_fd, 4096):
                    break
            except OSError:
                break
        elif proc.poll() is not None:
            break
    os.close(master_fd)
    rc = proc.wait(timeout=10)

    assert rc != 0
    remaining = [p.name for p in parent_dir.iterdir()]
    assert remaining == [
        ".msm-clone.preexisting"
    ], f"Unexpected leftovers in {parent_dir}: {remaining}"
    assert preexisting_file.read_text(encoding="utf-8") == "keep-preexisting-staging"
    assert install_log.exists()
