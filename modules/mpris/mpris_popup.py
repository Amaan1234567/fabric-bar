"""hold mpris popup."""

from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow
from modules.mpris.mpris_player_stack import MprisPlayerStack


class MprisPopup(PopupWindow):
    """mpris popup window."""

    def __init__(self, parent, pointing_to, **kwargs):
        open_cfg = kwargs.pop(
                    "open_config",
                    {
                        "spring": 0.5,  # damping ratio
                        "duration_ms": 650,  # settle time
                        "clip_mode": "rounded",
                        "corner_radius": 14.0,
                        "scale_from": 0.84,
                        "slide_offset": 24.0,
                        "fade": False,
                        "reverse_on_close": True,
                    },
                )

        super().__init__(
            parent=parent,
            pointing_to=pointing_to,
            origin=kwargs.pop("origin", "top"),
            open_config=open_cfg,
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
