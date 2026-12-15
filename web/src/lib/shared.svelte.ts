// State that outlives a single page or tab.

/** Simulation mode as last reported by the server: any page that hears it updates it. */
export const server = $state({ simulate: false });

/** Unsaved text of the config editor; null = take the server's config. */
export const drafts = $state<{ config: string | null }>({ config: null });
