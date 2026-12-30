<div align="center">

# fabric-bar

**Custom bar & widgets built with [Fabric](https://github.com/Fabric-Development/fabric) for a Fedora Hyprland rice**

A handcrafted desktop bar featuring workspaces, system tray, media controls,
audio visualizer, and more — all powered by Python & GTK3.

</div>

---

https://github.com/user-attachments/assets/0a049fb6-e79b-4c61-9571-09b95cb1c7d2

---

## Features

- Hyprland workspaces with smooth transitions
- System tray, clock, and battery indicators
- Media player controls via `playerctl`
- Audio visualizer powered by `cava`
- Bluetooth & network management widgets
- Dynamic color theming with `matugen`
- Smooth GTK3 revealer animations

## Installation

Tested packaging target: **Fedora 44 (x86_64)**.

> **Other distros?** See the [Fabric installation guide](https://wiki.ffpy.org/getting-started/installation-guide/).

### 1. System dependencies

The [`amaan/rice`](https://copr.fedorainfracloud.org/coprs/amaan/rice/) COPR provides `fabric-bar-deps`, which pulls in Hyprland, Matugen, Glace and everything else the bar needs from the system.

```bash
sudo dnf copr enable amaan/rice
sudo dnf install fabric-bar-deps uv jq --allowerasing
```

`--allowerasing` lets `power-profiles-daemon` (needed by the power widget) replace `tuned-ppd`. Check what will be removed before confirming. This also enables the `lionheartp/Hyprland` COPR.

### 2. Clone and link the dotfiles

The launch scripts expect the repo at `~/fabric-bar`.

```bash
git clone https://github.com/Amaan1234567/fabric-bar.git ~/fabric-bar
cd ~/fabric-bar
stow -R basic_dotfiles
```

### 3. Python environment

[uv](https://docs.astral.sh/uv/) creates and manages `.venv` for you.

```bash
uv sync --no-dev
```

### 4. Colors

Start with the fallback theme:

```bash
cp styles/sample_colors.css styles/colors.css
```

To generate colors from your wallpaper, configure [Matugen](https://github.com/InioX/matugen) to render `fabric-colors.css` to `~/fabric-bar/styles/colors.css` (see [mydotfiles](https://github.com/Amaan1234567/mydotfiles)).

## Usage

```bash
bash scripts/start.sh
```

To see errors in the terminal, run the main shell directly:

```bash
uv run --no-dev python start_shell.py
```

## Development

```bash
uv sync                        # includes dev tools
uv run pre-commit install
```

Optional, if you use Git over SSH:

```bash
systemctl --user enable ssh-agent.socket
```

## Recommended setup

This UI is designed to pair with **[mydotfiles](https://github.com/Amaan1234567/mydotfiles)**. Setting up the dotfiles first will give you the smoothest experience.

## Project structure

```
fabric-bar/
├── start_shell.py      # Entry point
├── side_monitors.py    # Shell for additional monitors
├── custom_widgets/     # Custom GTK widgets
├── widgets/            # Bar and popup widgets
├── services/           # Network, media, notification services
├── scripts/            # Launch and wallpaper scripts
├── styles/             # CSS and fallback colors
├── basic_dotfiles/     # Configs linked with stow
├── pyproject.toml      # Python dependencies
└── uv.lock             # Locked versions
```

## Special Thanks

- **[its-darsh](https://github.com/its-darsh)** — for creating [Fabric](https://github.com/Fabric-Development/fabric) and providing invaluable snippets like `Animator`, none of this would exist without their work
- **[amansxcalibur](https://github.com/amansxcalibur)** — for code snippets, borrowed implementations, and a ton of UI inspiration
- **[rubiin](https://github.com/rubiin)** — for code snippets, borrowed implementations, and a ton of UI inspiration
- **[Axenide](https://github.com/Axenide)** — for code snippets, borrowed implementations, and a ton of UI inspiration
- **[Coffee](https://github.com/coffeeisangry)** — for hackedRevealer and more UI inspirations from [caffyne-shell](https://github.com/caffyne-org/caffyne-shell)

## Credits

- [Fabric](https://github.com/Fabric-Development/fabric) — the Python GTK framework powering this bar
- [Matugen](https://github.com/InioX/matugen) — dynamic color generation from wallpapers
- [mydotfiles](https://github.com/Amaan1234567/mydotfiles) — companion Hyprland configuration

---

<div align="center">

Made with Python, GTK3, and too many late nights.

</div>