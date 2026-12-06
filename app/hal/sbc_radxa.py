"""Radxa boards (ZERO 3, Cubie A7Z) — partly verified.

Audio and video decoding have generic, board-safe defaults (SDL mixer at
48 kHz, software H.264 through libavcodec), so the viewer runs on any Radxa
board; a profile value overrides each default. Shown working on the Cubie A7Z
with a DisplayPort monitor (docs/hardware/radxa-cubie-a7z.md). Thermal, fan,
watchdog and buttons still need data from a real board: those methods raise
NotImplementedError saying what is missing (buttons report "unavailable", so
the frame runs without them).
"""
from __future__ import annotations

import logging
from typing import Callable

from .base import (
    THROTTLING_UNAVAILABLE,
    Audio,
    Buttons,
    Fan,
    ThrottleInfo,
    Thermal,
    VideoDecode,
    Watchdog,
)


class RadxaThermal(Thermal):
    def read_celsius(self) -> float | None:
        # TODO: suggestion only — find the SoC zone under /sys/class/thermal/
        # (thermal_zone*/type) on a real board, put it in the profile's
        # thermal.path and read it like Rpi4Thermal does.
        raise NotImplementedError(f"thermal read for SBC '{self.sbc.id}' (TODO: thermal.path)")

    def throttling(self) -> ThrottleInfo:
        # No direct equivalent of the Pi's throttling history: "not available", not an error.
        return THROTTLING_UNAVAILABLE


class RadxaButtons(Buttons):
    _warned = False

    @property
    def available(self) -> bool:
        # TODO: GPIO library and (gpiochip, line) for each header pin.
        if not self._warned:
            self._warned = True
            logging.getLogger("AmonaVisionViewer").warning(
                "Buttons not implemented for SBC '%s' yet (TODO). Hardware buttons disabled.", self.sbc.id)
        return False

    def attach(self, pin: int, on_press: Callable[[], None], on_release: Callable[[], None]) -> None:
        raise NotImplementedError(f"buttons for SBC '{self.sbc.id}' (TODO: GPIO backend and pins)")

    def close(self) -> None:
        pass   # nothing was attached


class RadxaAudio(Audio):
    # Generic, board-safe defaults for PipeWire/SDL on any Debian board. A
    # verified board overrides these in profiles/sbc/<id>.yaml (audio.mixer_* /
    # audio.record_*); until then these let the viewer open its mixer instead of
    # crashing. The HDMI sink / mic names stay None (shell scripts auto-detect).
    _DEFAULTS = dict(mixer_frequency=48000, mixer_size=-16, mixer_channels=2,
                     mixer_buffer=4096, record_samplerate=48000, record_channels=1)

    def _val(self, key: str):
        v = self.sbc.audio.get(key)
        return self._DEFAULTS[key] if v is None else v

    def mixer_params(self) -> dict:
        return dict(frequency=self._val("mixer_frequency"), size=self._val("mixer_size"),
                    channels=self._val("mixer_channels"), buffer=self._val("mixer_buffer"))

    def record_samplerate(self) -> int:
        return int(self._val("record_samplerate"))

    def record_channels(self) -> int:
        return int(self._val("record_channels"))

    def shell_env(self) -> dict[str, str | None]:
        # Unknown names stay None: the shell scripts then keep their own fallbacks.
        a = self.sbc.audio
        return {
            "AV_HDMI_SINK_RE": a.get("hdmi_sink_pattern"),
            "AV_MIC_SOURCE_RE": a.get("mic_source_pattern"),
            "AV_HDMI_PW_DEVICE": a.get("hdmi_pipewire_device"),
            "AV_HDMI_ALSA_CARD": a.get("hdmi_alsa_card"),
        }


class RadxaVideoDecode(VideoDecode):
    def ff_opts(self, has_external_voice: bool) -> dict:
        # Software decode by default (libavcodec); a verified board can name a
        # hardware decoder in profiles/sbc/<id>.yaml (video.decoder) and it is
        # passed to ffpyplayer as 'vd' just like the Pi's h264_v4l2m2m.
        v = self.sbc.video
        opts = {'an': has_external_voice, 'paused': False,
                'threads': str(v.get("threads") or 4)}
        decoder = v.get("decoder")
        if decoder:
            opts['vd'] = decoder
        return opts


class RadxaFan(Fan):
    def read_pwm(self) -> dict:
        raise NotImplementedError(f"fan PWM for SBC '{self.sbc.id}' (TODO: fan.*)")


class RadxaWatchdog(Watchdog):
    def status(self) -> dict:
        raise NotImplementedError(f"watchdog for SBC '{self.sbc.id}' (TODO: watchdog.*)")


COMPONENTS = {
    "thermal": RadxaThermal,
    "buttons": RadxaButtons,
    "audio": RadxaAudio,
    "video": RadxaVideoDecode,
    "fan": RadxaFan,
    "watchdog": RadxaWatchdog,
}
