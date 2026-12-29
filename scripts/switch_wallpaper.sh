#!/bin/bash

WALLPAPER="$1"

#wallust run "$WALLPAPER" -C ~/.config/wallust/wallust.toml
matugen image "$WALLPAPER" -m smart -t scheme-content --prefer saturation --lightness-dark -0.1 --lightness-light 0.4
x=$(seq 0 .01 1 | shuf | head -n1);
y=$(seq 0 .01 1 | shuf | head -n1);
THUMBNAIL="/tmp/wallpaper_thumb.png"
awww img --transition-type outer --transition-pos "$x","$y" --transition-step 255 --transition-duration 0.9 --transition-fps 144 "$WALLPAPER" -a
pywalfox update
# awww img -o HDMI-A-1 --transition-type outer --transition-pos "$x","$y" --transition-step 30 --transition-duration 0.9 --transition-fps 144 "$WALLPAPER"
convert "$WALLPAPER" -resize 1280x720 "$THUMBNAIL"
color=$(tr -d '#[:space:]' < ~/rog_colors.txt)
asusctl aura effect static -c "$color"
# notify-send --hint=string:image-path:"$WALLPAPER"  "Wallpaper changed" "Wallpaper changed to $(basename "$WALLPAPER")"