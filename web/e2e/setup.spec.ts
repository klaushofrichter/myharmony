import { expect, test } from '@playwright/test';
import { login, startActivity } from './helpers';

test('check report shows warnings and switches', async ({ page }) => {
  await login(page);
  await page.goto('/#/setup');
  await expect(page.getByText('Play PS5: arrows/Select do nothing (no navigation device)')).toBeVisible();
  await page.locator('summary', { hasText: 'Play PS5' }).click();
  await expect(page.getByText('Switch from Watch Apple TV')).toBeVisible();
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
  const hub = { data: { device: [], activity: [activity('1'), activity('2')] } };
  await page.getByLabel('Harmony export file').setInputFiles({
    name: 'hub.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(hub)),
  });
  await expect(page.getByRole('listitem').filter({ hasText: /^Watch TV$/ })).toHaveCount(2);
});
