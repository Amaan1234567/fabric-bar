"""holds the notification window widget."""

from typing import cast

from fabric.notifications.service import Notification
from fabric.utils.helpers import exec_shell_command_async, get_relative_path
from fabric.widgets.box import Box
from fabric.widgets.wayland import WaylandWindow
from gi.repository import GLib  # type: ignore

from modules.notification.notification_popup import NotificationPopup
from services.notification_service import NotificationService


class NotificationPopupWindow(WaylandWindow):
    """The window that holds all the Notification Popups."""

    def __init__(self, app_data, **kwargs):
        super().__init__(
            title="fabric-notifications",
            name="notifications-popup",
            type="popup",
            margin="26px 26px 26px 26px",
            layer="top",
            anchor="top right",
            exclusivity="none",
            v_expand=True,
            visible=True,
            **kwargs,
        )
        self.app_data = app_data
        self.notifications_service: NotificationService = app_data.notification_service
        self.notifications_service.connect("notification-added", self._add_notification)

        self.content = Box(
            orientation="v",
            spacing=20,
            v_expand=True,
            v_align="start",
            h_align="fill",
            size=2,
        )
        self.add(self.content)
        self._dnd_on = self.notifications_service.dnd
        self.notifications_service.connect("dnd_toggled", self._set_dnd_status)

        self.show_all()

    def _set_dnd_status(self, _, is_dnd_on):
        self._dnd_on = is_dnd_on

    def _add_notification(self, _, notification):
        if self._dnd_on:
            return

        notification_widget = NotificationPopup(
            cast(
                Notification,
                notification,
            )
        )
        self.content.add(notification_widget)
        notification_widget.show_all()

        def _start_reveal():
            if notification_widget.get_parent() is not None:
                notification_widget.revealer.reveal()
            return False

        GLib.idle_add(_start_reveal)
        exec_shell_command_async(
            "aplay " + get_relative_path("../../assets/notification_sound.wav")
        )
