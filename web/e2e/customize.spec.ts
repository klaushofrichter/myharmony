import { expect, test, type Page } from '@playwright/test';
import { login, sent, startActivity } from './helpers';

const key = (page: Page, name: string) => page.locator(`[data-key="${name}"]`);
const editor = (page: Page) => page.getByTestId('editor');
const save = (page: Page) => editor(page).getByRole('button', { name: 'Save', exact: true }).click();

let original = '';
test.beforeEach(async ({ page }) => {
  await login(page);
  original = await (await page.request.get('/api/config')).text();
});
test.afterEach(async ({ page }) => { // the tests share one server
  await page.request.put('/api/config', { data: original, headers: { 'content-type': 'text/yaml' } });
});

async function customize(page: Page, remote = 'Harmony 550') {
  await page.getByRole('radio', { name: remote }).click();
  await page.getByRole('radio', { name: 'Customize' }).click();
  await expect(page.getByLabel('Activity', { exact: true })).toBeVisible();
}

test('shows what a key does and why; no click sends anything', async ({ page }) => {
  await startActivity(page, 'Watch Apple TV');
  const before = (await sent(page)).length;
  await customize(page);
  await expect(page.getByLabel('Activity', { exact: true })).toHaveValue('watch_appletv');
  await key(page, 'menu').click();
  await expect(editor(page)).toContainText('appletv: Menu');
  await expect(editor(page)).toContainText('from the role “navigation”');
  await key(page, 'stop').click();
  await expect(editor(page)).toContainText('Does nothing');
  await key(page, 'power').click();
  await expect(editor(page)).toContainText('cannot be changed');
  await key(page, 'volume-up').click();
  await expect(editor(page)).toContainText('avr: VolumeUp');
  await key(page, 'screen-1').click();
  await page.waitForTimeout(300);
  expect((await sent(page)).length).toBe(before);
});

for (const remote of ['Harmony 550', 'Smart Control']) {
  test(`${remote}: a changed key works in Use, and can be reset`, async ({ page }) => {
    await startActivity(page, 'Watch Apple TV');
    await customize(page, remote);
    await key(page, 'guide').click();
    await editor(page).getByRole('button', { name: 'Add a command' }).click();
    await editor(page).getByLabel('Device of step 1').selectOption('avr');
    await expect(editor(page).getByRole('button', { name: 'Save', exact: true })).toBeDisabled();
    await editor(page).getByLabel('Command of step 1').selectOption('Mute');
    await save(page);
    await expect(editor(page)).toContainText('set for this activity');
    await page.getByRole('radio', { name: 'Use' }).click();
    const before = (await sent(page)).length;
    await key(page, 'guide').click();
    await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
    await page.getByRole('radio', { name: 'Customize' }).click();
    await key(page, 'guide').click();
    await editor(page).getByRole('button', { name: 'Reset to default: nothing' }).click();
    await expect(editor(page)).toContainText('Does nothing');
  });
}

test('several steps with a wait keep their order; history can undo', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('play_ps5');
  await key(page, 'volume-up').click();
  await editor(page).getByRole('button', { name: 'Add a wait' }).click();
  await editor(page).getByLabel('Seconds of step 2').fill('1.5');
  await editor(page).getByRole('button', { name: 'Add a command' }).click();
  await editor(page).getByLabel('Command of step 3').selectOption('Mute');
  await editor(page).getByRole('button', { name: 'Move step 3 up' }).click();
  await save(page);
  await expect(editor(page)).toContainText('avr: VolumeUp, avr: Mute, wait 1.5 s');
  await expect(editor(page).getByRole('button', { name: 'Reset to default: Denon AV Receiver – VolumeUp' })).toBeVisible();
  const entries = (await (await page.request.get('/api/history')).json()).entries;
  expect(entries[0]).toMatchObject({ source: 'web', summary: "activity 'play_ps5' changed (buttons)" });
  await page.request.post('/api/history/undo');
  await expect(editor(page)).toContainText('from the role “volume”'); // the page notices by itself
});

test('a key can do nothing on purpose', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('play_ps5');
  await key(page, 'mute').click();
  await editor(page).getByRole('button', { name: 'Remove step 1' }).click();
  await save(page);
  await expect(editor(page)).toContainText('Does nothing');
  await expect(editor(page)).toContainText('set for this activity');
});

test('a key for every activity', async ({ page }) => {
  await customize(page);
  await key(page, 'a').click();
  await editor(page).getByLabel('In every activity').selectOption('play_ps5');
  await save(page);
  await expect(editor(page)).toContainText('start Play PS5');
  await expect(editor(page)).toContainText('the same in every activity');
  await page.getByLabel('Activity', { exact: true }).selectOption('movie_night');
  await expect(editor(page)).toContainText('start Play PS5');
  await editor(page).getByLabel('In every activity').selectOption('');
  await save(page);
  await expect(editor(page)).toContainText('Does nothing');
});

test('a change made elsewhere is noticed, and nothing typed is lost', async ({ page }) => {
  await customize(page);
  await key(page, 'guide').click();
  await editor(page).getByRole('button', { name: 'Add a command' }).click();
  await editor(page).getByLabel('Command of step 1').selectOption({ index: 1 });
  const typed = await editor(page).getByLabel('Command of step 1').inputValue();
  const r = await page.request.patch('/api/activities/play_ps5', { data: { name: 'Play' } });
  expect(r.ok()).toBe(true);
  await page.waitForTimeout(3300); // a refresh does not replace what is being edited
  await save(page);
  await expect(editor(page).getByRole('alert')).toContainText('changed elsewhere');
  await expect(editor(page).getByLabel('Command of step 1')).toHaveValue(typed);
  await editor(page).getByRole('button', { name: 'Load the new version' }).click();
  await expect(editor(page).getByLabel('Command of step 1')).toHaveCount(0);
});

test('unsaved changes are asked about inside the page', async ({ page }) => {
  await customize(page);
  await key(page, 'guide').click();
  await editor(page).getByRole('button', { name: 'Add a wait' }).click();
  const ask = page.getByRole('alertdialog');
  for (const leave of [() => key(page, 'info').click(), () => page.getByRole('radio', { name: 'Use' }).click(),
                       () => page.getByRole('radio', { name: 'Simple' }).click(),
                       () => page.getByRole('link', { name: 'Setup' }).click()]) {
    await leave();
    await ask.getByRole('button', { name: 'Keep editing' }).click();
    await expect(editor(page).getByLabel('Seconds of step 1')).toBeVisible();
  }
  await page.getByRole('link', { name: 'Setup' }).click();
  await ask.getByRole('button', { name: 'Discard' }).click();
  await expect(page.getByRole('tab', { name: 'Log' })).toBeVisible();
});

test('switching to Customize during a hold ends the hold', async ({ page }) => {
  await startActivity(page, 'Watch Apple TV');
  await page.getByRole('radio', { name: 'Harmony 550' }).click();
  await key(page, 'volume-up').hover();
  await page.mouse.down();
  await page.waitForTimeout(400);
  await page.getByRole('radio', { name: 'Customize' }).evaluate((el: HTMLElement) => el.click());
  await page.waitForTimeout(400);
  const after = (await sent(page)).length;
  await page.waitForTimeout(700);
  expect((await sent(page)).length).toBe(after);
  await page.mouse.up();
});
