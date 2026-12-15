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
