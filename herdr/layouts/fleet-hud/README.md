# fleet-hud layout

A herdr layout: a fixed-height HUD band (set in `fleet-hud.json`) above one full-width terminal; the root column also carries herdr-app's tab bar (see "Herdr layout" in `docs/fleet-hud.md`). The band is the `fleet-hud` mod.

The data flow is in `docs/fleet-hud.md` ("Herdr layout"). Clicking a tile turns the band into the Work Inspector in place. Per-tile inspector data in `hud.json` is a follow-up: until then it shows the tile metadata and "no findings loaded".

## Install

1. Symlink the layout: `ln -s "$PWD/herdr/layouts/fleet-hud/fleet-hud.json" ~/.config/herdr-app/layouts/fleet-hud.json`
2. Symlink the mod folder: `ln -s "$PWD/herdr/layouts/fleet-hud/mods/fleet-hud" ~/.config/herdr-app/mods/fleet-hud`
3. Nothing to loop: the mod is the only writer. Every 5 seconds it runs `fleet-switchboard hud --write`, which keeps `~/.local/state/fleet-switchboard/hud.json` fresh (the path is a constant in `main.js`; it does not follow `XDG_STATE_HOME`). A failed run or an unreadable file shows an error line in the band.
4. Switch to the layout with ctrl-shift-l.
5. Retire the Decisions sidebar plugin: the HUD's NEED YOU badge replaces it.
6. Escape hatch if the HUD misbehaves: ctrl-alt-shift-escape.

## Check

Run `herdr-app check ~/.config/herdr-app/mods/fleet-hud` on the Mac: herdr-app is not installed in the build sandbox, so the files follow the herdr-app 0.1.18 API as described by the owner and are not yet run.

The layout JSON is the root node itself (no wrapper). The mod is `mods/fleet-hud/mod.json` plus one ES module, `main.js`.
