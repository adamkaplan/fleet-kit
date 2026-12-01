# fleet-hud layout

A herdr layout: a fixed 160px HUD band above one full-width terminal. The band is the `fleet-hud` mod.

The data flow is in `docs/fleet-hud.md` ("Herdr layout"). The Work Inspector is a stub until `tools/fleet_hud_inspector.py` is wired: it says so and shows no invented data.

## Install

1. Symlink the layout: `ln -s "$PWD/herdr/layouts/fleet-hud/fleet-hud.json" ~/.config/herdr-app/layouts/fleet-hud.json`
2. Symlink the mod folder: `ln -s "$PWD/herdr/layouts/fleet-hud/mods/fleet-hud" ~/.config/herdr-app/mods/fleet-hud`
3. Refresh the data on a loop: `while true; do fleet-switchboard hud --write; sleep 5; done`
4. Switch to the layout with ctrl-shift-l.
5. Retire the Decisions sidebar plugin: the HUD's NEED YOU badge replaces it.
6. Escape hatch if the HUD misbehaves: ctrl-alt-shift-escape.

## Still to do

`herdr-app check ~/.config/herdr-app/mods/fleet-hud` has not been run: herdr-app is not installed in the build sandbox. Run it on the Mac. The layout and mod API names here follow the spec and are unverified against herdr until then.
