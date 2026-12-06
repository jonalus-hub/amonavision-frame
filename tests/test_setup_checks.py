"""test_setup.sh (and so the health alert) checks each frame for what it is meant
to have, from its hardware profile (device.conf + profiles/), not for the
original frame's LCDwiki panel on HDMI-A-1, 4G dongle and PWM fan.

On AmonaVision3 (HGFRTEE panel on HDMI-A-2, Wi-Fi only, no fan: GPIO18 is the I2S
mic's clock) the old checks raised 3 false failures and 8 false warnings."""

import re

from conftest import PROJECT_ROOT

TEST_SETUP = (PROJECT_ROOT / "test_setup.sh").read_text()
SETUP = (PROJECT_ROOT / "setup.sh").read_text()
ALERT = (PROJECT_ROOT / "tools" / "health-alert.sh").read_text()


def code(text):
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def test_reads_the_hardware_profile_first():
    head = TEST_SETUP[:TEST_SETUP.index("pass()") if "pass()" in TEST_SETUP else 3000]
    assert 'python3 -m app.hal env' in TEST_SETUP and 'eval "$HAL_ENV"' in TEST_SETUP
    for var in ("AV_PANEL_RESET", "AV_HDMI_CONNECTOR", "AV_HAS_4G", "AV_HAS_FAN", "AV_HDMI_SINK_RE",
                "AV_HDMI_ALSA_CARD"):
        assert var in head, var


def test_no_fixed_port_or_sink_in_the_checks():
    body = code(TEST_SETUP)
    for fixed in ("HDMI-A-1", "fef00700", "vc4hdmi0"):
        uses = [ln for ln in body.splitlines() if fixed in ln]
        assert all(":-" in ln for ln in uses), (fixed, uses)          # only as the fallback default


def test_lcdwiki_fixes_only_for_a_panel_that_needs_them():
    for needle in ("hdmi_force_hotplug=1", "hdmi_force_edid_audio=1", 'video=${HDMI_CONN}:1024x600',
                   'drm.edid_firmware=${HDMI_CONN}:edid/amona.bin', "usbhid.quirks=0x0484:0x5750:0x0004",
                   "firmware/edid/amona"):
        i = TEST_SETUP.index(needle)
        guard = TEST_SETUP.rfind('if [[ "$PANEL_RESET" != "1" ]]; then :', 0, i)
        assert guard != -1 and i - guard < 120, needle


def test_fan_only_where_there_is_one():
    assert 'SERVICES="amonavision smbd nmbd tailscaled"' in TEST_SETUP
    assert re.search(r'\[\[ "\$HAS_FAN" == "1" \]\] && SERVICES="amonavision fan-control', TEST_SETUP)
    # a commented-out overlay line doesn't count as an overlay
    assert "PWM_LINE='^[[:space:]]*dtoverlay=pwm,pin=18,func=2'" in TEST_SETUP
    # setup.sh: no overlay and fan-control off on a fanless frame
    assert 'if [[ "$HAS_FAN" != "1" ]]; then' in SETUP
    assert "systemctl disable --now fan-control.service" in SETUP
    assert "systemctl enable amonavision.service fan-control.service" not in SETUP


def test_4g_only_where_there_is_a_dongle():
    start = TEST_SETUP.index('if [[ "$HAS_4G" != "1" ]]; then')
    end = TEST_SETUP.index("fi  # 4G (HAS_4G)")
    block = TEST_SETUP[start:end]
    assert "No 4G interface detected" in block and "4G link works" in block


def test_boot_screen_check_is_the_amonavision_theme():
    assert "plymouth-set-default-theme" in TEST_SETUP and '"amonavision"' in TEST_SETUP
    assert "themes/pix" not in TEST_SETUP


def test_alert_names_the_frames_own_user():
    assert "ssh av@" not in ALERT and "ssh ${APP_USER}@" in ALERT
