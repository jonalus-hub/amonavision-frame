"""The boot screen: only the logo, from the boot splash (Plymouth) to the viewer's
start-up screen, at the same size and place, and nothing else on the screen."""

import configparser
import re

import pytest

from conftest import PROJECT_ROOT

PLY = PROJECT_ROOT / "config" / "plymouth"
SETUP = (PROJECT_ROOT / "setup.sh").read_text()
LOGO = PROJECT_ROOT / "assets" / "logo.png"


def test_logo_is_white_on_transparent():
    pygame = pytest.importorskip("pygame")
    img = pygame.image.load(str(LOGO))
    assert img.get_bitsize() == 32 and img.get_flags() & pygame.SRCALPHA
    w, h = img.get_size()
    assert h >= 600 and 1.3 < w / h < 1.6, "the mark, cropped, big enough to only ever shrink"
    corners = [img.get_at(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    assert all(c.a == 0 for c in corners), "transparent around the mark"
    solid = [img.get_at((x, y)) for x in range(0, w, 7) for y in range(0, h, 7) if img.get_at((x, y)).a == 255]
    assert solid and all(c[:3] == (255, 255, 255) for c in solid)


def test_plymouth_theme_points_at_its_script_and_images():
    theme = configparser.ConfigParser()
    theme.read(PLY / "amonavision.plymouth")
    assert theme["Plymouth Theme"]["ModuleName"] == "script"
    d = "/usr/share/plymouth/themes/amonavision"
    assert theme["script"]["ImageDir"] == d
    assert theme["script"]["ScriptFile"] == f"{d}/amonavision.script"
    script = (PLY / "amonavision.script").read_text()
    assert 'Image("logo.png")' in script and "Plymouth.SetRefreshFunction(place_logo)" in script
    # balanced braces / parentheses: a broken script shows a black screen at boot
    code = re.sub(r"#.*", "", script)
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")")


def test_splash_and_viewer_size_the_logo_the_same_way():
    import viewer
    script = (PLY / "amonavision.script").read_text()
    assert f"width * {viewer.SPLASH_LOGO_MAX_W}" in script
    assert f"height * {viewer.SPLASH_LOGO_MAX_H}" in script
    assert "if (scale > 1)" in script, "never enlarged, like the viewer (min(..., 1.0))"


def test_setup_installs_the_theme_and_quiets_the_boot():
    for needle in ("apt-get install -y --no-install-recommends plymouth",
                   'install -m 0644 "$APP_DIR/assets/logo.png" "$PLY_THEME_DIR/logo.png"',
                   "plymouth-set-default-theme amonavision",
                   "/etc/systemd/system/plymouth-quit.service.d/amonavision.conf",
                   "disable_splash=1", "console=tty3", "systemctl disable getty@tty1.service",
                   'pin_cmdline "vt.global_cursor_default=" "vt.global_cursor_default=0"'):
        assert needle in SETUP, needle
    for flag in ("quiet", "splash", "plymouth.ignore-serial-consoles", "logo.nologo"):
        assert re.search(rf"for flag in [^\n]*\b{re.escape(flag)}\b", SETUP), flag
    # the initramfs (where Plymouth starts) is rebuilt after the theme is set
    assert SETUP.index("plymouth-set-default-theme amonavision") < SETUP.index("update-initramfs -u -k all")
    assert "NEED_INITRAMFS=1" in SETUP.split("# ── Step 3d")[0]


def test_frame_takes_the_screen_from_the_splash_without_a_gap():
    unit = (PROJECT_ROOT / "amonavision.service").read_text()
    pre = [ln for ln in unit.splitlines() if ln.startswith("ExecStartPre=") and "plymouth" in ln]
    assert len(pre) == 1 and pre[0].startswith("ExecStartPre=+-"), "as root, never failing the start"
    assert "plymouth deactivate" in pre[0] and "plymouth --ping" in pre[0]
    # Plymouth quits only once the viewer is up: its heartbeat file
    from app.video import runtime
    dropin = (PLY / "plymouth-quit-amonavision.conf").read_text()
    assert str(runtime.SYSTEM_RUN_DIR / "viewer-heartbeat") in dropin
    # ...and keeps the screen as it is: a plain "quit" brings back tty1's text (the boot
    # log) and takes the display from the viewer (pageflip -22, AmonaVision3)
    starts = [ln for ln in dropin.splitlines() if ln.startswith("ExecStart=")]
    assert starts == ["ExecStart=", "ExecStart=-/usr/bin/plymouth quit --retain-splash"]
    wait = int(re.search(r"seq (\d+)", dropin).group(1))
    assert wait < int(re.search(r"TimeoutStartSec=(\d+)", dropin).group(1)), "the wait fits in the timeout"


def test_viewer_start_up_screen_is_only_the_centred_logo(tmp_path):
    pygame = pytest.importorskip("pygame")
    import viewer
    w, h = 1024, 600
    viewer.SETTINGS.update(fullscreen=False, window_width=w, window_height=h)
    viewer.DB_PATH = tmp_path / "viewer.db"
    app = viewer.ViewerApp()
    try:
        app.state = "SPLASH"
        app.draw()
        lit = [(x, y) for x in range(0, w, 2) for y in range(0, h, 2) if app.screen.get_at((x, y))[:3] != (0, 0, 0)]
        xs, ys = [p[0] for p in lit], [p[1] for p in lit]
        assert abs((min(xs) + max(xs)) / 2 - w / 2) <= 4 and abs((min(ys) + max(ys)) / 2 - h / 2) <= 4, "centred"
        assert max(ys) - min(ys) <= h * viewer.SPLASH_LOGO_MAX_H + 2, "nothing below it: no spinner, no text"
        assert max(xs) - min(xs) <= w * viewer.SPLASH_LOGO_MAX_W + 2
        app._logo_surf = None                       # no logo file: a black screen, nothing else
        app.draw()
        assert all(app.screen.get_at((x, y))[:3] == (0, 0, 0) for x in range(0, w, 16) for y in range(0, h, 16))
    finally:
        pygame.display.quit()
