// Steps of buttons and screen entries, as the server stores them (config/model.py).

export type Step =
  | { kind: 'command'; device: string; command: string; repeat?: number; hold_ms?: number | null }
  | { kind: 'delay'; delay_ms: number }
  | { kind: 'wait_for'; device: string; state: string; equals: string; [more: string]: unknown };

/** The parts of /api/devices that an editor needs. */
export interface DeviceInfo { id: string; name: string; commands: string[]; ir_commands: string[] }

/** What a button does and why, from /api/activities/<id>/buttons. */
export interface Origin {
  source: 'own' | 'role' | 'global' | 'none';
  role: string | null;
  steps: Step[];
  target: string | null;
  default: Step[];
  does: string | null;
}

export interface ActivityData {
  name: string;
  short_name: string | null;
  buttons: Record<string, Step[]>;
  screen: { label: string; steps: Step[] }[];
}

/** An activity's own buttons with one changed; null removes it, so the default applies. */
export function withButton(own: Record<string, Step[]>, name: string, steps: Step[] | null): Record<string, Step[]> {
  const { [name]: _, ...others } = own;
  return steps === null ? others : { ...own, [name]: steps };
}

/** The list with entry i one place earlier. */
export function movedUp<T>(list: T[], i: number): T[] {
  const next = [...list];
  [next[i - 1], next[i]] = [next[i], next[i - 1]];
  return next;
}

/** True when a remote that only has infrared cannot do all of it, and so gets none of it. */
export function appOnly(steps: Step[], devices: DeviceInfo[]): boolean {
  return steps.some((s) => s.kind === 'wait_for' || (s.kind === 'command' && !!s.hold_ms) || (s.kind === 'command'
    && !devices.find((d) => d.id === s.device)?.ir_commands.includes(s.command)));
}

/** As in config/model.py: nothing else can be sent meanwhile. */
export const MAX_WAIT_MS = 60000;

export function complete(steps: Step[]): boolean {
  return steps.every((s) => s.kind === 'command' ? s.command !== ''
    : s.kind === 'delay' ? Number.isInteger(s.delay_ms) && s.delay_ms >= 0 && s.delay_ms <= MAX_WAIT_MS : true);
}

export function inWords(steps: Step[], devices: DeviceInfo[]): string {
  const name = (id: string) => devices.find((d) => d.id === id)?.name ?? id;
  return steps.map((s) => s.kind === 'command' ? `${name(s.device)} – ${s.command}${s.hold_ms ? ` held for ${s.hold_ms / 1000} s` : ''}${(s.repeat ?? 1) > 1 ? ` ×${s.repeat}` : ''}`
    : s.kind === 'delay' ? `wait ${s.delay_ms / 1000} s`
    : `wait until ${name(s.device)} ${s.state} = ${s.equals}`).join(', ') || 'nothing';
}
