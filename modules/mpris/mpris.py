"""holds the mpris widget shown in bar."""

from fabric.utils import get_relative_path, invoke_repeater
from fabric.widgets.box import Box
from fabric.widgets.eventbox import EventBox
from fabric.widgets.label import Label
from fabric.widgets.overlay import Overlay
from gi.repository import GdkPixbuf, Gio, GLib  # type: ignore
from loguru import logger

from custom_widgets.animated_cirular_scale import AnimatedCircularScale
from custom_widgets.image_rounded import CustomImage
from custom_widgets.scolling_text_widget import ScrollingLabel
from modules.mpris.mpris_popup import MprisPopup
from services.playerctl_service import SimplePlayerctlService
from utils.helper_functions import pixbuf_cropping_if_image_is_not_1_1
from utils.popup_manager import popup_manager


class Mpris(Box):
    """mpris widget that is shown in the bar, which shows truncated song name and album art."""

    def __init__(self, window, **kwargs):
        super().__init__(orientation="horizontal", name="mpris", spacing=6, **kwargs)

        self.delay = None
        self.temp_art_pixbuf_cache = None
        self.temp_url_cache = ""
        self.content = Box(orientation="h", spacing=10)
        self.content_event_box = EventBox()
        self.album_art = CustomImage(name="album-art")
        self.album_art.set_size_request(30, 30)

        self.title_label = ScrollingLabel(name="song-title", text="")
        self.pause_icon = Label(label="", name="pause-icon")

        self.song_progress = AnimatedCircularScale(
            name="song-progress-bar",
            value=0,
            line_style="round",
            line_width=4,
            size=35,
            start_angle=105,
            end_angle=465,
            # invert=True,
        )

        self.song_progress_overlay = Overlay(
            name="song-progress-overlay",
            child=self.song_progress,
            overlays=self.pause_icon,
        )
        self.content.add(self.song_progress_overlay)
        self.content.add(self.album_art)
        self.content.add(self.title_label)
        self.content_event_box.add(self.content)
        self.add(self.content_event_box)

        self.song_length = 0
        self.service = SimplePlayerctlService()
        self._init_widget_data()
        self.overlay = MprisPopup(parent=window, pointing_to=self)

        self.overlay_hide_timeout_id = None
        self.overlay.connect("enter-notify-event", self._on_overlay_enter)
        self.overlay.connect("leave-notify-event", self._on_overlay_leave)
        self.content_event_box.connect("enter-notify-event", self._hover_trigger)
        self.content_event_box.connect("leave-notify-event", self._on_hover_leave)
        self.overlay.do_reposition("x")

        invoke_repeater(1000, self._update_progress)

    def _init_widget_data(self):
        self.service.connect("changed", self._update_widget)
        self.service.connect("changed", self._on_status_change)
        self._update_widget()
        self._on_status_change()

    def _update_progress(self):
        if self.service.current_player is None:
            return True
        position = self.service.current_player.get_position()  # type: ignore
        logger.debug(f"song_length retrieved in _update_progress: {self.song_length}")
        if self.song_length != 0:
            logger.debug(f"position retrieved in _update_progress: {position}")
            self.song_progress.animate_value(position)
            # self.song_progress.set_value(position)  # type: ignore

        return True

    def _hover_trigger(self):
        if self.delay is None:
            self.delay = GLib.timeout_add(300, self._on_hover_enter)

    def _on_hover_enter(self, *_):
        logger.debug("_on_hover_enter triggered in mpris widget")
        if len(self.title_label.get_text()) != 0:
            self._cancel_hide_timeout()
            self.delay = None
            popup_manager.request_show(self.overlay, self)
        return False

    def _on_hover_leave(self, *_):
        logger.debug("_on_hover_leave triggered in mpris widget")
        self._schedule_overlay_hide()
        if self.delay:
            GLib.source_remove(self.delay)
            self.delay = None

    def _on_overlay_enter(self, *_):
        self._cancel_hide_timeout()

    def _on_overlay_leave(self, *_):
        self._schedule_overlay_hide()

    def _schedule_overlay_hide(self):
        self._cancel_hide_timeout()
        self.overlay_hide_timeout_id = GLib.timeout_add(1500, self._hide_overlay)

    def _cancel_hide_timeout(self):
        if self.overlay_hide_timeout_id:
            GLib.source_remove(self.overlay_hide_timeout_id)
            self.overlay_hide_timeout_id = None

    def _hide_overlay(self):
        self.overlay.hide_animated()
        popup_manager.request_hide(self.overlay, self)
        self.overlay_hide_timeout_id = None
        return False  # don't repeat timeout

    def _art_update(self, f, res):
        try:
            pix = GdkPixbuf.Pixbuf.new_from_stream(f.read_finish(res), None)

            if pixbuf := pix:
                self.album_art.set_from_pixbuf(
                    pixbuf_cropping_if_image_is_not_1_1(pixbuf, 30)
                )
                self.temp_art_pixbuf_cache = pixbuf
        except Exception as e:  # type: ignore
            logger.exception("encountered_error: ", e)
            pix = GdkPixbuf.Pixbuf.new_from_file(
                get_relative_path("../../assets/mpris_default.png")
            )
            pix = pixbuf_cropping_if_image_is_not_1_1(pix, 30)
            self.album_art.set_from_pixbuf(pix)

    def _update_widget(self):
        if self.service.current_player is None:
            self.album_art.set_visible(False)
            self.song_progress.set_visible(False)
            self.title_label.set_visible(False)
            return

        if data := self.service.current_player.get_metadata():  # type: ignore
            logger.info(f"mpris metadata: {data}")
            art_url, title, song_length = (
                data["art_url"],
                data["title"],
                data["length"],
            )
            self.album_art.set_visible(True)
            self.song_progress.set_visible(True)
            self.title_label.set_visible(True)

            self.song_length = song_length
            if song_length:
                self.song_progress.max_value = self.song_length
            self.title_label.set_text(title.strip())
            if art_url not in (self.temp_url_cache, ""):
                logger.info(f"updating album art with url: {art_url}")
                Gio.File.new_for_uri(art_url).read_async(0, None, self._art_update)
                self.temp_url_cache = art_url
            elif art_url == "":
                pix = GdkPixbuf.Pixbuf.new_from_file(
                    get_relative_path("../../assets/mpris_default.png")
                )
                pix = pixbuf_cropping_if_image_is_not_1_1(pix, 30)
                self.album_art.set_from_pixbuf(pix)
        else:
            self.album_art.set_visible(False)
            self.song_progress.set_visible(False)
            self.title_label.set_visible(False)
        return True

    def _on_status_change(self):
        if self.service.current_player is None:
            return
        status = self.service.current_player.get_status()  # type: ignore
        self.pause_icon.set_label("" if status != "playing" else "")
        self._update_widget()
