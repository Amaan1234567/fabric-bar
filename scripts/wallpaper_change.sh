#!/bin/zsh
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$HOME/go/bin:$PATH"
# Set the wallpaper directory
WALLPAPER_DIR="$HOME/Pictures/backgrounds"
# Select a random wallpaper
WALLPAPER=$(find "$WALLPAPER_DIR" -type f \( -iname '*.jpg' -o -iname '*.png' -o -iname '*.jpeg' \) | shuf -n 1)

# Check if a wallpaper was found
if [[ -n "$WALLPAPER" ]]; then
    # Set the wallpaper using awww
    # wallust run "$WALLPAPER" -C ~/.config/wallust/wallust.toml
    matugen image "$WALLPAPER" -m smart -t scheme-content --prefer saturation --lightness-dark -0.1 --lightness-light 0
    x=$(seq 0 .01 1 | shuf | head -n1);
    y=$(seq 0 .01 1 | shuf | head -n1);
    THUMBNAIL="/tmp/wallpaper_thumb.png"
    cp "$WALLPAPER" ~/.cache/current_wallpaper.jpg
    awww img --transition-type outer --transition-pos "$x","$y" --transition-step 255 --transition-duration 1.25 --transition-fps 144 "$WALLPAPER" -a
    pywalfox update
    # awww img -o HDMI-A-1 --transition-type outer --transition-pos "$x","$y" --transition-step 60 --transition-duration 1.25 --transition-fps 100 "$WALLPAPER"
    # awww img -o DP-1 --transition-type outer --transition-pos "$x","$y" --transition-step 60 --transition-duration 1.25 --transition-fps 100 "$WALLPAPER"
    magick "$WALLPAPER" -resize 1280x720 "$THUMBNAIL"
    color=$(tr -d '#[:space:]' < ~/rog_colors.txt)
    asusctl aura effect static -c "$color"
    pkill -USR2 hyprlock
    # Send notification with thumbnail using swaync
    #swaync-client -rs
    #notify-send "Wallpaper Changed" "New wallpaper: $(basename "$WALLPAPER")" -i "$THUMBNAIL"
    notify-send --hint=string:image-path:"$WALLPAPER"  "Wallpaper changed" "Wallpaper changed to $(basename "$WALLPAPER")"
    # Any other commands that need the wallpaper path can go here
    echo "$(date) - Changed wallpaper to: $WALLPAPER" >> $HOME/wallpaper_log.txt
fi
