"""The boot screen: the logo and the spinner below it (an Android-style arc), from
the boot splash (Plymouth) to the viewer's start-up screen, at the same size,
place and point of the animation, and nothing else on the screen."""

import configparser
import math
import re
import threading
import time

import pytest

from app import bootsplash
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
    assert 'Image("logo.png")' in script and 'Image("arc-" + i + ".png")' in script
    assert "Plymouth.SetRefreshFunction(refresh)" in script
    # balanced braces / parentheses: a broken script shows a black screen at boot
    code = re.sub(r"#.*", "", script)
    assert code.count("{") == code.count("}") and code.count("(") == code.count(")")


def test_splash_and_viewer_draw_the_same_screen():
    """Plymouth's script repeats app/bootsplash.py's numbers: same logo, same wheel,
    same place, same speed, so nothing moves when the viewer takes over."""
    script = (PLY / "amonavision.script").read_text()
    B = bootsplash
    def number(pattern):
        return float(re.search(pattern, script, re.M).group(1))
    assert number(r"width \* ([\d.]+) / global\.logo\.image\.GetWidth\(\)") == B.LOGO_MAX_W
    assert number(r"height \* ([\d.]+) / global\.logo\.image\.GetHeight\(\)") == B.LOGO_MAX_H
    assert "if (scale > 1)" in script, "never enlarged, like min(..., 1.0)"
    assert number(r"d = Math\.Int\(height \* ([\d.]+)\);") == B.WHEEL_SIZE
    assert number(r"logo_y \+ logo_h \+ Math\.Int\(height \* ([\d.]+)\) \+ d / 2") == B.WHEEL_GAP
    # the arc's animation: same constants, same formula (transcribed line by line)
    for name in ("ARC_FRAMES", "ARC_MIN", "ARC_MAX", "ARC_CYCLE", "ARC_SPIN"):
        assert number(rf"^{name} = ([\d.]+);") == getattr(B, name), name
    for line in ("n = Math.Int(global.wheel.time / global.ARC_CYCLE);",
                 "p = global.wheel.time / global.ARC_CYCLE - n;",
                 "e = (1 - Math.Cos(Math.Pi * p * 2)) / 2;",
                 "sweep = global.ARC_MIN + span * e;",
                 "e = (1 - Math.Cos(Math.Pi * (p * 2 - 1))) / 2;",
                 "sweep = global.ARC_MAX - span * e;",
                 "tail = n * span + span * e;",
                 "angle = tail + (n + p) * global.ARC_SPIN;",
                 "tail = tail + sweep - (global.ARC_MIN + span * frame / (global.ARC_FRAMES - 1));",
                 "frame = Math.Int((sweep - global.ARC_MIN) / span * (global.ARC_FRAMES - 1) + 0.5);",
                 # Image.Rotate turns clockwise for a positive angle: measured on AmonaVision3
                 "turned = global.wheel.frames[frame].Rotate(angle * Math.Pi / 180);",
                 "global.wheel.time = duration;"):
        assert line in script, line
    # 50 refreshes a second between Plymouth's clock ticks
    assert "global.wheel.time = global.wheel.time + 0.02;" in script


def test_layout_math():
    # AmonaVision3's panel, the logo and the wheel
    x, y, w, h = bootsplash.logo_box(1920, 1280, 1167, 800)
    assert (x, y, w, h) == (587, 384, 746, 512)
    cx, cy, d = bootsplash.wheel_box(1920, 1280, h)
    assert (cx, d) == (960, 83) and cy == 384 + 512 + 76 + 41.5
    assert bootsplash.logo_box(400, 300, 1167, 800)[2:] == (175, 120)   # the height limits it
    assert bootsplash.logo_box(5000, 5000, 1167, 800)[2:] == (1167, 800), "never enlarged"



def test_arc_animation_is_continuous_and_clockwise():
    B = bootsplash
    assert B.arc_state(0) == (0, 0.0)
    assert B.arc_state(B.ARC_CYCLE / 2)[0] == B.ARC_FRAMES - 1, "longest half way"
    frames, last_head, last_tail = set(), None, None
    for k in range(4000):                                 # 4000 steps of 5 ms: 20 s
        frame, tail = B.arc_state(k * 0.005)
        assert 0 <= frame < B.ARC_FRAMES and 0 <= tail < 360
        frames.add(frame)
        head = (tail + B.ARC_MIN + (B.ARC_MAX - B.ARC_MIN) * frame / (B.ARC_FRAMES - 1)) % 360
        if last_tail is not None:
            # both ends only ever move clockwise, and never jump
            assert (tail - last_tail) % 360 < 12, ("the tail went back or jumped", k, last_tail, tail)
            assert (head - last_head) % 360 < 12, ("the head went back or jumped", k, last_head, head)
        last_head, last_tail = head, tail
    assert frames == set(range(B.ARC_FRAMES)), "every frame is used"


def test_viewer_continues_plymouths_clock(tmp_path):
    import os
    pid = tmp_path / "pid"
    assert abs(bootsplash.splash_clock_origin(pid) - time.monotonic()) < 0.5, "no Plymouth: now"
    pid.write_text(str(os.getpid()))                      # a process that started a while ago
    with open(f"/proc/{os.getpid()}/stat") as f:
        started = int(f.read().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
    age = time.clock_gettime(time.CLOCK_BOOTTIME) - started
    assert bootsplash.splash_clock_origin(pid) == pytest.approx(time.monotonic() - age, abs=0.1)
    pid.write_text("999999999")
    assert abs(bootsplash.splash_clock_origin(pid) - time.monotonic()) < 0.5, "gone: now"


def test_arc_frames_grow_clockwise_from_12_oclock():
    pygame = pytest.importorskip("pygame")
    folder = PROJECT_ROOT / "assets" / "spinner"
    assert sorted(folder.glob("arc-*.png")) == sorted(folder / f"arc-{i}.png" for i in range(bootsplash.ARC_FRAMES))
    lengths = []
    for i in range(bootsplash.ARC_FRAMES):
        img = pygame.image.load(str(folder / f"arc-{i}.png"))
        w, h = img.get_size()
        assert w == h and img.get_flags() & pygame.SRCALPHA
        c, r = w / 2, w * 0.40
        on = [img.get_at((int(c + r * math.sin(math.radians(a))), int(c - r * math.cos(math.radians(a))))).a > 128
              for a in range(0, 360, 2)]
        assert on[0], "the tail is at 12 o'clock"
        lengths.append(sum(on) * 2)
        assert img.get_at((int(c), int(c))).a == 0 and img.get_at((0, 0)).a == 0
    assert lengths == sorted(lengths), "longer and longer"
    assert lengths[0] < 30 and lengths[-1] > 270
    img = pygame.image.load(str(folder / f"arc-{bootsplash.ARC_FRAMES // 3}.png"))   # about 100 degrees
    w = img.get_width()
    assert img.get_at((int(w * 0.9), w // 2)).a > 128 and img.get_at((int(w * 0.1), w // 2)).a == 0, \
        "from 12 o'clock it runs clockwise, to 3 o'clock (not to 9)"


def test_release_waits_for_the_helper(tmp_path):
    pid, flag = tmp_path / "plymouth.pid", tmp_path / "release-splash"
    assert bootsplash.release_boot_splash(flag=flag, plymouth_pid=pid) is False
    assert not flag.exists(), "Plymouth not running (any start after the boot): nothing to ask"
    pid.write_text("123")

    def helper():
        while not flag.exists():
            time.sleep(0.01)
        time.sleep(0.1)
        flag.unlink()
    t = threading.Thread(target=helper)
    t.start()
    assert bootsplash.release_boot_splash(timeout=3, flag=flag, plymouth_pid=pid) is True
    t.join()
    t0 = time.monotonic()                     # no helper: give up, clean up, go on
    assert bootsplash.release_boot_splash(timeout=0.3, flag=flag, plymouth_pid=pid) is False
    assert not flag.exists() and time.monotonic() - t0 < 2


def test_setup_installs_the_theme_and_quiets_the_boot():
    for needle in ("apt-get install -y --no-install-recommends plymouth",
                   'install -m 0644 "$APP_DIR/assets/logo.png" "$PLY_THEME_DIR/logo.png"',
                   'install -m 0644 "$APP_DIR"/assets/spinner/arc-*.png "$PLY_THEME_DIR/"',
                   "install_unit amonavision-splash-release.path",
                   "install_unit amonavision-splash-release.service",
                   "systemctl enable amonavision-splash-release.path",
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
    # the viewer asks right before it opens the display; root does it
    path_unit = (PROJECT_ROOT / "amonavision-splash-release.path").read_text()
    assert f"PathExists={bootsplash.RELEASE_FLAG}" in path_unit
    service = (PROJECT_ROOT / "amonavision-splash-release.service").read_text()
    start = re.search(r"^ExecStart=(.*)$", service, re.M).group(1)
    assert "plymouth deactivate" in start and f"rm -f {bootsplash.RELEASE_FLAG}" in start
    assert start.index("plymouth deactivate") < start.index("rm -f"), "the flag goes once Plymouth let go"
    import inspect
    import viewer
    init = inspect.getsource(viewer.ViewerApp.__init__)
    assert init.index("release_boot_splash()") < init.index("pygame.display.init()")
    assert init.index("pygame.mixer.init(") < init.index("release_boot_splash()"), "audio first"
    # without the helper (older install) the service lets Plymouth go itself
    unit = (PROJECT_ROOT / "amonavision.service").read_text()
    pre = [ln for ln in unit.splitlines() if ln.startswith("ExecStartPre=") and "plymouth" in ln]
    assert len(pre) == 1 and pre[0].startswith("ExecStartPre=+-"), "as root, never failing the start"
    assert "[ -e /etc/systemd/system/amonavision-splash-release.path ] ||" in pre[0]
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


def test_viewer_start_up_screen_is_the_logo_and_the_turning_wheel(tmp_path, monkeypatch):
    pygame = pytest.importorskip("pygame")
    import viewer
    w, h = 1024, 600
    viewer.SETTINGS.update(fullscreen=False, window_width=w, window_height=h)
    viewer.DB_PATH = tmp_path / "viewer.db"
    app = viewer.ViewerApp()
    try:
        app.state = "SPLASH"
        x, y, lw, lh = bootsplash.logo_box(w, h, 1167, 800)
        cx, cy, d = bootsplash.wheel_box(w, h, lh)

        def lit_outside_and_wheel_head():
            app.draw()
            outside, head = [], None
            for px in range(0, w, 2):
                for py in range(0, h, 2):
                    c = app.screen.get_at((px, py))[:3]
                    if c == (0, 0, 0):
                        continue
                    in_logo = x - 2 <= px <= x + lw + 2 and y - 2 <= py <= y + lh + 2
                    in_wheel = abs(px - cx) <= d / 2 + 2 and abs(py - cy) <= d / 2 + 2
                    if not (in_logo or in_wheel):
                        outside.append((px, py))
                    elif in_wheel and (head is None or sum(c) > head[0]):
                        head = (sum(c), px, py)
            return outside, head

        monkeypatch.setattr(viewer.bootsplash, "arc_state", lambda s: (0, 0.0))      # shortest arc, at 12
        outside, head0 = lit_outside_and_wheel_head()
        assert outside == [], "nothing but the logo and the spinner"
        assert head0 and head0[2] < cy and abs(head0[1] - cx) <= 4, "the short arc at 12 o'clock"
        monkeypatch.setattr(viewer.bootsplash, "arc_state", lambda s: (0, 90.0))
        _, head90 = lit_outside_and_wheel_head()
        assert head90[1] > cx and abs(head90[2] - cy) <= 4, "turned a quarter clockwise: at 3 o'clock"
        app._logo_surf = app._wheel_surf = None     # no files: a black screen, nothing else
        app.draw()
        assert all(app.screen.get_at((px, py))[:3] == (0, 0, 0) for px in range(0, w, 16) for py in range(0, h, 16))
    finally:
        pygame.display.quit()
