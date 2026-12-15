export function stepsText(lines: string[]): string {
  return lines.length ? lines.map((l, i) => `${i + 1}. ${l}`).join('\n') : 'nothing to send';
}

/** Local time of day, HH:MM:SS. */
export function timeOf(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-GB', { hour12: false });
}
