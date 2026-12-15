"""Button names of the Harmony Smart Control and default role routing."""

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
)

ROLE_BUTTONS: dict[str, tuple[str, ...]] = {
    "volume": ("VolumeUp", "VolumeDown", "Mute"),
    "navigation": (
        "DirectionUp", "DirectionDown", "DirectionLeft", "DirectionRight", "Select",
        "Menu", "Back", "Exit", "Guide", "Info", *NUMBERS, "Dash", "Enter",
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
