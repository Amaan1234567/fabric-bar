"""contains notification Popups widget and the window that it belongs to."""

import os

from fabric.notifications.service import Notification
from fabric.utils import get_relative_path, invoke_repeater
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.label import Label
from gi.repository import GdkPixbuf, GLib, Gtk  # type: ignore
from loguru import logger

from custom_widgets.animated_revealer import AnimatedRevealerBox
from custom_widgets.image_rounded import CustomImage
from utils.helper_functions import pixbuf_cropping_if_image_is_not_1_1, truncate
from utils.variables import APP_ICON_MAP

NOTIFICATION_TIMEOUT = 3 * 1000
NOTIFICATION_TIMEOUT_WITH_ACTIONS = 5 * 1000
NOTIFICATION_IMAGE_SIZE = 160
NOTIFICATION_BUTTONS_WRAP_THRESHOLD = 2
NOTIFICATION_TRANSITION_DURATION = 700


class NotificationPopup(Box):
    """the notification popup."""

    def __init__(self, notification: Notification, **kwargs):
        super().__init__(
            name="notification",
            orientation="v",
            spacing=5,
            h_align="fill",
            h_expand=True,
            v_expand=True,
            size=(0, -1),
        )

        self._deleting = False

        self.column_content = Box(
            orientation="v",
            spacing=5,
            h_align="fill",
            h_expand=True,
            v_expand=True,
        )
        self.row_content = Box(
            name="notification-content",
            orientation="h",
            spacing=10,
            h_align="fill",
            h_expand=True,
            v_expand=True,
        )
        self._notification = notification
        self.image = None
        if image_pixbuf := self._load_notification_pixbuf(self._notification):
            self.image = CustomImage(
                name="notification-thumbnail",
                pixbuf=image_pixbuf.scale_simple(
                    NOTIFICATION_IMAGE_SIZE,
                    NOTIFICATION_IMAGE_SIZE,
                    GdkPixbuf.InterpType.BILINEAR,
                ),
            )
            self.row_content.add(self.image)

        self.right_content = Box(
            name="notification-info",
            orientation="v",
            h_expand=True,
            v_expand=True,
            v_align="fill",
        )
        self.notification_title = Label(
            name="notification-title",
            label=truncate(self._notification.summary, 20),
            h_align="fill",
            line_wrap="word",
        )
        self.notification_dynamic_pad = Box(v_expand=True)
        self.notification_body = Label(
            name="notification-body",
            label=truncate(self._notification.body, 50),
            h_align="fill",
            h_expand=True,
            line_wrap="word-char",
        )
        self.right_content.children = [
            self.notification_title,
            self.notification_dynamic_pad,
            self.notification_body,
        ]
        self.row_content.add(self.right_content)
        self.close_button = Button(
            "󰅙",
            name="notification-close-button",
            v_align="start",
            h_align="end",
            on_clicked=lambda *_: self._notification.close(),
        )
        self.row_content.add(self.close_button)
        self.column_content.add(self.row_content)
        if actions := self._notification.actions:
            self.right_content.add(
                Box(
                    name="action-buttons",
                    spacing=4,
                    orientation="v",
                    children=[
                        Box(
                            spacing=4,
                            orientation="h",
                            children=[
                                Button(
                                    h_expand=True,
                                    v_expand=True,
                                    label=action.label,
                                    on_clicked=lambda *_, action=action: (
                                        action.invoke()
                                    ),
                                )
                                for action in actions[
                                    i : i + NOTIFICATION_BUTTONS_WRAP_THRESHOLD
                                ]
                            ],
                        )
                        for i in range(
                            0, len(actions), NOTIFICATION_BUTTONS_WRAP_THRESHOLD
                        )
                    ],
                )
            )

        self.revealer = AnimatedRevealerBox(
            name="notification-revealer",
            child=self.column_content,
            origin="top",
            open_config={
                "spring": None,
                "bezier": (0.3, -0.06, 0, 1.02),
                "duration_ms": 250,
                "scale_from": 0.78,
                "slide_offset": 28.0,
                "corner_radius": 14.0,
                "fade": False,
                "reverse_on_close": True,
            },
            # close_config={
            #     "spring": None,
            #     "bezier": (0.3, -0.06, 0, 1.02),
            #     "duration_ms": 250,
            #     "scale_from": 1.0,
            #     "scale_to": 0.84,
            #     "slide_offset": 28.0,
            #     "fade": True,
            # },
            child_revealed=False,
        )
        self.add(self.revealer)

        self._close_signal_id = self._notification.connect(
            "closed",
            self._close_notification,
        )

        # automatically close the notification after the timeout period
        if len(self._notification.actions) != 0:
            invoke_repeater(
                NOTIFICATION_TIMEOUT_WITH_ACTIONS,
                lambda *_: (self._notification.close("expired"), False)[1],
                initial_call=False,
            )
        else:
            invoke_repeater(
                NOTIFICATION_TIMEOUT,
                lambda *_: (self._notification.close("expired"), False)[1],
                initial_call=False,
            )

    def _delete_self(self):
        if self._deleting:
            return False
        self._deleting = True
        parent.remove(self) if (parent := self.get_parent()) else None
        self.destroy()
        return False

    def _close_notification(self):
        if hasattr(self, "_close_signal_id"):
            self._notification.disconnect(self._close_signal_id)
            del self._close_signal_id
        self.revealer.hide_animated(on_complete=self._delete_self)
        GLib.timeout_add(NOTIFICATION_TRANSITION_DURATION + 100, self._delete_self)

    def _load_notification_pixbuf(
        self, notification: Notification
    ) -> GdkPixbuf.Pixbuf | None:
        try:
            if getattr(notification, "image_pixbuf", None):
                return pixbuf_cropping_if_image_is_not_1_1(notification.image_pixbuf)

            if getattr(notification, "image_data", None):
                loader = GdkPixbuf.PixbufLoader()
                loader.write(notification.image_data, 1)
                loader.close()
                return pixbuf_cropping_if_image_is_not_1_1(loader.get_pixbuf())

            if getattr(notification, "image_path", None) and os.path.exists(
                notification.image_path
            ):
                logger.info("trying to find image in path")
                return pixbuf_cropping_if_image_is_not_1_1(
                    GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        notification.image_path,
                        NOTIFICATION_IMAGE_SIZE,
                        NOTIFICATION_IMAGE_SIZE,
                        True,
                    )
                )

            if getattr(notification, "app_icon", None):
                app_icon = notification.app_icon
                # Try as file path first
                if os.path.exists(app_icon):
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        app_icon,
                        NOTIFICATION_IMAGE_SIZE,
                        NOTIFICATION_IMAGE_SIZE,
                        True,
                    )
                logger.info("trying to find icon in theme")
                # Otherwise, try from icon theme
                theme = Gtk.IconTheme.get_default()
                info = theme.lookup_icon(app_icon, NOTIFICATION_IMAGE_SIZE, 0)
                if info:
                    icon_pixbuf = info.load_icon()
                    return pixbuf_cropping_if_image_is_not_1_1(icon_pixbuf)
        except Exception as e:
            logger.exception(f"Failed to load notification icon: {e}")
        if path := APP_ICON_MAP.get(self._notification.app_name.lower()):
            return pixbuf_cropping_if_image_is_not_1_1(
                GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    get_relative_path(f"../../{path}"),
                    NOTIFICATION_IMAGE_SIZE,
                    NOTIFICATION_IMAGE_SIZE,
                    True,
                )
            )
        return pixbuf_cropping_if_image_is_not_1_1(
            GdkPixbuf.Pixbuf.new_from_file_at_scale(
                get_relative_path("../../assets/default_notification_pic.png"),
                NOTIFICATION_IMAGE_SIZE,
                NOTIFICATION_IMAGE_SIZE,
                True,
            )
        )
