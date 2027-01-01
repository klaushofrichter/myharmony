// State that outlives a single page or tab.

/** Simulation mode as last reported by the server: any page that hears it updates it. */
export const server = $state({ simulate: false });

/** The config editor's text, and the text and revision of the setup it was loaded from. */
export const drafts = $state<{ config: string | null; loaded: string | null; revision: string | null }>(
  { config: null, loaded: null, revision: null });

/** Unsaved changes on the current page. Whoever wants to leave calls leave(next): it goes on at
 * once, or after the person chose to discard them (App.svelte asks). */
export const guard = $state<{ dirty: boolean; next: (() => void) | null }>({ dirty: false, next: null });

export function leave(next: () => void) {
  if (guard.dirty) guard.next = next;
  else next();
}
