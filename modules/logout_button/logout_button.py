"""holds the logout button."""

from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox

from modules.logout_button.logout_popup import LogoutPopup  # type: ignore


class LogoutButton(Box):
    """logout trigger button."""

    def __init__(self, window, **kwargs):
        super().__init__(**kwargs, name="logout-button-container")
        self.window = window
        self.button = Button(label="⏻", name="logout")
        self.content = EventBox(
            on_button_release_event=self._trigger_logout,
            on_enter_notify_event=lambda *a: self.popup.on_popup_enter(),
            on_leave_notify_event=lambda *a: self.popup.on_popup_leave(),
        )

        self.content.add(self.button)
        self.add(self.content)

        self.popup = LogoutPopup(parent=window, pointing_to=self)

    def _trigger_logout(self, *_):
        self.popup.toggle_popup()
        return True
