"""Singleton that ensures only one popup is visible at a time."""

from griffe import Object

from custom_widgets.popup_window import PopupWindow  # type: ignore


def _show_popup(popup) -> None:
    if hasattr(popup, "reveal"):
        popup.reveal()
    else:
        popup.set_visible(True)


def _hide_popup_window(popup) -> None:
    if hasattr(popup, "hide_animated"):
        popup.hide_animated()
    else:
        popup.set_visible(False)


class _PopupManager:
    """Tracks the currently-visible popup and hides it when a new one requests focus."""

    def __init__(self):
        self._current_popup = None
        self._current_widget = None  # the bar widget that owns the current popup

    def request_show(self, popup: PopupWindow, owner: Object):
        """Called by a widget when it wants to show its popup.

        If a different popup is already visible, hide it first.

        Args:
            popup: The PopupWindow to show.
            owner: The bar widget (Cpu, Memory, etc.) that owns this popup.

        """
        if self._current_popup is popup:
            _show_popup(popup)
            return

        # Hide the previous popup when switching to another one
        if self._current_popup is not None and self._current_popup.get_visible():
            self._hide(self._current_popup, self._current_widget)

        _show_popup(popup)
        self._current_popup = popup
        self._current_widget = owner

    def request_hide(self, popup, _):
        """Called when a popup hides — clears the reference so
        the next request_show doesn't try to hide an already-hidden popup.
        """
        if self._current_popup is popup:
            self._current_popup = None
            self._current_widget = None

    @staticmethod
    def _hide(popup, owner):
        _hide_popup_window(popup)
        if hasattr(owner, "_cancel_hide_timeout"):
            owner._cancel_hide_timeout()


# module-level singleton — every widget imports this same instance
popup_manager = _PopupManager()
