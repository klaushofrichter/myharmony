import { expect, type Page } from '@playwright/test';
import { SECRET } from './env';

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

/** Commands sent so far, as "device: command". */
export async function sent(page: Page): Promise<string[]> {
  const r = await page.request.get('/api/log');
  expect(r.ok()).toBe(true);
  return (await r.json()).entries.map((e: { device: string; command: string }) => `${e.device}: ${e.command}`);
}
