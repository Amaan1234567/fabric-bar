"""Clock widget with calendar popup."""

from fabric.widgets.box import Box
from fabric.widgets.datetime import DateTime
from fabric.widgets.eventbox import EventBox
from gi.repository import Gdk, GLib  # type: ignore

from modules.clock.clock_popup import ClockPopup
from utils.popup_manager import popup_manager


class Clock(Box):
    """Clock widget with interactive calendar popup on hover."""

    def __init__(self, window, **kwargs):
        super().__init__(name="clock", **kwargs)

        self.clock = DateTime(format_string="%a, %b %d  %I:%M %p")
        self.clock.connect(
            "state-flags-changed",
            lambda btn, *_: (
                btn.set_cursor("pointer")
                if btn.get_state_flags() & 2  # type: ignore
                else btn.set_cursor("default")
            ),
        )

        # wrap in EventBox for hover
        self.content_event_box = EventBox()
        self.content_event_box.add(self.clock)
        self.add(self.content_event_box)

        # ── popup state ────────────────────────────────────────
        self._hide_timeout_id = None
        self._show_delay_id = None

        self.popup = ClockPopup(
            parent=window,
            pointing_to=self,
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

        # ── tick for popup time update ─────────────────────────
        GLib.timeout_add(1000, self._tick)

    # ── tick ────────────────────────────────────────────────────

    def _tick(self):
        if self.popup.get_visible():
            self.popup.update()
        return True

    # ── hover flow ──────────────────────────────────────────────

    def _hover_trigger(self, *_):
        self._cancel_hide_timeout()
        if self._show_delay_id is None:
            self._show_delay_id = GLib.timeout_add(300, self._on_hover_enter)
        return False

    def _on_hover_enter(self, *_):
        self._cancel_hide_timeout()
        self._show_delay_id = None
        self.popup.update()
        popup_manager.request_show(self.popup, self)
        return False

    def _on_hover_leave(self, _widget, event):
        if getattr(event, "detail", None) == Gdk.NotifyType.INFERIOR:
            return False
        self._schedule_hide()
        if self._show_delay_id:
            GLib.source_remove(self._show_delay_id)
            self._show_delay_id = None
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
        self._hide_timeout_id = GLib.timeout_add(1000, self._hide_popup)

    def _cancel_hide_timeout(self):
        if self._hide_timeout_id:
            GLib.source_remove(self._hide_timeout_id)
            self._hide_timeout_id = None

    def _hide_popup(self):
        self.popup.hide_animated()
        popup_manager.request_hide(self.popup, self)
        self._hide_timeout_id = None
        return False
