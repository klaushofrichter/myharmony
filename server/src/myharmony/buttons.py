"""The shared list of button names, and default role routing.

Every remote's keys (remotes/<id>/remote.json) use these names, so "Menu" means the same on
all of them. The names up to Enter are the Harmony Smart Control's."""

NUMBERS = tuple(f"Number{i}" for i in range(10))

BUTTONS: tuple[str, ...] = (
    "Off", "ActivityMusic", "ActivityTV", "ActivityMovie",
    "SkipBackward", "Rewind", "Play", "Pause", "FastForward", "SkipForward",
    "Record", "Stop",
    "Red", "Green", "Yellow", "Blue",
    "DVR", "Guide", "Info", "Exit", "Menu",
    "VolumeUp", "VolumeDown", "ChannelUp", "ChannelDown",
    "DirectionUp", "DirectionDown", "DirectionLeft", "DirectionRight", "Select",
    "Mute", "Back",
    *NUMBERS, "Dash", "Enter",
    "PageUp", "PageDown", "A", "B",
)

ROLE_BUTTONS: dict[str, tuple[str, ...]] = {
    "volume": ("VolumeUp", "VolumeDown", "Mute"),
    "navigation": (
        "DirectionUp", "DirectionDown", "DirectionLeft", "DirectionRight", "Select",
        "Menu", "Back", "Exit", "Guide", "Info", *NUMBERS, "Dash", "Enter",
        "PageUp", "PageDown",
    ),
    "transport": (
        "Play", "Pause", "Stop", "Rewind", "FastForward", "SkipBackward", "SkipForward",
        "Record",
    ),
    "channel": ("ChannelUp", "ChannelDown"),
}

REPEATING_BUTTONS = frozenset({
    "VolumeUp", "VolumeDown", "DirectionUp", "DirectionDown", "DirectionLeft",
    "DirectionRight", "ChannelUp", "ChannelDown",
})
