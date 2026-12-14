"""Audio widget with per-application volume mixer popup."""

import typing
from typing import Any

from fabric.audio.service import Audio, AudioStream
from fabric.utils import cooldown
from fabric.widgets.box import Box
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from gi.repository import Gdk, GLib  # type: ignore

from custom_widgets.animated_scale import AnimatedScale
from modules.audio.audio_popup import AudioPopup
from utils.popup_manager import popup_manager


class AudioWidget(Box):
    """Master volume in the bar; per-app mixer popup on hover."""

    _ICONS: typing.ClassVar = {
        "muted": "󰖁",
        "low": "󰖀",
        "medium": "󰕾",
        "high": "󰓃",
        "headphones": "󰋎",
        "bluetooth": "󰂯",
    }

    def __init__(self, window, **kwargs: Any):
        super().__init__(name="audio-container", **kwargs)

        # ── bar widgets ────────────────────────────────────────
        self.scale = AnimatedScale(
            name="audio-scale",
            orientation="horizontal",
            min_value=0,
            max_value=100,
            value=0,
            h_expand=True,
            v_expand=True,
            increments=[1, 5],
        )
        self.scale.connect("change-value", self._on_scale_change)

        self.icon = Label(name="audio-icon", label=self._ICONS["medium"])

        # wrap in EventBox for hover (same pattern as Cpu)
        self.content_event_box = EventBox()
        inner = Box(orientation="h", name="audio-inner", spacing=5)
        inner.add(self.icon)
        inner.add(self.scale)
        self.content_event_box.add(inner)
        self.add(self.content_event_box)

        # ── audio service ──────────────────────────────────────
        self.audio = Audio()
        self.audio.connect("notify::speaker", self._on_speaker_changed)

        # ── popup state ────────────────────────────────────────
        self._hide_timeout_id = None
        self._show_delay_id = None

        self.popup = AudioPopup(
            parent=window,
            pointing_to=self,
            audio_service=self.audio,
            exclusivity="none",
        )

        self.content_event_box.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.popup.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
        )

        self.content_event_box.connect("enter-notify-event", self._hover_trigger)
        self.content_event_box.connect("leave-notify-event", self._on_hover_leave)
        self.popup.connect("enter-notify-event", self._on_popup_enter)
        self.popup.connect("leave-notify-event", self._on_popup_leave)
        self.popup.connect("motion-notify-event", self._on_popup_motion)

    def _on_speaker_changed(self, *_: Any):
        speaker = self.audio.speaker
        if not speaker:
            return
        speaker.connect("changed", self._update_ui)
        speaker.connect("changed", self.popup.refresh)
        self._update_ui()

    def _update_ui(self, *_: Any):
        spk: AudioStream = self.audio.speaker
        if not spk:
            return

        vol = round(spk.volume)
        desc = (spk.description or "").lower()
        muted = spk.muted

        self.scale.animate_value(vol)

        if muted or vol == 0:
            icon = self._ICONS["muted"]
        elif "headset" in spk.icon_name or "headphones" in desc:
            icon = self._ICONS["headphones"]
        elif "bluetooth" in desc:
            icon = self._ICONS["bluetooth"]
        elif vol < 30:
            icon = self._ICONS["low"]
        elif vol < 70:
            icon = self._ICONS["medium"]
        else:
            icon = self._ICONS["high"]
        self.icon.set_text(icon)

    @cooldown(0.1)
    def _on_scale_change(self, _, __, value: float):
        self.audio.speaker.volume = value

    # ── hover flow (mirrors Cpu) ───────────────────────────

    def _hover_trigger(self, *_):
        self._cancel_hide_timeout()
        if self._show_delay_id is None:
            self._show_delay_id = GLib.timeout_add(300, self._on_hover_enter)
        return False

    def _on_hover_enter(self, *_):
        self._cancel_hide_timeout()
        self._show_delay_id = None

        self.popup.refresh()  # ← populate BEFORE showing
        popup_manager.request_show(self.popup, self)
        return False

    def _on_hover_leave(self, _widget, event):
        if getattr(event, "detail", None) == Gdk.NotifyType.INFERIOR:
            return False
        if self._show_delay_id:
            GLib.source_remove(self._show_delay_id)
            self._show_delay_id = None
        self._schedule_hide()
        return False

    def _on_popup_enter(self, *_):
        self._cancel_hide_timeout()
        return False

    def _on_popup_motion(self, *_):
        if self._hide_timeout_id is not None:
            self._cancel_hide_timeout()
        return False

    def _on_popup_leave(self, _widget, event):
        if getattr(event, "detail", None) == Gdk.NotifyType.INFERIOR:
            return False
        self._schedule_hide()
        return False

    def _schedule_hide(self):
        self._cancel_hide_timeout()
        self._hide_timeout_id = GLib.timeout_add(1500, self._hide_popup)

    def _cancel_hide_timeout(self):
        if self._hide_timeout_id:
            GLib.source_remove(self._hide_timeout_id)
            self._hide_timeout_id = None

    def _hide_popup(self):
        self.popup.hide_animated()
        popup_manager.request_hide(self.popup, self)
        self._hide_timeout_id = None
        return False
