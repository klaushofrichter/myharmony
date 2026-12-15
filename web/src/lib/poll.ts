/** Run fn now, every `ms` while the page is visible, and as soon as it becomes visible
 * again. Returns a function that stops it (use it as an onMount cleanup). */
export function pollWhileVisible(fn: () => void, ms: number): () => void {
  const visible = () => document.visibilityState === 'visible';
  const tick = () => { if (visible()) fn(); };
  fn();
  const timer = setInterval(tick, ms);
  document.addEventListener('visibilitychange', tick);
  return () => { clearInterval(timer); document.removeEventListener('visibilitychange', tick); };
}
