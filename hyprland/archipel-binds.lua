-- Keybindings for archipel on Hyprland (0.57+ Lua config).
-- Copy into your ~/.config/hypr/keybinds.lua or ~/.config/hypr/hyprland.lua and adjust to taste.

hl.bind("SUPER + D",       hl.dsp.exec_cmd("~/.local/bin/archipel launch"))
hl.bind("SUPER + Slash",   hl.dsp.exec_cmd("~/.local/bin/archipel say"))
hl.bind("SUPER + P",       hl.dsp.exec_cmd("~/.local/bin/archipel zihui"))
hl.bind("SUPER + B",       hl.dsp.exec_cmd("~/.local/bin/archipel toggle"))
hl.bind("SUPER + SHIFT + S", hl.dsp.exec_cmd("~/.local/bin/archipel-screenshot"))
hl.bind("SUPER + ALT + L", hl.dsp.exec_cmd("~/.local/bin/archipel-lock"))

hl.bind("XF86AudioRaiseVolume",  hl.dsp.exec_cmd("wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.05+ -l 1.0"), { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume",  hl.dsp.exec_cmd("wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.05-"),        { locked = true, repeating = true })
hl.bind("XF86AudioMute",         hl.dsp.exec_cmd("wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle"),         { locked = true })
hl.bind("XF86AudioPlay",         hl.dsp.exec_cmd("playerctl play-pause"),                               { locked = true })
hl.bind("XF86AudioNext",         hl.dsp.exec_cmd("playerctl next"),                                     { locked = true })
hl.bind("XF86AudioPrev",         hl.dsp.exec_cmd("playerctl previous"),                                 { locked = true })
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd("~/.local/bin/archipel-brightness up"),                { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd("~/.local/bin/archipel-brightness down"),              { locked = true, repeating = true })
