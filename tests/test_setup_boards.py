"""setup.sh on boards other than the Raspberry Pi (board detection, 2026-12-06)."""
import re
import subprocess

from conftest import PROJECT_ROOT

SETUP_PATH = PROJECT_ROOT / "setup.sh"
SETUP = SETUP_PATH.read_text()


def test_setup_parses():
    subprocess.run(["bash", "-n", str(SETUP_PATH)], check=True)


def test_board_is_detected_from_the_device_tree():
    assert "/proc/device-tree/model" in SETUP and "/proc/device-tree/compatible" in SETUP
    assert re.search(r"^is_rpi\(\) \{", SETUP, re.M)
    assert "*radxa,cubie-a7z*) BOARD_ID=radxa-cubie-a7z" in SETUP


def test_pi_firmware_is_only_touched_on_a_pi():
    """config.txt only exists on the Pi firmware: backing it up unconditionally
    aborted setup.sh (set -e) on the first line on any other board."""
    assert 'if is_rpi && [[ -f "$CONFIG" ]]; then' in SETUP
    assert not re.search(r'^cp "\$CONFIG"', SETUP, re.M)
    # HDMI/cmdline/boot splash/EDID/PWM: one block, opened before Step 3's first edit.
    gate = SETUP.index("if is_rpi; then\nstep \"Configuring HDMI output...\"")
    assert gate < SETUP.index('echo "hdmi_force_hotplug=1" >> "$CONFIG"')
    assert gate < SETUP.index('echo "dtoverlay=pwm,pin=18,func=2" >> "$CONFIG"')


def test_optional_packages_cannot_abort_the_run():
    """log2ram / python3-lgpio aren't in every Debian repo (python3-lgpio is
    missing on the Radxa image): they're installed one by one, best-effort."""
    loop = re.search(r"for pkg in (.*?); do", SETUP, re.S).group(1)
    for pkg in ("log2ram", "python3-lgpio", "uhubctl", "fake-hwclock"):
        assert pkg in loop
    core = SETUP[SETUP.index("# Core packages"):SETUP.index("# Optional extras")]
    assert "log2ram" not in core and "python3-lgpio" not in core


def test_screen_is_freed_for_the_viewer_on_any_board():
    """kmscon on tty1 held DRM master on the Radxa image: every page flip of the
    viewer failed with EACCES until it was gone."""
    step = SETUP[SETUP.index("Step 9a"):SETUP.index("Step 9b")]
    assert "systemctl mask kmsconvt@tty1.service" in step
    assert "systemctl disable getty@tty1.service" in step
    assert "systemctl cat kmsconvt@.service" in step   # only where kmscon exists


def test_samba_share_is_for_the_installing_user():
    assert "valid users = ${APP_USER}" in SETUP
    assert not re.search(r"^valid users = av$", SETUP, re.M)


def test_frame_user_can_read_a_usb_keyboard():
    """/dev/input/event* is root:input 0660; without the group SDL sees no keys
    (Radxa A7Z, 2026-12-11). The Pi Imager's user already had it."""
    assert 'usermod -aG input "$APP_USER"' in SETUP
