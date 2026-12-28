#!/usr/bin/env bash
# Launch normal Google Chrome (no CDP) with window-occlusion and background-throttling
# disabled so one or more Gemini Chrome profiles can run silently in the background.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: launch_gemini_chrome.sh [options] [PROFILE ...]

Options:
  -p, --profile NAME         Chrome profile directory name (repeatable; e.g. "Default", "Profile 1")
  --chrome PATH              Path to Chrome executable (or env CHROME_BIN)
  --user-data-dir DIR        Optional Chrome --user-data-dir (or env CHROME_USER_DATA_DIR)
  --url URL                  Initial URL to open (default: https://gemini.google.com/app, or env GEMINI_URL)
  --log-file PATH            Log file path (default: ${TMPDIR:-/tmp}/gemini-web-bridge-chrome.log, or env GEMINI_CHROME_LOG)
  --no-log                   Redirect Chrome stdout/stderr to /dev/null
  -h, --help                 Show this help message

Environment variables:
  CHROME_BIN                 Chrome binary path override
  CHROME_USER_DATA_DIR       Optional Chrome user data directory
  GEMINI_URL                 Initial URL (default: https://gemini.google.com/app)
  GEMINI_CHROME_PROFILES     Comma-separated profile directory names (used when no profiles are passed on CLI)
  GEMINI_CHROME_LOG          Log file path override
EOF
}

detect_chrome() {
  if [[ -n "${CHROME_BIN:-}" ]]; then
    printf '%s\n' "$CHROME_BIN"
    return 0
  fi
  local candidates=(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    "google-chrome"
    "google-chrome-stable"
    "chromium"
    "chromium-browser"
  )
  local cand
  for cand in "${candidates[@]}"; do
    if [[ -x "$cand" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
    if command -v "$cand" >/dev/null 2>&1; then
      command -v "$cand"
      return 0
    fi
  done
  return 1
}

URL="${GEMINI_URL:-https://gemini.google.com/app}"
LOG_FILE="${GEMINI_CHROME_LOG:-${TMPDIR:-/tmp}/gemini-web-bridge-chrome.log}"
USER_DATA_DIR="${CHROME_USER_DATA_DIR:-}"
CHROME=""
PROFILES=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--profile)
      [[ $# -ge 2 ]] || { echo "Error: $1 requires a value" >&2; exit 2; }
      PROFILES+=("$2")
      shift 2
      ;;
    --chrome)
      [[ $# -ge 2 ]] || { echo "Error: --chrome requires a value" >&2; exit 2; }
      CHROME="$2"
      shift 2
      ;;
    --user-data-dir)
      [[ $# -ge 2 ]] || { echo "Error: --user-data-dir requires a value" >&2; exit 2; }
      USER_DATA_DIR="$2"
      shift 2
      ;;
    --url)
      [[ $# -ge 2 ]] || { echo "Error: --url requires a value" >&2; exit 2; }
      URL="$2"
      shift 2
      ;;
    --log-file)
      [[ $# -ge 2 ]] || { echo "Error: --log-file requires a value" >&2; exit 2; }
      LOG_FILE="$2"
      shift 2
      ;;
    --no-log)
      LOG_FILE="/dev/null"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      while [[ $# -gt 0 ]]; do
        PROFILES+=("$1")
        shift
      done
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      PROFILES+=("$1")
      shift
      ;;
  esac
done

if [[ -z "$CHROME" ]]; then
  CHROME="$(detect_chrome)" || {
    echo "Error: Google Chrome executable not found; pass --chrome or set CHROME_BIN." >&2
    exit 1
  }
fi

if [[ ${#PROFILES[@]} -eq 0 && -n "${GEMINI_CHROME_PROFILES:-}" ]]; then
  IFS=',' read -r -a raw_profiles <<< "$GEMINI_CHROME_PROFILES"
  for item in "${raw_profiles[@]}"; do
    trimmed="${item#"${item%%[![:space:]]*}"}"
    trimmed="${trimmed%"${trimmed##*[![:space:]]}"}"
    [[ -n "$trimmed" ]] && PROFILES+=("$trimmed")
  done
fi

if [[ ${#PROFILES[@]} -eq 0 ]]; then
  PROFILES=("Default")
fi

FLAGS=(
  --disable-backgrounding-occluded-windows
  --disable-background-timer-throttling
  --disable-renderer-backgrounding
)

if [[ -n "$USER_DATA_DIR" ]]; then
  FLAGS+=("--user-data-dir=${USER_DATA_DIR}")
fi

if [[ "$LOG_FILE" != "/dev/null" ]]; then
  mkdir -p "$(dirname "$LOG_FILE")"
  : > "$LOG_FILE"
fi

"$CHROME" "${FLAGS[@]}" "--profile-directory=${PROFILES[0]}" "$URL" >>"$LOG_FILE" 2>&1 &
sleep 3
for prof in "${PROFILES[@]:1}"; do
  "$CHROME" "${FLAGS[@]}" "--profile-directory=${prof}" "$URL" >>"$LOG_FILE" 2>&1 &
  sleep 2
done

echo "Launched Chrome profiles: ${PROFILES[*]} (log: ${LOG_FILE})"
