import { expect } from '@playwright/test';
import { login, sent, startActivity, test } from './helpers';

test('wrong secret is refused', async ({ page }) => {
  await page.goto('/');
  await page.fill('#secret', 'nope');
  await page.click('button[type=submit]');
  await expect(page.getByRole('alert')).toHaveText('Wrong secret');
});

test('starting an activity highlights it and shows in the log', async ({ page }) => {
  await login(page);
  await expect(page.getByTestId('simulation-banner')).toBeVisible();
  await startActivity(page, 'Watch Apple TV');
  await page.goto('/#/setup');
  await page.getByRole('tab', { name: 'Log' }).click();
  await expect(page.getByTestId('send-log')).toContainText('avr: InputMediaPlayer');
});

test('a device that could not be turned off is named', async ({ page }) => {
  await login(page);
  await page.route('**/api/activities/off/start', (route) => route.fulfill({
    json: { ok: true, sent: [], error: null,
            warnings: ['tv was not turned off: no code yet for tv.PowerOff'] } }));
  await page.getByRole('button', { name: 'Off', exact: true }).click();
  await expect(page.locator('.toast')).toContainText('tv was not turned off');
});

test('holding Vol + repeats until release', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  const before = (await sent(page)).filter((s) => s === 'avr: VolumeUp').length;
  const vol = page.locator('[data-button="VolumeUp"]');
  await vol.hover();
  await page.mouse.down();
  await page.waitForTimeout(700);
  await page.mouse.up();
  await page.waitForTimeout(300);
  const afterRelease = (await sent(page)).filter((s) => s === 'avr: VolumeUp').length;
  expect(afterRelease - before).toBeGreaterThanOrEqual(2);
  await page.waitForTimeout(1000);
  const later = (await sent(page)).filter((s) => s === 'avr: VolumeUp').length;
  expect(later).toBe(afterRelease);
});

test('a long hold goes on as long as the finger is down', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  const count = async () => (await sent(page)).filter((s) => s === 'avr: VolumeUp').length;
  await page.locator('[data-button="VolumeUp"]').hover();
  await page.mouse.down();
  await page.waitForTimeout(3200); // longer than the server waits for a confirmation
  const late = await count();
  await page.waitForTimeout(800);
  expect(await count()).toBeGreaterThan(late);
  await page.mouse.up();
  await page.waitForTimeout(300);
  const released = await count();
  await page.waitForTimeout(600);
  expect(await count()).toBe(released);
});

test('a tap is one press', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  const before = (await sent(page)).length;
  await page.locator('[data-button="Mute"]').click();
  await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
});

test('buttons an activity does not use are disabled', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Play PS5');
  await expect(page.locator('[data-button="DirectionUp"]')).toBeDisabled();
  await expect(page.locator('[data-button="VolumeUp"]')).toBeEnabled();
});

test('buttons do not zoom, select or open a menu on touch', async ({ page }) => {
  await login(page);
  const style = await page.locator('[data-button="Select"]').evaluate((el) => {
    const s = getComputedStyle(el);
    return { touch: s.touchAction, select: s.userSelect || s.webkitUserSelect };
  });
  expect(style).toEqual({ touch: 'manipulation', select: 'none' });
});

test('a lost session goes back to the login screen', async ({ page, context }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  await context.clearCookies();
  await page.getByRole('button', { name: 'Play PS5', exact: true }).click();
  await expect(page.locator('#secret')).toBeVisible();
});

test('the simulation banner appears even if the first check failed', async ({ page }) => {
  await login(page);
  let first = true;
  await page.route('**/api/remote', async (route) => {
    if (first) { first = false; await route.fulfill({ status: 503, body: 'restarting' }); }
    else await route.continue();
  });
  await page.reload();
  await expect(page.getByTestId('simulation-banner')).toBeVisible({ timeout: 8000 });
});
