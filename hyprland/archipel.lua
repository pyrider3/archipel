-- archipel's rules for Hyprland (0.57+ Lua config).
-- Added by `install.sh --hyprland` via `pcall(require, "archipel")` in ~/.config/hypr/hyprland.lua.

-- Frosted glass behind the bar and panels that rely on compositor blur.
hl.layer_rule({
    name = "archipel-glass-blur",
    match = { namespace = "^(archipel-(bar|deck)|notifd-(capsule|center|island|stack|toasts)|dock-island|osd-island|switch-island)$" },
    blur = true,
    ignore_alpha = 0.35,
})

-- Keep islands out of screen captures so they can sample behind themselves cleanly.
-- archipel-screenshot temporarily loads archipel-shot.lua to include open islands in its own screenshots.
hl.layer_rule({
    name = "archipel-islands-hide",
    match = { namespace = "^((clock|media|notion|status|tray|grok|menu|osd|dock|launcher|switch)-island|ruler-panel|desk-settings|desk-password)$" },
    no_screen_share = true,
})

-- Optional dynamic modules managed by archipel settings, screenshot, float, and switcher.
pcall(require, "archipel-look")
pcall(require, "archipel-float")
pcall(require, "archipel-switch")
pcall(require, "archipel-shot")
