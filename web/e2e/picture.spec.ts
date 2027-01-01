import { expect, type Page } from '@playwright/test';
import { login, sent, startActivity, test } from './helpers';

const key = (page: Page, name: string) => page.locator(`[data-key="${name}"]`);

async function choose(page: Page, remote: string) {
  await page.getByRole('radio', { name: remote }).click();
  await expect(page.locator('.picture svg')).toBeVisible();
}

for (const [remote, title] of [['Harmony 550', 'Harmony 550'], ['Smart Control', 'Harmony Smart Control']]) {
  test(`${remote}: the choice is remembered`, async ({ page }) => {
    await login(page);
    await choose(page, remote);
    await page.reload();
    await expect(page.getByRole('radio', { name: remote })).toHaveAttribute('aria-checked', 'true');
    await expect(page.locator('.picture svg > title')).toHaveText(title);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(wide).toBeLessThanOrEqual(0);
  });

  test(`${remote}: keys work like buttons`, async ({ page }) => {
    await login(page);
    await startActivity(page, 'Watch Apple TV');
    await choose(page, remote);
    const before = (await sent(page)).length;
    await key(page, 'mute').click();
    await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
    await key(page, 'ok').focus();
    await page.keyboard.press('Enter');
    await expect.poll(async () => (await sent(page)).slice(before + 1)).toEqual(['appletv: Select']);
  });

  test(`${remote}: holding volume repeats until release`, async ({ page }) => {
    await login(page);
    await startActivity(page, 'Watch Apple TV');
    await choose(page, remote);
    const count = async () => (await sent(page)).filter((s) => s === 'avr: VolumeUp').length;
    const before = await count();
    await key(page, 'volume-up').hover();
    await page.mouse.down();
    await page.waitForTimeout(3300); // longer than one refresh of the page
    expect(await count() - before).toBeGreaterThanOrEqual(10);
    await page.mouse.up();
    await page.waitForTimeout(300);
    const released = await count();
    await page.waitForTimeout(600);
    expect(await count()).toBe(released);
  });

  test(`${remote}: keys without a function do nothing`, async ({ page }) => {
    await login(page);
    await startActivity(page, 'Play PS5');
    await choose(page, remote);
    await expect(key(page, 'up')).toHaveAttribute('aria-disabled', 'true');
    await expect(key(page, 'mute')).toHaveAttribute('aria-disabled', 'false');
    const before = (await sent(page)).length;
    await key(page, 'up').click({ force: true });
    await page.waitForTimeout(300);
    expect((await sent(page)).length).toBe(before);
  });
}

test('leaving the remote during a hold ends the hold', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  await choose(page, 'Harmony 550');
  await key(page, 'volume-up').hover();
  await page.mouse.down();
  await page.waitForTimeout(400);
  await page.getByRole('radio', { name: 'Smart Control' }).evaluate((el: HTMLElement) => el.click());
  await page.waitForTimeout(400);
  const after = (await sent(page)).length;
  await page.waitForTimeout(700);
  expect((await sent(page)).length).toBe(after);
  await page.mouse.up();
});

test('the power key turns everything off', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Play PS5');
  await choose(page, 'Harmony 550');
  await key(page, 'power').click();
  await expect.poll(async () => (await (await page.request.get('/api/state')).json()).current_activity).toBe(null);
});

test('the screen starts activities, shows their entries and turns pages', async ({ page }) => {
  await login(page);
  await page.request.post('/api/activities/off/start');
  await choose(page, 'Harmony 550');
  const screen = page.getByTestId('remote-screen');
  await expect(screen.locator('.entries button')).toHaveText(['Watch App…', 'Play PS5', 'Movies']);
  await key(page, 'screen-3').click(); // third in reading order: second row, left
  await expect(screen.locator('.entries button')).toHaveText(['Game', 'Player', 'Louder', 'Softer']);
  await key(page, 'screen-right').click();
  await expect(screen.locator('.entries button')).toHaveText(['Quiet']);
  const before = (await sent(page)).length;
  await key(page, 'screen-1').click();
  await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
  await key(page, 'screen-left').click();
  await screen.getByRole('button', { name: 'Game' }).click();
  await expect.poll(async () => (await sent(page)).slice(before + 1)).toEqual(['avr: InputGame']);
  await key(page, 'activities').click();
  await expect(screen.getByRole('button', { name: 'Play PS5' })).toBeVisible();
  await key(page, 'activities').click(); // and back to the entries
  await expect(screen.getByRole('button', { name: 'Game' })).toBeVisible();
});

test('a remote without a screen shows the activities above it', async ({ page }) => {
  await login(page);
  await choose(page, 'Smart Control');
  await page.getByRole('button', { name: 'Play PS5', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Play PS5', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('remote-screen')).toHaveCount(0);
});

for (const where of ['Simple', 'Smart Control']) {
  test(`${where}: screen entries are buttons below the activities`, async ({ page }) => {
    await login(page);
    await startActivity(page, 'Movie Night with Friends');
    await page.getByRole('radio', { name: where }).click();
    const before = (await sent(page)).length;
    await page.getByLabel('Extras').getByRole('button', { name: 'Quiet' }).click();
    await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
    await page.getByRole('button', { name: 'Play PS5', exact: true }).click();
    await expect(page.getByLabel('Extras')).toHaveCount(0);
  });
}

test('"already running" is offered only when a real remote may have started something', async ({ page }) => {
  await login(page);
  await startActivity(page, 'Watch Apple TV');
  await page.getByText('Simple').click();
  await expect(page.getByText('Started with the real remote?')).toHaveCount(0);
  await page.route('**/api/remote', async (route) => { // as after loading a remote
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), loaded_at: '2027-01-01T00:00:00Z' } });
  });
  const before = (await sent(page)).length;
  for (const where of ['Simple', 'Harmony 550', 'Smart Control']) {
    await page.getByRole('radio', { name: where }).click();
    await expect(page.getByText('Started with the real remote?')).toBeVisible();
  }
  await page.getByRole('radio', { name: 'Simple' }).click();
  await page.getByText('Started with the real remote?').click();
  await expect(page.getByRole('button', { name: 'Watch Apple TV is already running' })).toHaveCount(0); // known
  await page.getByRole('button', { name: 'Play PS5 is already running' }).click();
  await expect(page.getByRole('button', { name: 'Play PS5', exact: true })).toHaveAttribute('aria-pressed', 'true');
  expect((await sent(page)).length).toBe(before);
});

for (const [status, differs, says, command] of [
  ['never', [], 'This setup is not on the Harmony 550 yet.', true],
  ['changed', ['PS5', 'LG TV'], 'Not on the Harmony 550 yet: PS5, LG TV', true],
  ['unknown', [], 'It is not known which setup is on the Harmony 550.', true],
  ['current', [], 'The Harmony 550 is up to date', false]] as const) {
  test(`what is on the real remote: ${status}`, async ({ page }) => {
    await login(page);
    await page.route('**/api/remotes', async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const at = status === 'never' ? null : '2027-01-01T12:00:00Z';
      for (const r of body.remotes) if (r.loader) r.load = { status, at, differs };
      await route.fulfill({ response, json: body });
    });
    await page.reload();
    const line = page.getByLabel('On the real remote');
    await page.getByRole('radio', { name: 'Smart Control' }).click();
    await expect(line).toHaveCount(0);
    await page.getByRole('radio', { name: 'Harmony 550' }).click();
    await expect(line).toContainText(says);
    if (!command) return expect(line.locator('code')).toHaveCount(0);
    await line.getByText('How to load it').click();
    await expect(line.locator('code')).toHaveText('tools/load-remote harmony-550');
    await page.evaluate(() => { // what was copied, without a permission
      Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t: string) => { document.title = t; } } });
    });
    await line.getByRole('button', { name: 'Copy' }).click();
    await expect(page).toHaveTitle('tools/load-remote harmony-550');
    await page.getByRole('radio', { name: 'Customize' }).click();
    await expect(line).toBeVisible();
  });
}

test('a load is noticed without a reload of the page', async ({ page }) => {
  let at: string | null = null;
  await login(page);
  await page.route('**/api/remote', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), loaded_at: at } });
  });
  await page.route('**/api/remotes', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const r of body.remotes) if (r.loader) r.load = { status: at ? 'current' : 'never', at, differs: [] };
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await page.getByRole('radio', { name: 'Harmony 550' }).click();
  await expect(page.getByLabel('On the real remote')).toContainText('not on the Harmony 550 yet');
  at = '2027-01-01T12:00:00Z';
  await expect(page.getByLabel('On the real remote')).toContainText('up to date', { timeout: 8000 });
});

test('without keys for it, the screen itself turns the page', async ({ page }) => {
  await login(page);
  await page.route('**/api/remotes', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const remote = body.remotes.find((r: { id: string }) => r.id === 'harmony-550');
    remote.screen.rows = remote.screen.columns = 1;
    for (const k of remote.fixed) if (k.does.startsWith('page-')) k.does = 'none';
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await page.getByRole('radio', { name: 'Harmony 550' }).click();
  const screen = page.getByTestId('remote-screen');
  await expect(screen).toContainText('1/');
  await screen.getByRole('button', { name: 'Next page' }).click();
  await expect(screen).toContainText('2/');
});
