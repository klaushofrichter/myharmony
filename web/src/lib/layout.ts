// Which buttons the Remote page shows where. Names are the Harmony Smart Control
// buttons (server/src/myharmony/buttons.py), in the same order.

export const BUTTONS = [
  'Off', 'ActivityMusic', 'ActivityTV', 'ActivityMovie',
  'SkipBackward', 'Rewind', 'Play', 'Pause', 'FastForward', 'SkipForward',
  'Record', 'Stop',
  'Red', 'Green', 'Yellow', 'Blue',
  'DVR', 'Guide', 'Info', 'Exit', 'Menu',
  'VolumeUp', 'VolumeDown', 'ChannelUp', 'ChannelDown',
  'DirectionUp', 'DirectionDown', 'DirectionLeft', 'DirectionRight', 'Select',
  'Mute', 'Back',
  ...Array.from({ length: 10 }, (_, i) => `Number${i}`), 'Dash', 'Enter',
] as const;

/** Activity buttons: the page shows activities as their own chips instead. */
const ACTIVITY_KEYS = new Set(['Off', 'ActivityMusic', 'ActivityTV', 'ActivityMovie']);

export const DPAD = {
  up: 'DirectionUp', down: 'DirectionDown', left: 'DirectionLeft', right: 'DirectionRight',
  select: 'Select',
};
export const NAV_ROW = ['Back', 'Menu', 'Info'];
export const VOLUME = ['VolumeUp', 'Mute', 'VolumeDown'];
export const CHANNEL = ['ChannelUp', 'ChannelDown'];
export const TRANSPORT = ['SkipBackward', 'Rewind', 'Play', 'Pause', 'FastForward', 'SkipForward'];

export const MAIN: string[][] = [
  [DPAD.up], [DPAD.left, DPAD.select, DPAD.right], [DPAD.down],
  NAV_ROW, VOLUME, CHANNEL, TRANSPORT,
];

const ON_MAIN = new Set(MAIN.flat());

/** Mapped buttons that have no fixed place: shown under "More". */
export function extras(buttons: Record<string, unknown>): string[] {
  return BUTTONS.filter((b) => b in buttons && !ON_MAIN.has(b) && !ACTIVITY_KEYS.has(b));
}

const LABELS: Record<string, string> = {
  DirectionUp: '▲', DirectionDown: '▼', DirectionLeft: '◀', DirectionRight: '▶', Select: 'OK',
  VolumeUp: 'Vol +', VolumeDown: 'Vol −', ChannelUp: 'Ch +', ChannelDown: 'Ch −', Mute: 'Mute',
  SkipBackward: '⏮', Rewind: '⏪', Play: '▶︎', Pause: '⏸', FastForward: '⏩', SkipForward: '⏭',
  Record: '⏺', Stop: '⏹', Dash: '–',
};

export function label(name: string): string {
  if (name in LABELS) return LABELS[name];
  if (name.startsWith('Number')) return name.slice(6);
  return name;
}
