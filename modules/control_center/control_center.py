"""contains the control center widget."""

from fabric.utils import cooldown
from fabric.widgets.box import Box

from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow
from modules.control_center.bluetooth_toggle import BluetoothToggle
from modules.control_center.brightness_slider import BrightnessSlider
from modules.control_center.gamemode_toggle import GamemodeToggleButton
from modules.control_center.mic_toggle_button import MicToggle
from modules.control_center.notifications_panel import NotificationsPanel
from modules.control_center.performance_toggle import PerformanceToggle
from modules.control_center.wallpaper_change_button import WallpaperChangeButton
from modules.control_center.wifi_toggle_button import WifiToggle


class ControlCenter(PopupWindow):
    """control center widget."""

    def __init__(self, app_data, parent, pointing_to, monitor=0, **kwargs):
        open_cfg = kwargs.pop(
            "open_config",
            {
                "duration_ms": 350,
                "bezier": (0.3, -0.06, 0.0, 1.02),
                "clip_mode": "rounded",
                "corner_radius": 14.0,
                "scale_from": 0.84,
                "slide_offset": 34.0,
                "reverse_on_close": True,
            },
        )
        close_cfg = kwargs.pop(
            "close_config",
            {
                "duration_ms": 300,
                "bezier": (0.4, 0.0, 1.0, 1.0),
                "clip_mode": "rounded",
                "corner_radius": 14.0,
                "scale_from": 1.0,
                "scale_to": 0.95,
                "slide_offset": 10.0,
                "fade": True,
            },
        )

        super().__init__(
            name="control-center_window",
            layer="top",
            title="control_center",
            anchor="top right",
            origin=kwargs.pop("origin", "top-right"),
            open_config=open_cfg,
            close_config=close_cfg,
            hide_on_close_complete=True,
            exclusivity="none",
            visible=False,
            type="popup",
            margin="30px 0px 0px 0px",
            parent=parent,
            pointing_to=pointing_to,
            monitor=monitor,
            h_expand=False,
            v_expand=False,
            **kwargs,
        )

        self.small_toggles = Box(
            orientation="h",
            h_align="center",
            spacing=15,
            children=[
                WifiToggle(),
                BluetoothToggle(),
                WallpaperChangeButton(),
                MicToggle(),
                GamemodeToggleButton(),
            ],
        )
        self.small_toggles.set_homogeneous(True)
        self.med_toggles = Box(
            orientation="h",
            h_align="fill",
            spacing=10,
            children=[PerformanceToggle(), BrightnessSlider()],
            h_expand=True,
        )
        self.med_toggles.set_homogeneous(True)
        self.control_center_content = Box(
            name="control-center", orientation="v", h_align="center", spacing=20
        )
        self.control_center_content.add(self.small_toggles)
        self.control_center_content.add(self.med_toggles)
        self.control_center_content.add(NotificationsPanel(app_data=app_data))

        self.add(self.control_center_content)
        self.control_center_content.show_all()

    @cooldown(0.35)
    def toggle_control_center(self):
        """Toggles control center."""
        if self.get_visible() and getattr(self, "revealed", True):
            self.hide_animated()
        else:
            self.reveal()
