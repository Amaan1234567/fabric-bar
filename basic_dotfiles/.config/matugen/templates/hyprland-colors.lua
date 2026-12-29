hl.config({
    general = {
        gaps_in = 5,
        gaps_out = 10,
        border_size = 2,
        col = {
            active_border = {
                colors = {
                    "rgba({{colors.primary.default.hex_stripped}}ee)",
                    "rgba({{colors.secondary.default.hex_stripped}}ee)",
                    "rgba({{colors.tertiary.default.hex_stripped}}ee)",
                    "rgba({{colors.primary_fixed_dim.default.hex_stripped}}ee)",
                    "rgba({{colors.tertiary_fixed_dim.default.hex_stripped}}ee)",
                    "rgba({{colors.inverse_primary.default.hex_stripped}}ee)"
                }
            },
            inactive_border = "rgba({{colors.surface_variant.default.hex_stripped}}ee)"
        }
    }
})
