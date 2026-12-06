#!/bin/bash

# Always run from the project directory, wherever this is called from
cd "$(dirname "$0")"

source venv/bin/activate

# Board-specific names (HDMI connector, PipeWire node patterns) from the
# hardware profile (device.conf + profiles/). The literals below are the rpi4
# values, used if the HAL can't run.
# --wait-display: a panel on "hdmi_connector: auto" may still be waking up;
# give it up to 20 s to report which HDMI port it's on (returns at once if it
# already has, and is ignored by fixed-connector panels).
HAL_ENV=$(python3 -m app.hal env --wait-display 20 2>/dev/null) && eval "$HAL_ENV"
HDMI_CONNECTOR="${AV_HDMI_CONNECTOR:-HDMI-A-1}"
PANEL_RESET="${AV_PANEL_RESET:-1}"   # 1 = LCDwiki-style fragile panel (legacy default)

# The DRM card the viewer must open. The kernel numbers vc4 (display) and v3d
# (render-only) in probe order, which can change from one boot to the next; the
# service's fixed SDL_KMSDRM_DEVICE_INDEX=1 then points at v3d and the viewer
# dies on every start for that whole boot. The HAL reports the card that has the
# connectors; the service value stays as the fallback.
export SDL_KMSDRM_DEVICE_INDEX="${AV_KMSDRM_DEVICE_INDEX:-${SDL_KMSDRM_DEVICE_INDEX:-1}}"

# Board-specific environment for the display stack, from the SBC profile's
# viewer_env (one NAME=value per line; nothing on the Pi). E.g. the Radxa Cubie
# A7Z image ships a PowerVR GL driver in /usr/local/lib that can't drive its
# display, so the profile points the viewer at Mesa instead.
while IFS= read -r kv; do
    [[ "$kv" == *=* ]] && export "$kv"
done <<< "${AV_VIEWER_ENV:-}"

# One line per start in the app's own startup log (on the SD card, so it
# survives an unplug even when log2ram holds the journal in RAM).
launch_log() {
    mkdir -p app/logs
    printf '%s | INFO     | LAUNCH | %s\n' "$(date '+%Y-%m-%d %H:%M:%S,%3N')" "$*" >> app/logs/startup.log 2>/dev/null || true
}

# Re-present the HDMI signal once per boot, before the viewer takes the display.
# The panel sometimes misses a signal that was already running when it finished
# booting and shows "No signal" until the cable is re-plugged; output off/on
# does the same. Wait until 20 s of uptime so the panel (powered from the Pi's
# USB, up ~2 s after the kernel) has surely finished booting. The marker lives
# in /run/user/1000, so it's gone after a reboot but survives service restarts.
# Only for panels that need it (panel_reset); a panel that negotiates HDMI
# normally resets itself on signal loss and never shows the stuck "No signal".
RESYNC_MARK="${XDG_RUNTIME_DIR:-/run/user/1000}/amona-hdmi-resynced"
if [[ "$PANEL_RESET" == "1" && ! -e "$RESYNC_MARK" ]]; then
    while (( $(cut -d. -f1 /proc/uptime) < 20 )); do sleep 1; done
    python3 tools/hdmi-resync.py "$HDMI_CONNECTOR" 3 && touch "$RESYNC_MARK"
fi

# Route audio: HDMI out, USB mic in
export PULSE_RUNTIME_PATH="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/pulse"
export PULSE_LATENCY_MSEC=150   # larger PipeWire audio buffer — prevents underruns during video decode

# PipeWire node id of the first node with media.class $1 whose node.name
# matches regex $2 (empty if none). pactl is not installed on this image.
pw_node_id() {
    pw-dump 2>/dev/null | python3 -c '
import json, re, sys
cls, pat = sys.argv[1], re.compile(sys.argv[2])
for o in json.load(sys.stdin):
    p = (o.get("info") or {}).get("props") or {}
    if p.get("media.class") == cls and pat.search(p.get("node.name", "")):
        print(o["id"])
        break
' "$1" "$2" 2>/dev/null
}
# The HDMI sink of the same port as the picture (the HAL maps the connector to
# its sink). Literal = rpi4 HDMI0 = HDMI-A-1, if the HAL can't run.
HDMI_SINK_RE="${AV_HDMI_SINK_RE:-^alsa_output\.platform-fef00700\.hdmi\.}"
USB_MIC_RE="${AV_MIC_SOURCE_RE:-^alsa_input\.usb-}"

# The HDMI sink can disappear from PipeWire if the display re-reads its EDID
# (e.g. after standby). Give WirePlumber a few seconds at boot, then restart
# it to force re-detection if the sink still isn't there.
for _ in 1 2 3 4 5; do
    [[ -n "$(pw_node_id Audio/Sink "$HDMI_SINK_RE")" ]] && break
    sleep 1
done
for _attempt in 1 2; do
    [[ -n "$(pw_node_id Audio/Sink "$HDMI_SINK_RE")" ]] && break
    echo "HDMI sink not found (attempt $_attempt) — restarting WirePlumber..." >&2
    systemctl --user restart wireplumber
    sleep 4
done

# WirePlumber persists these as the configured defaults across reboots.
SINK_ID=$(pw_node_id Audio/Sink "$HDMI_SINK_RE")
[[ -n "$SINK_ID" ]] && wpctl set-default "$SINK_ID" 2>/dev/null
MIC_ID=$(pw_node_id Audio/Source "$USB_MIC_RE")
[[ -n "$MIC_ID" ]] && wpctl set-default "$MIC_ID" 2>/dev/null

launch_log "Display: /dev/dri/card${SDL_KMSDRM_DEVICE_INDEX}, ${HDMI_CONNECTOR} (${AV_DISPLAY:-?})." \
    "Audio: ${HDMI_SINK_RE} -> sink ${SINK_ID:-NOT FOUND}" \
    "${AV_VIEWER_ENV:+Board env: $(tr '\n' ' ' <<< "$AV_VIEWER_ENV")}"

echo "Starting AmonaVision..."
python start.py
