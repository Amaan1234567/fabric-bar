"""An Svg widget painted in the widget's CSS `color`."""

import cairo
from fabric.widgets.svg import Svg


class TintedSvg(Svg):
    """Uses the icon's shape as a stencil, so the file's own colors are ignored."""

    def do_draw(self, cr: cairo.Context):
        cr.push_group()
        super().do_draw(cr)  # draw the icon off-screen
        shape = cr.pop_group()

        ctx = self.get_style_context()
        color = ctx.get_color(ctx.get_state())
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        cr.mask(shape)  # paint only where the icon has pixels
