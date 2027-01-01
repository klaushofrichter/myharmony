import { expect } from '@playwright/test';
import { login, startActivity, test } from './helpers';
import { SECRET } from './env';

test('check report shows warnings and switches', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await expect(page.getByText('Play PS5: arrows/Select do nothing (no navigation device)')).toBeVisible();
  await page.locator('summary', { hasText: 'Play PS5' }).click();
  await expect(page.getByText('Switch from Watch Apple TV').first()).toBeVisible();
});

test('an invalid config is refused and nothing changes', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await page.getByRole('tab', { name: 'Config' }).click();
  const editor = page.getByLabel('Configuration (YAML)');
  await expect(editor).toHaveValue(/watch_appletv/);
  await editor.fill('version: 1\ndevices: {}\nactivities:\n  a: {name: A, devices: {ghost: {}}}\n');
  await page.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByTestId('config-error')).toContainText('ghost');
  await startActivity(page, 'Play PS5'); // the old config still runs
});

test('unsaved config edits survive switching tabs', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await page.getByRole('tab', { name: 'Config' }).click();
  const editor = page.getByLabel('Configuration (YAML)');
  await expect(editor).toHaveValue(/watch_appletv/);
  await editor.fill('# my unsaved edit\n');
  await page.getByRole('tab', { name: 'Check' }).click();
  await page.getByRole('tab', { name: 'Config' }).click();
  await expect(editor).toHaveValue('# my unsaved edit\n');
});

test('repeated warnings are all shown', async ({ page }) => {
  await page.route('**/api/check', async (route) => {
    const body = await (await route.fetch()).json();
    body.warnings = ['TV: same text', 'TV: same text'];
    await route.fulfill({ json: body });
  });
  await login(page);
  await page.goto('/#/setup');
  await expect(page.getByText('TV: same text')).toHaveCount(2);
});

test('an import preview lists activities that share a name', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await page.getByRole('tab', { name: 'Import' }).click();
  const activity = (id: string) => ({ id, label: 'Watch TV', fixit: {}, roles: {} });
  const hub = { data: { device: [{ id: '5', label: 'TV' }], activity: [activity('1'), activity('2')] } };
  await page.getByLabel('Harmony export file').setInputFiles({
    name: 'hub.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(hub)),
  });
  await expect(page.getByRole('listitem').filter({ hasText: /^Watch TV$/ })).toHaveCount(2);
});

test('saving over a change made elsewhere is refused, not lost', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await page.getByRole('tab', { name: 'Config' }).click();
  const editor = page.getByLabel('Configuration (YAML)');
  await expect(editor).toHaveValue(/watch_appletv/);
  // meanwhile someone else (e.g. Claude) changes the setup
  const auth = { Authorization: `Bearer ${SECRET}` };
  expect((await page.request.put('/api/global-buttons/ActivityMusic',
    { headers: auth, data: { target: 'play_ps5' } })).ok()).toBe(true);
  try {
    await editor.fill((await editor.inputValue()).replace('name: Play PS5', 'name: Play Games'));
    await page.getByRole('button', { name: 'Save' }).click();
    await expect(page.getByTestId('config-error')).toContainText('changed elsewhere');
    await page.getByRole('button', { name: 'Revert' }).click();
    await expect(editor).toHaveValue(/ActivityMusic: play_ps5/);
    await expect(editor).toHaveValue(/name: Play PS5/);
  } finally { // leave the shared test server as it was
    await page.request.delete('/api/global-buttons/ActivityMusic', { headers: auth });
  }
});

test('the config tab shows the current setup, unless there are unsaved edits', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  const config = page.getByRole('tab', { name: 'Config' });
  await config.click();
  const text = page.getByLabel('Configuration (YAML)');
  await expect(text).toHaveValue(/watch_appletv/);
  await page.request.put('/api/global-buttons/ActivityMusic', { data: { target: 'play_ps5' } });
  try {
    await page.getByRole('tab', { name: 'Check' }).click();
    await config.click();
    await expect(text).toHaveValue(/ActivityMusic: play_ps5/);
  } finally {
    await page.request.delete('/api/global-buttons/ActivityMusic');
  }
});

test('a login that the server cannot answer says so', async ({ page }) => {
  await page.route('**/api/login', (route) => route.fulfill({ status: 502, body: 'bad gateway' }));
  await page.goto('/');
  await page.fill('#secret', 'x');
  await page.click('button[type=submit]');
  await expect(page.getByRole('alert')).not.toContainText('Wrong secret');
  await expect(page.getByRole('alert')).toBeVisible();
});
