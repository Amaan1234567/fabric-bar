"""A theme selector window that allows users to preview and apply different color themes for their terminal and bar."""

import os
import shutil
import subprocess

from fabric.utils.helpers import cooldown, exec_shell_command
from fabric.widgets.box import Box
from fabric.widgets.button import Button
from fabric.widgets.entry import Entry
from fabric.widgets.eventbox import EventBox
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.widgets.wayland import WaylandWindow as Window
from gi.repository import Gdk, GLib  # type: ignore
from loguru import logger
from rapidfuzz import process
from rapidfuzz.distance import SmithWaterman

from custom_widgets.animated_revealer import AnimatedRevealerBox

# Configuration
# Update path to be relative to your project root or use an absolute path
COLORS_CSS_PATH = os.path.expanduser("~/fabric-bar/styles/colors.css")
BACKUP_CSS_PATH = COLORS_CSS_PATH + ".bak"


def get_themes():
    """Get the list of available themes from wallust."""
    result = subprocess.run(
        ["wallust", "theme", "--help"], capture_output=True, text=True, check=True
    )
    output = result.stdout
    start = output.find("[possible values: ")
    end = output.find("]", start)
    themes_str = output[start + 18 : end]
    return [t.strip() for t in themes_str.split(",")]


class ThemeSelector(Window):
    """A window for selecting and previewing color themes."""

    def __init__(self, **kwargs):
        super().__init__(
            name="theme-selector-window",
            title="theme_selector",
            layer="top",
            anchor="center",
            exclusivity="auto",
            keyboard_mode="exclusive",
            visible=False,
            type="top-level",
            **kwargs,
        )

        self.backup_created = False
        self.themes = get_themes()
        logger.info(f"Available themes: {self.themes}")
        self.content = Box(name="main-theme-container", orientation="v", spacing=10)
        self.scrolling = ScrolledWindow(name="themes-scroll")
        self.theme_box = Box(name="themes-container", orientation="v")
        self.search_entry = Entry(placeholder="Search a theme...", name="search-entry")
        self.search_entry.connect("changed", self._on_search_changed)
        self.content.add(self.search_entry)
        self.buttons_key_map = {}
        for theme in self.themes:
            # We use on_enter_notify_event to trigger a preview while hovering
            btn = Button(label=theme)
            btn.connect(
                "focus-in-event",
                lambda *args, t=theme: self.preview_theme(t),
            )
            btn.connect("clicked", lambda *args, t=theme: self._apply_theme(t))
            self.theme_box.add(btn)
            self.buttons_key_map[theme] = btn

        self.scrolling.add(self.theme_box)
        self.content.add(self.scrolling)
        self.revealer = AnimatedRevealerBox(
            name="theme-selector-revealer",
            child=self.content,
            origin="bottom",
            open_config={
                "spring": None,
                "bezier": (0.3, -0.06, 0, 1.02),
                "duration_ms": 250,
                "scale_from": 0.78,
                "slide_offset": 28.0,
                "corner_radius": 15.0,
                "fade": False,
                "reverse_on_close": True,
            },
        )
        self.event_box = EventBox(child=self.revealer, name="theme-selector-eventbox")
        self.event_box.connect("key-release-event", self._handle_key_press)

        self.children = [self.event_box]
        self.is_hidden = True

    def _on_search_changed(self, entry):
        search_text = entry.get_text().capitalize()
        if search_text == "":
            for child in self.theme_box.children:
                self.theme_box.remove(child)
            for theme in self.themes:
                btn = self.buttons_key_map[theme]
                self.theme_box.add(btn)
            self.theme_box.show_all()
            return

        matches = [
            match[0]
            for match in process.extract(
                search_text,
                self.themes,
                scorer=SmithWaterman.normalized_similarity,
                limit=5,
            )
        ]
        for child in self.theme_box.children:
            self.theme_box.remove(child)
        for match in matches:
            btn = self.buttons_key_map[match]
            self.theme_box.add(btn)
        self.theme_box.show_all()

    def show(self):
        super().show()
        # Ensure it has focus after showing
        self.revealer.set_reveal_child(True)
        GLib.timeout_add(250, self.search_entry.grab_focus)

    def _handle_key_press(self, _, key: Gdk.EventKey):
        if key.keyval == Gdk.KEY_Escape:  # type: ignore
            self._revert()
            self.toggle_window()
        elif key.keyval == Gdk.KEY_Return:  # type: ignore
            self._confirm()
        return True  # Return True to indicate the event was handled

    def ansi_to_hex(self, ansi_color):
        """Convert an ANSI color code to HEX format. The input is expected to be in the format."""
        # Remove ANSI escape codes and convert to HEX
        ansi_color_array = (
            ansi_color.replace("\x1b[48;2", "")
            .replace("\x1b[49m", "")
            .replace("m", "")
            .strip()
            .split(";")[1:]
        )
        int_color = 1
        for _, val in enumerate(ansi_color_array):
            int_color *= int(val)
        r, g, b = map(int, ansi_color_array)
        return f"#{r:02x}{g:02x}{b:02x}"

    def apply_color_scheme(self, theme):
        """Apply the given color scheme to the COLORS_CSS_PATH file. The theme is expected to
        be a list of 16 HEX color codes corresponding to ANSI colors.
        """
        theme_schema = f""":vars {{
    --cursor: lighter({theme[12]});
    --background: darker({theme[0]});
    --foreground: lighter({theme[12]});
    --color0:  {theme[0]};
    --color1:  {theme[1]};
    --color2:  {theme[2]};
    --color3:  {theme[3]};
    --color4:  {theme[4]};
    --color5:  {theme[5]};
    --color6:  {theme[6]};
    --color7:  {theme[7]};
    --color8:  {theme[8]};
    --color9:  {theme[9]};
    --color10: {theme[10]};
    --color11: {theme[11]};
    --color12: {theme[12]};
    --color13: {theme[13]};
    --color14: {theme[14]};
    --color15: {theme[15]};
    --backgroundWaybar: alpha({theme[0]},0.65);
}}"""
        with open(COLORS_CSS_PATH, "w", encoding="utf-8") as f:
            f.write(theme_schema)

    @cooldown(0.2)
    def preview_theme(self, theme):
        """Previews theme temporarily by applying it, and sets up a backup to revert if needed."""
        if not self.backup_created and os.path.exists(COLORS_CSS_PATH):
            shutil.copy2(COLORS_CSS_PATH, BACKUP_CSS_PATH)
            self.backup_created = True

        # Apply theme
        # If preview is True, it runs with --preview, otherwise standard
        cmd = ["wallust", "theme", theme, "--preview"]
        output = subprocess.run(cmd, capture_output=True, text=True, check=True)
        logger.debug("obtained theme: ", repr(output.stdout))
        theme = [
            self.ansi_to_hex(color)
            for color in output.stdout.split("    ")[:-1]
            if color
        ]
        self.apply_color_scheme(theme)

    def _apply_theme(self, theme):
        exec_shell_command(f"wallust theme {theme}")
        self.toggle_window()

    def _revert(self):
        if self.backup_created and os.path.exists(BACKUP_CSS_PATH):
            shutil.move(BACKUP_CSS_PATH, COLORS_CSS_PATH)
            self.backup_created = False

    def _confirm(self):
        if self.backup_created and os.path.exists(BACKUP_CSS_PATH):
            os.remove(BACKUP_CSS_PATH)
            self.backup_created = False
        self.toggle_window()

    def toggle_window(self):
        """Toggle the visibility of the theme selector window."""
        if self.is_hidden:
            self.show()
            self.revealer.set_reveal_child(True)
        else:
            self.revealer.set_reveal_child(False)
            GLib.timeout_add(250, self.hide)
        self.is_hidden = not self.is_hidden
