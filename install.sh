#!/usr/bin/env bash

set -euo pipefail

C_RESET='\033[0m'
C_BOLD='\033[1m'
C_DIM='\033[2m'
C_GREEN='\033[92m'
C_YELLOW='\033[93m'
C_CYAN='\033[96m'
C_RED='\033[91m'

if [ -n "${NO_COLOR:-}" ]; then
    C_RESET=''
    C_BOLD=''
    C_DIM=''
    C_GREEN=''
    C_YELLOW=''
    C_CYAN=''
    C_RED=''
fi

GLYPH_CHECK="✔"
GLYPH_CROSS="✖"

REPO_URL="${MSM_REPO_URL:-https://github.com/sizwinz/MSM-minecraft-server-manager-termux.git}"
REPO_DIR="MSM-minecraft-server-manager-termux"
DRY_RUN="${MSM_INSTALL_DRY_RUN:-0}"
VERBOSE="${VERBOSE:-0}"
EXPLICIT_INSTALL_DIR=""
INITIAL_PWD="$(pwd)"

TMP_BASE=""
WORK_TMP_DIR=""
WORK_TMP_DIR_OWNED=0
USER_TMP_DIR=""
USER_TMP_DIR_OWNED=0
LOG_FILE=""
LOG_FILE_OWNED=0
INSTALL_DIR=""
CLONE_STAGING_RECORD=""
ACTIVE_STEP_PID=""
INSTALL_COMPLETE=0

TARGET_HOME="${HOME:-}"
TARGET_USER="$(id -u -n 2>/dev/null || id -u 2>/dev/null || printf '%s' "${USER:-user}")"
TARGET_GROUP="$(id -g -n 2>/dev/null || id -g 2>/dev/null || printf '%s' "${TARGET_USER}")"
SUDO_CMD=()

log_info() {
    printf '%b[INFO]%b %s\n' "${C_BOLD}${C_CYAN}" "${C_RESET}" "$*"
}

log_success() {
    printf '%b[SUCCESS]%b %s\n' "${C_BOLD}${C_GREEN}" "${C_RESET}" "$*"
}

log_warning() {
    printf '%b[WARNING]%b %s\n' "${C_BOLD}${C_YELLOW}" "${C_RESET}" "$*"
}

log_error() {
    printf '%b[ERROR]%b %s\n' "${C_BOLD}${C_RED}" "${C_RESET}" "$*" >&2
}

print_usage() {
    cat <<'EOF'
Usage: install.sh [OPTIONS]

Options:
  -v, --verbose             Show live command output during installation
  -n, --dry-run             Print planned actions without making changes
  -d, --dir, --install-dir  Install into a specific directory
  -h, --help                Show this help message

Environment overrides:
  MSM_INSTALL_DIR           Custom installation directory
  MSM_INSTALL_LOG           Custom log file path
  MSM_INSTALL_DRY_RUN=1     Enable dry-run mode
  VERBOSE=1                 Enable verbose mode
EOF
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            -v|--verbose)
                VERBOSE=1
                shift
                ;;
            -n|--dry-run)
                DRY_RUN=1
                shift
                ;;
            -d|--dir|--install-dir)
                if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
                    log_error "Option '$1' requires a directory path."
                    exit 2
                fi
                EXPLICIT_INSTALL_DIR="$2"
                shift 2
                ;;
            --dir=*|--install-dir=*)
                EXPLICIT_INSTALL_DIR="${1#*=}"
                if [ -z "${EXPLICIT_INSTALL_DIR}" ]; then
                    log_error "Option '${1%%=*}' requires a non-empty directory path."
                    exit 2
                fi
                shift
                ;;
            -h|--help)
                print_usage
                exit 0
                ;;
            --)
                shift
                break
                ;;
            *)
                log_error "Unknown option: $1"
                print_usage >&2
                exit 2
                ;;
        esac
    done
}

repeat_char() {
    local ch="$1"
    local count="$2"
    local out=""
    local i=0
    while [ "${i}" -lt "${count}" ]; do
        out="${out}${ch}"
        i=$((i + 1))
    done
    printf '%s' "${out}"
}

get_term_width() {
    local width=60
    if [ -t 1 ] && [ -n "${TERM:-}" ] && command -v tput >/dev/null 2>&1; then
        width="$(tput cols 2>/dev/null || printf '60')"
    elif [ -n "${COLUMNS:-}" ]; then
        width="${COLUMNS}"
    fi
    case "${width}" in
        ''|*[!0-9]*)
            width=60
            ;;
    esac
    if [ "${width}" -lt 40 ]; then
        width=40
    elif [ "${width}" -gt 70 ]; then
        width=70
    fi
    printf '%s\n' "${width}"
}

print_banner() {
    local w
    w="$(get_term_width)"
    local line
    line="$(repeat_char '─' "${w}")"

    printf '%b  __  __ ____  __  __ %b\n' "${C_CYAN}" "${C_RESET}"
    printf '%b |  \\/  / ___||  \\/  |%b  %bMinecraft Server Manager%b\n' "${C_CYAN}" "${C_RESET}" "${C_BOLD}" "${C_RESET}"
    printf '%b | |\\/| \\___ \\| |\\/| |%b  %bCross-Platform Edition%b\n' "${C_CYAN}" "${C_RESET}" "${C_DIM}" "${C_RESET}"
    printf '%b |_|  |_|____/|_|  |_|%b  %bv6.0%b\n' "${C_CYAN}" "${C_RESET}" "${C_DIM}" "${C_RESET}"
    printf '%b%s%b\n\n' "${C_CYAN}" "${line}" "${C_RESET}"
}

show_failure_card() {
    local failed_step="$1"
    local w
    w="$(get_term_width)"
    local line
    line="$(repeat_char '─' "$((w - 2))")"
    local max_len=$((w - 6))

    printf '\n%b╭%s╮%b\n' "${C_RED}" "${line}" "${C_RESET}"
    printf '%b│%b  %bInstallation Error%b\n' "${C_RED}" "${C_RESET}" "${C_BOLD}" "${C_RESET}"
    printf '%b│%b  Failed step: %s\n' "${C_RED}" "${C_RESET}" "${failed_step}"
    if [ "${DRY_RUN}" != "1" ] && [ -n "${LOG_FILE:-}" ]; then
        printf '%b│%b  Log file   : %s\n' "${C_RED}" "${C_RESET}" "${LOG_FILE}"
    fi
    printf '%b├%s┤%b\n' "${C_RED}" "${line}" "${C_RESET}"
    if [ "${DRY_RUN}" != "1" ] && [ -n "${LOG_FILE:-}" ] && [ -f "${LOG_FILE}" ]; then
        tail -n 10 "${LOG_FILE}" | while IFS= read -r l || [ -n "${l}" ]; do
            l="${l//$'\r'/}"
            local clean_l="${l:0:${max_len}}"
            printf '%b│  %s%b\n' "${C_DIM}" "${clean_l}" "${C_RESET}"
        done
    else
        printf '%b│  No detailed log output available.%b\n' "${C_DIM}" "${C_RESET}"
    fi
    printf '%b╰%s╯%b\n' "${C_RED}" "${line}" "${C_RESET}"
    printf '\n%bTip:%b Re-run with %bVERBOSE=1 bash install.sh%b to view detailed output.\n' "${C_YELLOW}" "${C_RESET}" "${C_BOLD}" "${C_RESET}"
}

cleanup_temp_resources() {
    if [ "${DRY_RUN}" = "1" ]; then
        return 0
    fi
    if [ "${WORK_TMP_DIR_OWNED}" -eq 1 ] && [ -n "${CLONE_STAGING_RECORD:-}" ] && [ -f "${CLONE_STAGING_RECORD}" ]; then
        local recorded_staging=""
        IFS= read -r recorded_staging < "${CLONE_STAGING_RECORD}" || true
        if [ -n "${recorded_staging}" ] && [ "${recorded_staging}" != "/" ] && [ -d "${recorded_staging}" ]; then
            case "${recorded_staging##*/}" in
                .msm-clone.*)
                    rm -rf -- "${recorded_staging}" 2>/dev/null || true
                    ;;
            esac
        fi
    fi
    if [ "${USER_TMP_DIR_OWNED}" -eq 1 ] && [ -n "${USER_TMP_DIR:-}" ] && [ "${USER_TMP_DIR}" != "${WORK_TMP_DIR:-}" ] && [ -d "${USER_TMP_DIR}" ]; then
        rm -rf -- "${USER_TMP_DIR}" 2>/dev/null || true
    fi
    if [ "${WORK_TMP_DIR_OWNED}" -eq 1 ] && [ -n "${WORK_TMP_DIR:-}" ] && [ -d "${WORK_TMP_DIR}" ]; then
        rm -rf -- "${WORK_TMP_DIR}" 2>/dev/null || true
    fi
    if [ "${INSTALL_COMPLETE}" -eq 1 ] && [ "${LOG_FILE_OWNED}" -eq 1 ] && [ -n "${LOG_FILE:-}" ] && [ -f "${LOG_FILE}" ]; then
        rm -f -- "${LOG_FILE}" 2>/dev/null || true
    fi
}

handle_signal() {
    local sig_code="$1"
    if [ "${DRY_RUN}" != "1" ] && [ -n "${ACTIVE_STEP_PID:-}" ]; then
        if command -v pkill >/dev/null 2>&1; then
            pkill -TERM -P "${ACTIVE_STEP_PID}" 2>/dev/null || true
        fi
        kill "${ACTIVE_STEP_PID}" 2>/dev/null || true
        wait "${ACTIVE_STEP_PID}" 2>/dev/null || true
        ACTIVE_STEP_PID=""
    fi
    if [ -t 1 ]; then
        printf '\r\033[K\n'
    fi
    log_error "Installation interrupted."
    cleanup_temp_resources
    exit "${sig_code}"
}

initialize_paths_and_logging() {
    TMP_BASE="${TMPDIR:-/tmp}"
    while [ "${#TMP_BASE}" -gt 1 ] && [ "${TMP_BASE%/}" != "${TMP_BASE}" ]; do
        TMP_BASE="${TMP_BASE%/}"
    done
    if [ -z "${TMP_BASE}" ]; then
        TMP_BASE="/tmp"
    fi

    if [ "${DRY_RUN}" = "1" ]; then
        WORK_TMP_DIR=""
        WORK_TMP_DIR_OWNED=0
        USER_TMP_DIR=""
        USER_TMP_DIR_OWNED=0
        LOG_FILE=""
        LOG_FILE_OWNED=0
        CLONE_STAGING_RECORD=""
        return 0
    fi

    mkdir -p -- "${TMP_BASE}"
    WORK_TMP_DIR="$(mktemp -d "${TMP_BASE}/msm-install.XXXXXX")"
    WORK_TMP_DIR_OWNED=1
    chmod 700 "${WORK_TMP_DIR}"
    USER_TMP_DIR="${WORK_TMP_DIR}"
    USER_TMP_DIR_OWNED=0
    CLONE_STAGING_RECORD="${WORK_TMP_DIR}/clone_staging.path"

    if [ -n "${MSM_INSTALL_LOG:-}" ]; then
        if [ -L "${MSM_INSTALL_LOG}" ]; then
            log_error "Refusing symbolic link for log file: ${MSM_INSTALL_LOG}"
            exit 1
        fi
        LOG_FILE="$(resolve_abs_path "${MSM_INSTALL_LOG}")"
        case "${LOG_FILE}" in
            */*)
                local log_parent="${LOG_FILE%/*}"
                if [ -n "${log_parent}" ]; then
                    mkdir -p -- "${log_parent}"
                fi
                ;;
        esac
        LOG_FILE_OWNED=0
        : > "${LOG_FILE}"
    else
        LOG_FILE="$(mktemp "${TMP_BASE}/msm-install-log.XXXXXX")"
        LOG_FILE_OWNED=1
        chmod 600 "${LOG_FILE}"
    fi
}

append_log_header() {
    local step_num="$1"
    local step_total="$2"
    local title="$3"
    if [ "${DRY_RUN}" != "1" ] && [ -n "${LOG_FILE:-}" ]; then
        printf '\n=== STEP [%s/%s]: %s ===\n' "${step_num}" "${step_total}" "${title}" >> "${LOG_FILE}"
    fi
}

run_step() {
    local step_num="$1"
    local step_total="$2"
    local title="$3"
    shift 3

    local exit_code=0

    if [ "${DRY_RUN}" = "1" ]; then
        printf ' %b%s%b [%s/%s] %s\n' "${C_GREEN}" "${GLYPH_CHECK}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        set +e
        (
            set -euo pipefail
            "$@"
        )
        exit_code=$?
        set -e
        if [ "${exit_code}" -ne 0 ]; then
            printf ' %b%s%b [%s/%s] %s\n' "${C_RED}" "${GLYPH_CROSS}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
            show_failure_card "${title}"
            return "${exit_code}"
        fi
        return 0
    fi

    append_log_header "${step_num}" "${step_total}" "${title}"

    if [ "${VERBOSE}" = "1" ]; then
        printf '\n%b--> [%s/%s] %s...%b\n' "${C_BOLD}${C_CYAN}" "${step_num}" "${step_total}" "${title}" "${C_RESET}"
        if command -v tee >/dev/null 2>&1; then
            set +e
            (
                set -euo pipefail
                "$@"
            ) </dev/null 2>&1 | tee -a "${LOG_FILE}"
            exit_code=${PIPESTATUS[0]}
            set -e
        else
            set +e
            (
                set -euo pipefail
                "$@"
            ) </dev/null
            exit_code=$?
            set -e
        fi
        if [ "${exit_code}" -ne 0 ]; then
            printf ' %b%s%b [%s/%s] %s\n' "${C_RED}" "${GLYPH_CROSS}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
            show_failure_card "${title}"
            return "${exit_code}"
        fi
        printf ' %b%s%b [%s/%s] %s\n' "${C_GREEN}" "${GLYPH_CHECK}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        return 0
    fi

    if [ -t 1 ]; then
        local status_file="${WORK_TMP_DIR}/step_${step_num}.status"
        rm -f -- "${status_file}"

        (
            set -euo pipefail
            trap 'rc=$?; printf "%s\n" "${rc}" > "${status_file}" 2>/dev/null || true' EXIT
            "$@"
        ) </dev/null >> "${LOG_FILE}" 2>&1 &
        local cmd_pid=$!
        ACTIVE_STEP_PID="${cmd_pid}"

        local spin_chars=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
        local i=0
        while [ ! -f "${status_file}" ] && kill -0 "${cmd_pid}" 2>/dev/null; do
            local spinner="${spin_chars[i % 10]}"
            printf '\r %b%s%b [%s/%s] %s...' "${C_CYAN}" "${spinner}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
            sleep 0.08 2>/dev/null || sleep 1
            i=$((i + 1))
        done

        set +e
        wait "${cmd_pid}"
        exit_code=$?
        set -e
        ACTIVE_STEP_PID=""
        rm -f -- "${status_file}"
    else
        set +e
        (
            set -euo pipefail
            "$@"
        ) </dev/null >> "${LOG_FILE}" 2>&1
        exit_code=$?
        set -e
    fi

    if [ "${exit_code}" -eq 0 ]; then
        if [ -t 1 ]; then
            printf '\r\033[K %b%s%b [%s/%s] %s\n' "${C_GREEN}" "${GLYPH_CHECK}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        else
            printf ' %b%s%b [%s/%s] %s\n' "${C_GREEN}" "${GLYPH_CHECK}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        fi
        return 0
    else
        if [ -t 1 ]; then
            printf '\r\033[K %b%s%b [%s/%s] %s\n' "${C_RED}" "${GLYPH_CROSS}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        else
            printf ' %b%s%b [%s/%s] %s\n' "${C_RED}" "${GLYPH_CROSS}" "${C_RESET}" "${step_num}" "${step_total}" "${title}"
        fi
        show_failure_card "${title}"
        return "${exit_code}"
    fi
}

run() {
    if [ "${DRY_RUN}" = "1" ]; then
        printf '%s\n' "$*"
    else
        "$@"
    fi
}

priv() {
    if [ "${#SUDO_CMD[@]}" -gt 0 ]; then
        run "${SUDO_CMD[@]}" "$@"
    else
        run "$@"
    fi
}

as_install_user() {
    if [ "$(id -u)" -eq 0 ] && [ "${TARGET_USER}" != "root" ] && command -v sudo >/dev/null 2>&1; then
        run sudo -u "${TARGET_USER}" -H -- "$@"
    else
        run "$@"
    fi
}

is_termux() {
    [ "${MSM_DISTRO:-}" = "termux" ] || {
        [ -z "${MSM_DISTRO:-}" ] && command -v pkg >/dev/null 2>&1 && {
            [ -n "${TERMUX_VERSION:-}" ] || { [ -n "${PREFIX:-}" ] && [[ "${PREFIX}" == *"/com.termux/"* ]]; }
        }
    }
}

is_debian_like() {
    [ "${MSM_DISTRO:-}" = "debian" ] || { [ -z "${MSM_DISTRO:-}" ] && command -v apt-get >/dev/null 2>&1; }
}

is_arch_like() {
    [ "${MSM_DISTRO:-}" = "arch" ] || { [ -z "${MSM_DISTRO:-}" ] && command -v pacman >/dev/null 2>&1; }
}

is_fedora_like() {
    [ "${MSM_DISTRO:-}" = "fedora" ] || { [ -z "${MSM_DISTRO:-}" ] && { command -v dnf >/dev/null 2>&1 || command -v yum >/dev/null 2>&1; }; }
}

is_alpine_like() {
    [ "${MSM_DISTRO:-}" = "alpine" ] || {
        [ -z "${MSM_DISTRO:-}" ] && { command -v apk >/dev/null 2>&1 || [ -x /sbin/apk ]; }
    }
}

apk_bin() {
    if command -v apk >/dev/null 2>&1; then
        printf 'apk'
    elif [ -x /sbin/apk ]; then
        printf '/sbin/apk'
    else
        printf 'apk'
    fi
}

is_suse_like() {
    [ "${MSM_DISTRO:-}" = "suse" ] || { [ -z "${MSM_DISTRO:-}" ] && command -v zypper >/dev/null 2>&1; }
}

is_void_like() {
    [ "${MSM_DISTRO:-}" = "void" ] || { [ -z "${MSM_DISTRO:-}" ] && command -v xbps-install >/dev/null 2>&1; }
}

is_freebsd() {
    [ "${MSM_DISTRO:-}" = "freebsd" ] || { [ -z "${MSM_DISTRO:-}" ] && [ "$(uname -s 2>/dev/null)" = "FreeBSD" ]; }
}

is_macos() {
    [ "${MSM_PLATFORM:-}" = "macos" ] || [ "${MSM_DISTRO:-}" = "macos" ] || { [ -z "${MSM_DISTRO:-}" ] && [ "$(uname -s 2>/dev/null)" = "Darwin" ]; }
}

resolve_user_home() {
    local user_name="$1"
    local home_dir=""
    if command -v getent >/dev/null 2>&1; then
        home_dir="$(getent passwd "${user_name}" 2>/dev/null | cut -d: -f6 || true)"
    fi
    if [ -z "${home_dir}" ] && is_macos && command -v dscl >/dev/null 2>&1; then
        home_dir="$(dscl . -read "/Users/${user_name}" NFSHomeDirectory 2>/dev/null | awk '{print $2}' || true)"
    fi
    if [ -z "${home_dir}" ] && command -v pw >/dev/null 2>&1; then
        home_dir="$(pw usershow "${user_name}" 2>/dev/null | cut -d: -f9 || true)"
    fi
    if [ -z "${home_dir}" ] && [ -r /etc/passwd ]; then
        home_dir="$(awk -F: -v u="${user_name}" '$1 == u { print $6; exit }' /etc/passwd 2>/dev/null || true)"
    fi
    printf '%s' "${home_dir}"
}

resolve_target_identity() {
    if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
        if id -u "${SUDO_USER}" >/dev/null 2>&1; then
            TARGET_USER="${SUDO_USER}"
            TARGET_GROUP="$(id -g -n "${SUDO_USER}" 2>/dev/null || id -g "${SUDO_USER}" 2>/dev/null || printf '%s' "${TARGET_GROUP}")"
            local resolved_home=""
            resolved_home="$(resolve_user_home "${SUDO_USER}")"
            if [ -n "${resolved_home}" ]; then
                TARGET_HOME="${resolved_home}"
            fi
        fi
    elif [ -z "${TARGET_HOME}" ]; then
        TARGET_HOME="$(resolve_user_home "${TARGET_USER}")"
    fi

    if [ -z "${TARGET_HOME}" ]; then
        log_error "Could not determine target home directory for user '${TARGET_USER}'."
        exit 1
    fi

    if [ "${DRY_RUN}" != "1" ] && [ "$(id -u)" -eq 0 ] && [ "${TARGET_USER}" != "root" ]; then
        USER_TMP_DIR="$(mktemp -d "${TMP_BASE}/msm-user.XXXXXX")"
        USER_TMP_DIR_OWNED=1
        chown "${TARGET_USER}:${TARGET_GROUP}" "${USER_TMP_DIR}"
        chmod 700 "${USER_TMP_DIR}"
    fi
}

setup_privilege() {
    local mode="${1:-system}"
    if [ "${mode}" = "termux" ] || [ "${mode}" = "macos" ] || [ "${mode}" = "none" ]; then
        SUDO_CMD=()
        return 0
    fi

    if [ "$(id -u)" -eq 0 ]; then
        SUDO_CMD=()
        return 0
    fi

    if command -v sudo >/dev/null 2>&1; then
        if [ "${DRY_RUN}" != "1" ]; then
            if [ -t 0 ] || [ -t 1 ]; then
                if ! sudo -v; then
                    log_error "Root privileges are required for system package management."
                    exit 1
                fi
            else
                if ! sudo -n -v 2>/dev/null; then
                    log_error "Root privileges (or passwordless sudo) are required for system package management."
                    exit 1
                fi
            fi
        fi
        SUDO_CMD=(sudo)
        return 0
    fi

    log_error "Root privileges are required for system package management."
    log_info "Please install 'sudo' or run as root."
    exit 1
}

resolve_abs_path() {
    local path_in="$1"
    local path_norm="${path_in}"

    if [ "${path_norm}" = "~" ]; then
        path_norm="${TARGET_HOME}"
    elif [ "${path_norm#\~/}" != "${path_norm}" ]; then
        path_norm="${TARGET_HOME}/${path_norm#\~/}"
    fi

    if command -v cygpath >/dev/null 2>&1; then
        case "${path_norm}" in
            [A-Za-z]:[/\\]*)
                path_norm="$(cygpath -u "${path_norm}")"
                ;;
        esac
    fi

    case "${path_norm}" in
        /*|[A-Za-z]:[/\\]*)
            ;;
        *)
            path_norm="${INITIAL_PWD}/${path_norm}"
            ;;
    esac

    while [ "${#path_norm}" -gt 1 ] && [ "${path_norm%/}" != "${path_norm}" ]; do
        path_norm="${path_norm%/}"
    done

    if [ -d "${path_norm}" ]; then
        (cd -- "${path_norm}" && pwd)
        return 0
    fi

    local parent_dir="${path_norm%/*}"
    local base_name="${path_norm##*/}"
    if [ -z "${parent_dir}" ]; then
        parent_dir="/"
    fi
    if [ -d "${parent_dir}" ] && [ "${base_name}" != "." ] && [ "${base_name}" != ".." ]; then
        local canon_parent
        canon_parent="$(cd -- "${parent_dir}" && pwd)"
        if [ "${canon_parent}" = "/" ]; then
            printf '/%s\n' "${base_name}"
        else
            printf '%s/%s\n' "${canon_parent}" "${base_name}"
        fi
        return 0
    fi

    printf '%s\n' "${path_norm}"
}

using_current_checkout() {
    [ -f "${INITIAL_PWD}/msm.py" ] && [ -f "${INITIAL_PWD}/requirements.txt" ]
}

resolve_install_dir() {
    if [ -n "${EXPLICIT_INSTALL_DIR}" ]; then
        INSTALL_DIR="$(resolve_abs_path "${EXPLICIT_INSTALL_DIR}")"
    elif using_current_checkout; then
        INSTALL_DIR="${INITIAL_PWD}"
    elif [ -n "${MSM_INSTALL_DIR:-}" ]; then
        INSTALL_DIR="$(resolve_abs_path "${MSM_INSTALL_DIR}")"
    else
        INSTALL_DIR="$(resolve_abs_path "${TARGET_HOME}/${REPO_DIR}")"
    fi

    if [ -z "${INSTALL_DIR}" ] || [ "${INSTALL_DIR}" = "/" ]; then
        log_error "Invalid installation directory resolved: '${INSTALL_DIR:-empty}'."
        exit 1
    fi
}

dir_is_nonempty() {
    local d="$1"
    [ -d "${d}" ] || return 1
    (
        shopt -s nullglob dotglob
        local item
        for item in "${d}"/*; do
            case "${item##*/}" in
                .|..) continue ;;
                *) return 0 ;;
            esac
        done
        return 1
    )
}

update_termux_repos() {
    if ! run pkg update -y; then
        if [ "${DRY_RUN}" != "1" ] && [ -n "${PREFIX:-}" ] && [ -d "${PREFIX}/var/lib/apt/lists" ]; then
            rm -rf -- "${PREFIX}/var/lib/apt/lists/"* 2>/dev/null || true
        fi
        if ! run pkg update -y; then
            log_error "Failed to update Termux package repositories."
            return 1
        fi
    fi
    if ! run pkg upgrade -y; then
        log_warning "Termux package upgrade did not complete cleanly; continuing installation."
    fi
}

install_termux_dependencies() {
    if [ "${DRY_RUN}" = "1" ]; then
        run pkg install -y python git screen php python-psutil tur-repo playit openjdk-25 openjdk-21 openjdk-17
        return 0
    fi

    run pkg install -y python git python-psutil

    if ! run pkg install -y screen php; then
        log_warning "Optional Termux packages (screen/php) could not be installed."
    fi

    if run pkg install -y tur-repo; then
        run pkg update -y || true
        if ! run pkg install -y playit; then
            log_warning "Optional package 'playit' could not be installed from tur-repo."
        fi
    else
        log_warning "Optional Termux repository 'tur-repo' could not be installed; Playit will be unavailable."
    fi

    if [ -n "${PREFIX:-}" ] && command -v playit >/dev/null 2>&1 && ! command -v playit-cli >/dev/null 2>&1; then
        run ln -sf -- "$(command -v playit)" "${PREFIX}/bin/playit-cli"
    fi
}

install_adoptium_java() {
    local version="$1"
    local java_parent="${TARGET_HOME}/.config/msm/java"
    local java_dir="${java_parent}/${version}"

    if [ -x "${java_dir}/bin/java" ] || [ -x "${java_dir}/Contents/Home/bin/java" ]; then
        return 0
    fi

    local arch=""
    if command -v uname >/dev/null 2>&1; then
        arch="$(uname -m 2>/dev/null || true)"
    fi
    case "${arch}" in
        x86_64|amd64) arch="x64" ;;
        aarch64|arm64) arch="aarch64" ;;
        armv7l|armv8l) arch="arm" ;;
        *)
            log_warning "Unsupported architecture for Adoptium Java ${version}: ${arch:-unknown}"
            return 1
            ;;
    esac

    local os="linux"
    if is_macos; then
        os="mac"
    fi

    local download_url="https://api.adoptium.net/v3/binary/latest/${version}/ga/${os}/${arch}/jre/hotspot/normal/eclipse"
    local tmp_base_dir="${USER_TMP_DIR:-${TMP_BASE}/msm-install-dry-run}"
    local tmp_tar="${tmp_base_dir}/java_${version}.tar.gz"
    local staging_dir="${tmp_base_dir}/java_${version}_extract"

    if [ "${DRY_RUN}" = "1" ]; then
        as_install_user curl --proto '=https' --tlsv1.2 -fsSL "${download_url}" -o "${tmp_tar}"
        as_install_user mkdir -p -- "${java_dir}"
        as_install_user tar -xzf "${tmp_tar}" -C "${java_dir}" --strip-components=1
        as_install_user rm -f -- "${tmp_tar}"
        return 0
    fi

    if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1; then
        log_warning "Skipping Adoptium Java ${version}: curl or tar is not available."
        return 1
    fi

    rm -rf -- "${staging_dir}" "${tmp_tar}"
    if ! as_install_user curl --proto '=https' --tlsv1.2 -fsSL "${download_url}" -o "${tmp_tar}"; then
        rm -f -- "${tmp_tar}"
        log_warning "Failed to download Adoptium Java ${version}."
        return 1
    fi

    as_install_user mkdir -p -- "${staging_dir}" "${java_parent}"
    if ! as_install_user tar -xzf "${tmp_tar}" -C "${staging_dir}" --strip-components=1; then
        rm -rf -- "${staging_dir}" "${tmp_tar}"
        log_warning "Failed to extract Adoptium Java ${version} archive."
        return 1
    fi
    rm -f -- "${tmp_tar}"

    if [ ! -x "${staging_dir}/bin/java" ] && [ ! -x "${staging_dir}/Contents/Home/bin/java" ]; then
        rm -rf -- "${staging_dir}"
        log_warning "Extracted Adoptium Java ${version} archive is missing the java binary."
        return 1
    fi

    rm -rf -- "${java_dir}"
    as_install_user mv -- "${staging_dir}" "${java_dir}"
}

setup_all_java_runtimes() {
    if is_termux; then
        if [ "${DRY_RUN}" = "1" ]; then
            run pkg install -y openjdk-25 openjdk-21 openjdk-17
            return 0
        fi
        run pkg install -y openjdk-21 openjdk-17 || run pkg install -y openjdk-17 || {
            log_warning "Could not install OpenJDK on Termux; install openjdk-17/21 manually or configure java_homes."
        }
        run pkg install -y openjdk-25 || true
        return 0
    fi
    if is_freebsd; then
        priv pkg install -y openjdk21 || priv pkg install -y openjdk17 || {
            log_warning "Install a compatible OpenJDK package and configure java_homes in MSM."
        }
        return 0
    fi
    if is_alpine_like; then
        local apk_cmd
        apk_cmd="$(apk_bin)"
        priv "${apk_cmd}" add --no-cache openjdk21-jre-headless || priv "${apk_cmd}" add --no-cache openjdk17-jre-headless || {
            log_warning "Install a compatible Alpine OpenJDK package and configure java_homes in MSM."
        }
        return 0
    fi

    local any_ok=0
    if install_adoptium_java 17; then any_ok=1; fi
    if install_adoptium_java 21; then any_ok=1; fi
    if install_adoptium_java 25; then any_ok=1; fi
    if install_adoptium_java 8; then any_ok=1; fi

    if [ "${DRY_RUN}" != "1" ] && [ "${any_ok}" -eq 0 ] && ! command -v java >/dev/null 2>&1; then
        log_warning "No Java runtime could be provisioned automatically. Install Java 17/21 manually or configure java_homes in MSM."
    fi
    return 0
}

install_apt_package_if_available() {
    local package_name="$1"
    local required="${2:-required}"
    if apt-cache show "${package_name}" >/dev/null 2>&1; then
        local apt_rc=0
        if [ "${DRY_RUN}" = "1" ]; then
            priv apt-get install -y "${package_name}" || apt_rc=$?
        else
            priv env DEBIAN_FRONTEND=noninteractive apt-get install -y "${package_name}" || apt_rc=$?
        fi
        if [ "${apt_rc}" -ne 0 ]; then
            if [ "${required}" = "required" ]; then
                return "${apt_rc}"
            fi
            log_warning "Optional package '${package_name}' failed to install."
        fi
    elif [ "${required}" = "required" ]; then
        log_warning "Package '${package_name}' was not found in apt repositories."
    fi
}

install_playit_debian() {
    if command -v playit >/dev/null 2>&1 || command -v playit-cli >/dev/null 2>&1; then
        return 0
    fi

    local key_path="${WORK_TMP_DIR:-${TMP_BASE}/msm-install-dry-run}/playit-cloud-key.gpg"
    local gpg_out="/etc/apt/trusted.gpg.d/playit.gpg"
    local list_path="/etc/apt/sources.list.d/playit-cloud.list"
    local repo_line="deb [signed-by=${gpg_out}] https://playit-cloud.github.io/ppa/data ./"

    if [ "${DRY_RUN}" = "1" ]; then
        run curl --proto '=https' --tlsv1.2 -fsSL https://playit-cloud.github.io/ppa/key.gpg -o "${key_path}"
        priv gpg --batch --yes --dearmor -o "${gpg_out}" "${key_path}"
        priv tee "${list_path}"
        run rm -f -- "${key_path}"
        priv apt-get update -y
        priv apt-get install -y playit
        return 0
    fi

    local list_existed=0
    if [ -f "${list_path}" ]; then
        list_existed=1
    fi

    if ! run curl --proto '=https' --tlsv1.2 -fsSL https://playit-cloud.github.io/ppa/key.gpg -o "${key_path}" || [ ! -s "${key_path}" ]; then
        rm -f -- "${key_path}"
        log_warning "Optional Playit PPA key could not be downloaded; skipping Playit installation."
        return 0
    fi

    if ! priv gpg --batch --yes --dearmor -o "${gpg_out}" "${key_path}"; then
        rm -f -- "${key_path}"
        log_warning "Optional Playit PPA key could not be imported; skipping Playit installation."
        return 0
    fi
    rm -f -- "${key_path}"

    if ! printf '%s\n' "${repo_line}" | priv tee "${list_path}" >/dev/null; then
        log_warning "Could not write optional Playit APT source; skipping Playit installation."
        return 0
    fi

    if ! priv env DEBIAN_FRONTEND=noninteractive apt-get update -y || ! priv env DEBIAN_FRONTEND=noninteractive apt-get install -y playit; then
        if [ "${list_existed}" -eq 0 ]; then
            priv rm -f -- "${list_path}" "${gpg_out}" 2>/dev/null || true
        fi
        log_warning "Optional package 'playit' could not be installed from Playit PPA; MSM will still work."
    fi
    return 0
}

update_debian_repos() {
    if [ "${DRY_RUN}" = "1" ]; then
        priv apt-get update -y
    else
        priv env DEBIAN_FRONTEND=noninteractive apt-get update -y
    fi
}

install_debian_dependencies() {
    if [ "${DRY_RUN}" = "1" ]; then
        priv apt-get install -y git screen python3 python3-pip python3-venv curl gnupg ca-certificates
    else
        priv env DEBIAN_FRONTEND=noninteractive apt-get install -y git screen python3 python3-pip python3-venv curl gnupg ca-certificates
    fi
    install_apt_package_if_available php-cli optional
    install_playit_debian
}

install_arch_dependencies() {
    priv pacman -S --noconfirm --needed git screen python python-pip curl gnupg tar
}

update_fedora_repos() {
    local mgr="yum"
    if command -v dnf >/dev/null 2>&1; then
        mgr="dnf"
    fi
    local rc=0
    set +e
    priv "${mgr}" check-update
    rc=$?
    set -e
    if [ "${rc}" -eq 0 ] || [ "${rc}" -eq 100 ]; then
        return 0
    fi
    return "${rc}"
}

install_fedora_dependencies() {
    if command -v dnf >/dev/null 2>&1; then
        priv dnf install -y git screen python3 python3-pip curl gnupg tar
    else
        priv yum install -y git screen python3 python3-pip curl gnupg tar
    fi
}

install_alpine_dependencies() {
    local apk_cmd
    apk_cmd="$(apk_bin)"
    priv "${apk_cmd}" add --no-cache git screen python3 py3-pip py3-virtualenv curl gnupg bash tar
}

install_suse_dependencies() {
    priv zypper install -y git screen python3 python3-pip curl gpg2 tar
}

install_void_dependencies() {
    priv xbps-install -y git screen python3 python3-pip curl gnupg tar
}

install_freebsd_dependencies() {
    if [ "${DRY_RUN}" = "1" ]; then
        priv pkg install -y git screen python3 py311-pip curl ca_root_nss
        return 0
    fi
    priv pkg install -y git screen python3 curl ca_root_nss
    priv pkg install -y py311-pip || log_warning "py311-pip package unavailable; Python venv ensurepip will be used."
}

install_macos_dependencies() {
    if command -v brew >/dev/null 2>&1; then
        run brew install git screen python
    else
        log_warning "Homebrew is recommended to install dependencies on macOS ('brew install git screen python')."
    fi
}

prepare_checkout() {
    if [ -z "${INSTALL_DIR:-}" ]; then
        resolve_install_dir
    fi

    if [ -f "${INSTALL_DIR}/msm.py" ] && [ -f "${INSTALL_DIR}/requirements.txt" ]; then
        log_info "Using existing MSM codebase at ${INSTALL_DIR}"
        return 0
    fi

    if [ -e "${INSTALL_DIR}" ] && [ ! -d "${INSTALL_DIR}" ]; then
        log_error "Installation target exists and is not a directory: ${INSTALL_DIR}"
        return 1
    fi

    if [ -d "${INSTALL_DIR}" ] && dir_is_nonempty "${INSTALL_DIR}"; then
        if [ -f "${INSTALL_DIR}/msm.py" ] && [ ! -f "${INSTALL_DIR}/requirements.txt" ]; then
            log_error "Directory '${INSTALL_DIR}' contains msm.py but is missing requirements.txt."
        else
            log_error "Destination '${INSTALL_DIR}' exists, is not empty, and is not a valid MSM checkout."
        fi
        log_error "Refusing to modify existing files. Choose an empty directory or set MSM_INSTALL_DIR."
        return 1
    fi

    if [ "${DRY_RUN}" = "1" ]; then
        as_install_user env GIT_TERMINAL_PROMPT=0 git clone -- "${REPO_URL}" "${INSTALL_DIR}"
        return 0
    fi

    if ! command -v git >/dev/null 2>&1; then
        log_error "Git is required to clone MSM into ${INSTALL_DIR}."
        return 1
    fi

    local parent_dir="${INSTALL_DIR%/*}"
    if [ -z "${parent_dir}" ]; then
        parent_dir="/"
    fi
    as_install_user mkdir -p -- "${parent_dir}"

    if [ ! -e "${INSTALL_DIR}" ] && as_install_user test -w "${parent_dir}"; then
        local staging_dir=""
        staging_dir="$(as_install_user mktemp -d "${parent_dir}/.msm-clone.XXXXXX")"
        if [ -n "${CLONE_STAGING_RECORD:-}" ]; then
            printf '%s\n' "${staging_dir}" > "${CLONE_STAGING_RECORD}"
        fi
        if ! as_install_user env GIT_TERMINAL_PROMPT=0 git clone -- "${REPO_URL}" "${staging_dir}"; then
            rm -rf -- "${staging_dir}" 2>/dev/null || true
            rm -f -- "${CLONE_STAGING_RECORD:-}" 2>/dev/null || true
            log_error "Failed to clone repository from ${REPO_URL}"
            return 1
        fi
        if [ ! -f "${staging_dir}/msm.py" ] || [ ! -f "${staging_dir}/requirements.txt" ]; then
            rm -rf -- "${staging_dir}" 2>/dev/null || true
            rm -f -- "${CLONE_STAGING_RECORD:-}" 2>/dev/null || true
            log_error "Cloned repository is missing msm.py or requirements.txt."
            return 1
        fi
        if ! as_install_user mv -- "${staging_dir}" "${INSTALL_DIR}"; then
            rm -rf -- "${staging_dir}" 2>/dev/null || true
            rm -f -- "${CLONE_STAGING_RECORD:-}" 2>/dev/null || true
            log_error "Failed to finalize repository checkout at ${INSTALL_DIR}"
            return 1
        fi
        rm -f -- "${CLONE_STAGING_RECORD:-}" 2>/dev/null || true
    else
        if [ "$(id -u)" -eq 0 ] && [ "${TARGET_USER}" != "root" ] && [ -d "${INSTALL_DIR}" ] && ! as_install_user test -w "${INSTALL_DIR}"; then
            chown "${TARGET_USER}:${TARGET_GROUP}" "${INSTALL_DIR}"
        fi
        if ! as_install_user env GIT_TERMINAL_PROMPT=0 git clone -- "${REPO_URL}" "${INSTALL_DIR}"; then
            log_error "Failed to clone repository into ${INSTALL_DIR}"
            return 1
        fi
    fi

    if [ ! -f "${INSTALL_DIR}/msm.py" ] || [ ! -f "${INSTALL_DIR}/requirements.txt" ]; then
        log_error "MSM codebase at '${INSTALL_DIR}' is incomplete (missing msm.py or requirements.txt)."
        return 1
    fi
}

configure_python_environment() {
    if [ -z "${INSTALL_DIR:-}" ]; then
        log_error "Installation directory was not resolved."
        return 1
    fi

    local venv_dir="${INSTALL_DIR}/.venv"
    local req_file="${INSTALL_DIR}/requirements.txt"
    local entry_file="${INSTALL_DIR}/msm.py"
    local python_bin="python3"
    local venv_args=()

    if is_termux; then
        python_bin="python"
        venv_args=(--system-site-packages)
    elif ! command -v python3 >/dev/null 2>&1 && command -v python >/dev/null 2>&1; then
        python_bin="python"
    fi

    if [ "${DRY_RUN}" = "1" ]; then
        if [ "${#venv_args[@]}" -gt 0 ]; then
            as_install_user "${python_bin}" -m venv "${venv_args[@]}" "${venv_dir}"
        else
            as_install_user "${python_bin}" -m venv "${venv_dir}"
        fi
        as_install_user "${venv_dir}/bin/python" -m pip install --upgrade pip
        as_install_user "${venv_dir}/bin/python" -m pip install -r "${req_file}"
        as_install_user chmod +x "${entry_file}"
        return 0
    fi

    if [ ! -d "${INSTALL_DIR}" ]; then
        log_error "MSM installation directory not found: ${INSTALL_DIR}"
        return 1
    fi
    if [ ! -f "${entry_file}" ]; then
        log_error "Missing MSM entry point: ${entry_file}"
        return 1
    fi
    if [ ! -f "${req_file}" ]; then
        log_error "Missing requirements file: ${req_file}"
        return 1
    fi

    if ! command -v "${python_bin}" >/dev/null 2>&1; then
        log_error "Python 3.10+ interpreter not found ('${python_bin}')."
        return 1
    fi

    if ! "${python_bin}" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        local found_ver=""
        found_ver="$("${python_bin}" --version 2>&1 || printf 'unknown')"
        log_error "MSM requires Python 3.10 or newer (found ${found_ver} at ${python_bin})."
        return 1
    fi

    cd -- "${INSTALL_DIR}" || return 1

    if [ -d "${venv_dir}" ]; then
        if [ "$(id -u)" -eq 0 ] && [ "${TARGET_USER}" != "root" ] && ! as_install_user test -w "${venv_dir}"; then
            chown -R "${TARGET_USER}:${TARGET_GROUP}" "${venv_dir}"
        fi

        if [ ! -x "${venv_dir}/bin/python" ] || \
           ! as_install_user "${venv_dir}/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1 || \
           ! as_install_user "${venv_dir}/bin/python" -m pip --version >/dev/null 2>&1; then
            log_warning "Removing incomplete or incompatible virtual environment at ${venv_dir}..."
            rm -rf -- "${venv_dir}"
        fi
    fi

    if [ ! -d "${venv_dir}" ]; then
        if [ "${#venv_args[@]}" -gt 0 ]; then
            if ! as_install_user "${python_bin}" -m venv "${venv_args[@]}" "${venv_dir}"; then
                rm -rf -- "${venv_dir}" 2>/dev/null || true
                log_error "Failed to create Python virtual environment at ${venv_dir}."
                return 1
            fi
        else
            if ! as_install_user "${python_bin}" -m venv "${venv_dir}"; then
                rm -rf -- "${venv_dir}" 2>/dev/null || true
                log_error "Failed to create Python virtual environment at ${venv_dir}."
                return 1
            fi
        fi
    fi

    if [ ! -x "${venv_dir}/bin/python" ]; then
        log_error "Virtual environment interpreter missing at ${venv_dir}/bin/python"
        return 1
    fi

    if ! as_install_user env PIP_NO_INPUT=1 "${venv_dir}/bin/python" -m pip install --upgrade pip; then
        log_error "Failed to upgrade pip inside ${venv_dir}."
        return 1
    fi

    if ! as_install_user env PIP_NO_INPUT=1 "${venv_dir}/bin/python" -m pip install -r "${req_file}"; then
        log_error "Failed to install Python dependencies from ${req_file}."
        return 1
    fi

    as_install_user chmod +x "${entry_file}"
}

print_success_card() {
    local w
    w="$(get_term_width)"
    local min_w=$((${#INSTALL_DIR} + 12))
    if [ "${min_w}" -gt "${w}" ] && [ "${min_w}" -le 96 ]; then
        w="${min_w}"
    fi
    local line
    line="$(repeat_char '─' "$((w - 2))")"

    if [ "${DRY_RUN}" = "1" ]; then
        printf '\n%b╭%s╮%b\n' "${C_CYAN}" "${line}" "${C_RESET}"
        printf '%b│%b  %b%s Dry run complete. No changes were made.%b\n' "${C_CYAN}" "${C_RESET}" "${C_BOLD}" "${GLYPH_CHECK}" "${C_RESET}"
        printf '%b│%b\n' "${C_CYAN}" "${C_RESET}"
        printf '%b│%b  Target directory:\n' "${C_CYAN}" "${C_RESET}"
        printf '%b│%b    %b"%s"%b\n' "${C_CYAN}" "${C_RESET}" "${C_CYAN}" "${INSTALL_DIR}" "${C_RESET}"
        printf '%b╰%s╯%b\n\n' "${C_CYAN}" "${line}" "${C_RESET}"
        return 0
    fi

    printf '\n%b╭%s╮%b\n' "${C_GREEN}" "${line}" "${C_RESET}"
    printf '%b│%b  %b%s MSM installed successfully!%b\n' "${C_GREEN}" "${C_RESET}" "${C_BOLD}" "${GLYPH_CHECK}" "${C_RESET}"
    printf '%b│%b\n' "${C_GREEN}" "${C_RESET}"
    printf '%b│%b  To launch MSM:\n' "${C_GREEN}" "${C_RESET}"
    printf '%b│%b    %bcd "%s"%b\n' "${C_GREEN}" "${C_RESET}" "${C_CYAN}" "${INSTALL_DIR}" "${C_RESET}"
    printf '%b│%b    %bsource .venv/bin/activate%b\n' "${C_GREEN}" "${C_RESET}" "${C_CYAN}" "${C_RESET}"
    printf '%b│%b    %bpython msm.py%b\n' "${C_GREEN}" "${C_RESET}" "${C_CYAN}" "${C_RESET}"
    printf '%b╰%s╯%b\n\n' "${C_GREEN}" "${line}" "${C_RESET}"
}

main() {
    parse_args "$@"

    trap cleanup_temp_resources EXIT
    trap 'handle_signal 130' INT
    trap 'handle_signal 143' TERM

    initialize_paths_and_logging
    resolve_target_identity
    resolve_install_dir

    print_banner

    if is_termux; then
        setup_privilege termux
        run_step 1 5 "Updating package repositories" update_termux_repos
        run_step 2 5 "Installing core dependencies (git, screen, playit, python)" install_termux_dependencies
    elif is_debian_like; then
        setup_privilege debian
        run_step 1 5 "Updating package repositories" update_debian_repos
        run_step 2 5 "Installing core dependencies (git, screen, playit, python)" install_debian_dependencies
    elif is_arch_like; then
        setup_privilege arch
        run_step 1 5 "Updating package repositories" priv pacman -Sy
        run_step 2 5 "Installing core dependencies (git, screen, python, curl)" install_arch_dependencies
    elif is_fedora_like; then
        setup_privilege fedora
        run_step 1 5 "Updating package repositories" update_fedora_repos
        run_step 2 5 "Installing core dependencies (git, screen, python3, curl)" install_fedora_dependencies
    elif is_alpine_like; then
        setup_privilege alpine
        local apk_cmd
        apk_cmd="$(apk_bin)"
        run_step 1 5 "Updating package repositories" priv "${apk_cmd}" update
        run_step 2 5 "Installing core dependencies (git, screen, python3, bash)" install_alpine_dependencies
    elif is_suse_like; then
        setup_privilege suse
        run_step 1 5 "Updating package repositories" priv zypper refresh -f
        run_step 2 5 "Installing core dependencies (git, screen, python3, curl)" install_suse_dependencies
    elif is_void_like; then
        setup_privilege void
        run_step 1 5 "Updating package repositories" priv xbps-install -S
        run_step 2 5 "Installing core dependencies (git, screen, python3, curl)" install_void_dependencies
    elif is_freebsd; then
        setup_privilege freebsd
        run_step 1 5 "Updating package repositories" priv pkg update
        run_step 2 5 "Installing core dependencies (git, screen, python3, curl)" install_freebsd_dependencies
    elif is_macos; then
        setup_privilege macos
        if command -v brew >/dev/null 2>&1; then
            run_step 1 5 "Updating Homebrew" brew update
            run_step 2 5 "Installing core dependencies (git, screen, python)" install_macos_dependencies
        else
            run_step 1 5 "Checking environment" true
            run_step 2 5 "Installing core dependencies (manual/brew)" install_macos_dependencies
        fi
    else
        setup_privilege none
        log_warning "Unsupported or unrecognized distribution."
        log_info "Attempting installation with existing system tools..."
    fi

    run_step 3 5 "Setting up platform-compatible Java runtimes" setup_all_java_runtimes
    run_step 4 5 "Preparing MSM codebase" prepare_checkout
    run_step 5 5 "Configuring Python virtual environment" configure_python_environment

    INSTALL_COMPLETE=1
    print_success_card
}

main "$@"
