"""Memory stats popup with a flow graph and live system info."""

from fabric.widgets.box import Box
from fabric.widgets.label import Label

from custom_widgets.animated_popup_window import AnimatedPopupWindow as PopupWindow
from custom_widgets.flow_graph import FlowGraph


class MemoryPopup(PopupWindow):
    """PopupWindow containing a FlowGraph and stats label for memory."""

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
            parent=parent,
            pointing_to=pointing_to,
            origin=kwargs.pop("origin", "top-left"),
            open_config=open_cfg,
            close_config=close_cfg,
            hide_on_close_complete=True,
            layer="top",
            name="memory-popup-window",
            type="popup",
            margin="15px 0 0 0px",
            anchor="top left",
            title="fabric-memory-popup",
            visible=False,
            v_expand=False,
            h_expand=False,
            **kwargs,
        )

        # ── build the popup content ─────────────────────────────
        self._content = Box(
            orientation="v",
            name="memory-popup-content",
            spacing=8,
            h_expand=True,
            v_expand=True,
        )

        self.graph = FlowGraph(
            values=[],
            min_value=0,
            max_value=100,
            bezier=(0.25, 0.1, 0.25, 1.0),
            animation_duration=0.5,
            line_width=2.0,
            grid_lines=4,
            tension=0,
            spline_steps=8,
            dot_radius=0,
            padding=0,
            visible=True,
            y_axis=True,
            y_axis_format="{:.0f}%",
            y_axis_width=32,
        )
        self.graph.set_size_request(80, 120)

        self.stats_label = Label(
            name="memory-stats-label",
            use_markup=True,
            h_align="start",
        )

        self._content.add(self.graph)
        self._content.add(self.stats_label)

        self.add(self._content)
        self._content.show_all()

    def update(self, history, stats_markup):
        """Push new data into the graph and stats label."""
        self.graph.set_values(list(history))
        self.stats_label.set_markup(stats_markup)
