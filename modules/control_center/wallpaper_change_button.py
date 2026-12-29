"""holds the wallpaper change button."""

from fabric.utils import cooldown, exec_shell_command_async, get_relative_path
from fabric.widgets.button import Button

from custom_widgets.tinted_svg import TintedSvg


class WallpaperChangeButton(Button):
    """widget that triggers wallpaper change."""

    def __init__(self):
        self.icon = TintedSvg(
            svg_file=get_relative_path("../../assets/paintbrush.svg"),
            name="wallpaper-icon",
            size=26,
            h_align="center",
            v_align="center",
        )
        super().__init__(
            name="wallpaper-change-button",
            child=self.icon,
            on_clicked=self._change_wallpaper,
        )

        self.set_hexpand(True)
        self.set_vexpand(False)
        self.set_tooltip_text("set random wallpaper")

        # Add hover cursor
        self.connect(
            "state-flags-changed",
            lambda btn, *_: (
                (
                    btn.set_cursor("pointer")
                    if btn.get_state_flags() & 2  # type: ignore
                    else btn.set_cursor("default")
                ),
            ),
        )

    @cooldown(1)
    def _change_wallpaper(self, _):
        """Run the wallpaper change script."""
        exec_shell_command_async(
            'bash -c "' + get_relative_path('../../scripts/wallpaper_change.sh"')
        )
