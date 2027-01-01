import { expect, test as base, type Page } from '@playwright/test';
import { SECRET } from './env';

/** Like Playwright's test, and no error may happen unseen on the page. */
export const test = base.extend<{ noPageErrors: void }>({
  noPageErrors: [async ({ page }, use) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await use();
    expect(errors).toEqual([]);
  }, { auto: true }],
});

export async function login(page: Page) {
  await page.goto('/');
  await page.fill('#secret', SECRET);
  await page.click('button[type=submit]');
  await expect(page.getByRole('link', { name: 'Remote' })).toBeVisible();
}

export async function startActivity(page: Page, name: string) {
  await page.goto('/#/remote');
  await page.getByRole('button', { name, exact: true }).click();
  await expect(page.getByRole('button', { name, exact: true })).toHaveAttribute('aria-pressed', 'true');
}

/** Commands sent so far, as "device: command"; "" for those the log no longer lists. */
export async function sent(page: Page): Promise<string[]> {
  const r = await page.request.get('/api/log');
  expect(r.ok()).toBe(true);
  const { entries, total } = await r.json();
  return [...Array<string>(total - entries.length).fill(''),
          ...entries.map((e: { device: string; command: string }) => `${e.device}: ${e.command}`)];
}

/** Counts a command from now on. (The log drops old entries, so counting all of them is wrong.) */
export async function counter(page: Page, what: string): Promise<() => Promise<number>> {
  const start = (await sent(page)).length;
  return async () => (await sent(page)).slice(start).filter((s) => s === what).length;
}
