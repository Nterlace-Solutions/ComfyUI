#!/usr/bin/env bash
# jobctl — one command to manage every launchd job on this Mac.
#
# Wraps `launchctl` for the gui/<uid> domain so you never hand-type the
# bootout/bootstrap dance again. Knows about all Binary Veritas + ContentOps
# jobs. Accepts short names (e.g. `ideogram`, `bridge-comfyui`).
#
# Usage:
#   jobctl list                 table: job / loaded? / pid / last-exit
#   jobctl status  <name>       state / pid / last exit for one job
#   jobctl tail    <name> [-f]  tail that job's log(s); -f to follow
#   jobctl run     <name>       run now (kickstart -k)
#   jobctl edit    <name>       $EDITOR the plist, then reload it
#   jobctl reload  <name>       apply plist changes (bootout + bootstrap)
#   jobctl stop    <name>       bootout (KeepAlive jobs stay down)
#   jobctl start   <name>       bootstrap
#   jobctl new                  scaffold + load a brand-new job
#
# Names resolve loosely: `ideogram`, `com.binaryveritas.ideogram`, and
# `binaryveritas.ideogram` all match.

set -euo pipefail

UID_="$(id -u)"
DOMAIN="gui/${UID_}"
LA_DIR="${HOME}/Library/LaunchAgents"
COMFY_DIR="/Users/nterlace/Apps/ComfyUI"
CONTENTOPS_DIR="/Users/nterlace/Apps/ContentOps"
TEMPLATE="${COMFY_DIR}/launchd/TEMPLATE.plist"
EDITOR_CMD="${EDITOR:-${VISUAL:-vi}}"

# --- known jobs -------------------------------------------------------------
# label  ->  space-separated log file(s). First log is the "primary" (tailed
# by default). Paths are absolute so tail works from anywhere.
declare -a JOBS=(
  com.binaryveritas.comfyui-server
  com.binaryveritas.ideogram
  com.binaryveritas.demotivator
  com.binaryveritas.background
  com.binaryveritas.gallery
  com.binaryveritas.panel
  com.contentops.bridge-comfyui
  com.contentops.bridge-contentauto
  com.contentops.bridge-iphonefarm
)

logs_for() {
  case "$1" in
    com.binaryveritas.comfyui-server)
      echo "${COMFY_DIR}/logs/comfyui-server.err.log ${COMFY_DIR}/logs/comfyui-server.out.log" ;;
    com.binaryveritas.ideogram)
      echo "${COMFY_DIR}/logs/binary_veritas.log ${COMFY_DIR}/logs/launchd.out.log ${COMFY_DIR}/logs/launchd.err.log" ;;
    com.binaryveritas.demotivator)
      echo "${COMFY_DIR}/logs/demotivator.log ${COMFY_DIR}/logs/demotivator.launchd.out.log ${COMFY_DIR}/logs/demotivator.launchd.err.log" ;;
    com.binaryveritas.background)
      echo "${COMFY_DIR}/logs/background.log ${COMFY_DIR}/logs/background.launchd.out.log ${COMFY_DIR}/logs/background.launchd.err.log" ;;
    com.binaryveritas.gallery)
      echo "${COMFY_DIR}/logs/gallery.out.log ${COMFY_DIR}/logs/gallery.err.log" ;;
    com.binaryveritas.panel)
      echo "${COMFY_DIR}/logs/panel.out.log ${COMFY_DIR}/logs/panel.err.log" ;;
    com.contentops.bridge-comfyui)
      echo "${CONTENTOPS_DIR}/logs/bridge-comfyui.out.log ${CONTENTOPS_DIR}/logs/bridge-comfyui.err.log" ;;
    com.contentops.bridge-contentauto)
      echo "${CONTENTOPS_DIR}/logs/bridge-contentauto.out.log ${CONTENTOPS_DIR}/logs/bridge-contentauto.err.log" ;;
    com.contentops.bridge-iphonefarm)
      echo "${CONTENTOPS_DIR}/logs/bridge-iphonefarm.out.log ${CONTENTOPS_DIR}/logs/bridge-iphonefarm.err.log" ;;
    *) echo "" ;;
  esac
}

die() { echo "jobctl: $*" >&2; exit 1; }

# Resolve a loose name to a full label.
resolve() {
  local want="$1" hit=""
  for j in "${JOBS[@]}"; do
    if [[ "$j" == "$want" ]]; then echo "$j"; return; fi
  done
  for j in "${JOBS[@]}"; do
    # match on suffix after the last dot, or any substring
    if [[ "$j" == *".${want}" || "$j" == *"${want}"* ]]; then
      [[ -n "$hit" ]] && die "ambiguous name '$want' (matches $hit and $j)"
      hit="$j"
    fi
  done
  [[ -n "$hit" ]] || die "unknown job '$want'. Try: jobctl list"
  echo "$hit"
}

plist_for() { echo "${LA_DIR}/$1.plist"; }

# Pull one field out of `launchctl print`. Returns "-" if absent/not loaded.
print_field() {  # label  regex
  launchctl print "${DOMAIN}/$1" 2>/dev/null \
    | grep -E "$2" | head -1 | sed -E 's/^[[:space:]]*//' || true
}

is_loaded() { launchctl print "${DOMAIN}/$1" >/dev/null 2>&1; }

cmd_list() {
  printf '%-38s %-8s %-8s %-8s\n' LABEL LOADED PID "LAST-EXIT"
  printf '%-38s %-8s %-8s %-8s\n' "-----" "------" "---" "---------"
  for j in "${JOBS[@]}"; do
    local loaded pid exit_ mark=""
    if is_loaded "$j"; then
      loaded=yes
      pid="$(print_field "$j" '^\s*pid = ' | sed -E 's/.*= *//')"; pid="${pid:--}"
      exit_="$(print_field "$j" 'last exit code = ' | sed -E 's/.*= *//')"; exit_="${exit_:--}"
    else
      loaded=no; pid="-"; exit_="-"
    fi
    # only warn on a real non-zero numeric exit; "(never exited)" = healthy daemon
    [[ "$exit_" =~ ^[0-9]+$ && "$exit_" != "0" ]] && mark=" ⚠"
    printf '%-38s %-8s %-8s %-8s%s\n' "$j" "$loaded" "$pid" "$exit_" "$mark"
  done
}

cmd_status() {
  local label; label="$(resolve "$1")"
  echo "== $label =="
  if ! is_loaded "$label"; then echo "not loaded"; return; fi
  launchctl print "${DOMAIN}/${label}" \
    | grep -E '^\s*(state|pid|last exit code|program) = ' | sed -E 's/^[[:space:]]*//'
}

cmd_tail() {
  local follow="" label
  [[ "${1:-}" == "-f" ]] && { follow="-f"; shift; }
  [[ "${2:-}" == "-f" ]] && follow="-f"
  label="$(resolve "$1")"
  local files; files="$(logs_for "$label")"
  [[ -n "$files" ]] || die "no known log for $label"
  # shellcheck disable=SC2086
  if [[ -n "$follow" ]]; then
    tail -f $files
  else
    for f in $files; do
      [[ -f "$f" ]] || continue
      echo "==> $f <=="
      tail -n 25 "$f"; echo
    done
  fi
}

cmd_run() {
  local label; label="$(resolve "$1")"
  launchctl kickstart -k "${DOMAIN}/${label}"
  echo "kickstarted $label"
}

cmd_reload() {
  local label plist; label="$(resolve "$1")"
  plist="$(plist_for "$label")"
  [[ -f "$plist" ]] || die "plist not found: $plist"
  launchctl bootout "${DOMAIN}/${label}" 2>/dev/null || true
  launchctl bootstrap "${DOMAIN}" "$plist"
  echo "reloaded $label"
}

cmd_edit() {
  local label plist; label="$(resolve "$1")"
  plist="$(plist_for "$label")"
  [[ -f "$plist" ]] || die "plist not found: $plist"
  "$EDITOR_CMD" "$plist"
  # validate before we tear down the running job
  if ! plutil -lint "$plist" >/dev/null; then
    die "plist is invalid after edit — NOT reloading. Fix $plist first."
  fi
  cmd_reload "$label"
}

cmd_stop() {
  local label; label="$(resolve "$1")"
  launchctl bootout "${DOMAIN}/${label}"
  echo "stopped $label"
}

cmd_start() {
  local label plist; label="$(resolve "$1")"
  plist="$(plist_for "$label")"
  [[ -f "$plist" ]] || die "plist not found: $plist"
  launchctl bootstrap "${DOMAIN}" "$plist"
  echo "started $label"
}

cmd_new() {
  [[ -f "$TEMPLATE" ]] || die "template missing: $TEMPLATE"
  read -r -p "New job label (e.g. com.binaryveritas.myjob): " label
  [[ "$label" == com.* ]] || die "label should be reverse-DNS, e.g. com.you.myjob"
  local dest="${LA_DIR}/${label}.plist"
  [[ -e "$dest" ]] && die "$dest already exists"
  read -r -p "Program to run (absolute path): " prog
  read -r -p "Args (space-separated, blank for none): " prog_args
  read -r -p "Working dir [${COMFY_DIR}]: " wd; wd="${wd:-$COMFY_DIR}"
  read -r -p "Trigger — [k]eepalive daemon / [i]nterval seconds / [w]atchpath: " trig
  local logbase="${COMFY_DIR}/logs/${label##*.}"

  # build ProgramArguments block
  local pa="        <string>${prog}</string>"
  for a in $prog_args; do pa="${pa}\n        <string>${a}</string>"; done

  local trigblock=""
  case "$trig" in
    k|K) trigblock="    <key>KeepAlive</key><true/>\n    <key>ThrottleInterval</key><integer>30</integer>" ;;
    i|I) read -r -p "  Interval seconds: " secs
         trigblock="    <key>StartInterval</key><integer>${secs}</integer>" ;;
    w|W) read -r -p "  Watch path: " wp
         trigblock="    <key>WatchPaths</key><array><string>${wp}</string></array>" ;;
    *) die "unknown trigger '$trig'" ;;
  esac

  sed -e "s|@LABEL@|${label}|g" \
      -e "s|@WORKDIR@|${wd}|g" \
      -e "s|@STDOUT@|${logbase}.out.log|g" \
      -e "s|@STDERR@|${logbase}.err.log|g" \
      "$TEMPLATE" \
    | perl -0pe "s|<!--@PROGRAMARGS@-->|${pa}|" \
    | perl -0pe "s|<!--@TRIGGER@-->|${trigblock}|" \
    > "$dest"

  plutil -lint "$dest" >/dev/null || die "generated plist invalid: $dest"
  echo "wrote $dest"
  launchctl bootstrap "${DOMAIN}" "$dest"
  echo "loaded $label — add it to the JOBS array in $(basename "$0") to make it first-class."
}

usage() { sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; }

main() {
  local sub="${1:-}"; shift || true
  case "$sub" in
    list)   cmd_list ;;
    status) cmd_status "$@" ;;
    tail)   cmd_tail "$@" ;;
    run)    cmd_run "$@" ;;
    edit)   cmd_edit "$@" ;;
    reload) cmd_reload "$@" ;;
    stop)   cmd_stop "$@" ;;
    start)  cmd_start "$@" ;;
    new)    cmd_new ;;
    ""|-h|--help|help) usage ;;
    *) die "unknown subcommand '$sub' (try: jobctl help)" ;;
  esac
}

main "$@"
