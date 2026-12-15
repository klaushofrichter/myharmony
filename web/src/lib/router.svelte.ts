// Two pages, chosen by the URL hash: #/remote (default) and #/setup.
export type Page = 'remote' | 'setup';

function current(): Page {
  return location.hash.startsWith('#/setup') ? 'setup' : 'remote';
}

export const route = $state({ page: current() });

addEventListener('hashchange', () => { route.page = current(); });
