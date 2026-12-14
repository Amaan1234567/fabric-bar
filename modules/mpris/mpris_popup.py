"""hold mpris popup."""

from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow
from modules.mpris.mpris_player_stack import MprisPlayerStack


class MprisPopup(PopupWindow):
    """mpris popup window."""

    def __init__(self, parent, pointing_to, **kwargs):
        open_cfg = kwargs.pop(
            "open_config",
            {
                "duration_ms": 450,
                "bezier": (0.3, -0.06, 0.0, 1.02),
                "clip_mode": "rounded",
                "corner_radius": 14.0,
                "scale_from": 0.94,
                "slide_offset": 14.0,
                "reverse_on_close": True,
            },
        )
        close_cfg = kwargs.pop(
            "close_config",
            {
                "duration_ms": 250,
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
            parent=parent,
            pointing_to=pointing_to,
            origin=kwargs.pop("origin", "top"),
            open_config=open_cfg,
            close_config=close_cfg,
            hide_on_close_complete=True,
            layer="top",
            name="mpris-overlay-window",
            type="popup",
            anchor="top right",
            title="fabric-mpris-popup",
            visible=False,
            v_expand=False,
            h_expand=False,
            **kwargs,
        )

        self.player_stack = MprisPlayerStack()
        self.add(self.player_stack)
        self.player_stack.show_all()
