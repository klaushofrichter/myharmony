import { expect, type Page } from '@playwright/test';
import { login, sent, startActivity, test } from './helpers';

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

const lcd = (page: Page) => page.getByTestId('remote-screen');

test('names and entries of the screen', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('play_ps5');
  await lcd(page).click({ position: { x: 20, y: 8 } });
  await editor(page).getByLabel('Short name').fill('PlayStation');
  await expect(editor(page)).toContainText('11 of 9: will be cut');
  await editor(page).getByLabel('Short name').fill('PS5');
  await expect(editor(page)).toContainText('3 of 9');
  for (const [n, label, command] of [[1, 'Game', 'InputGame'], [2, 'Sound off', 'Mute']] as const) {
    await editor(page).getByRole('button', { name: 'Add an entry' }).click();
    const entry = editor(page).getByRole('group', { name: `Entry ${n}` });
    await entry.getByLabel('Label').fill(label);
    await entry.getByRole('button', { name: 'Add a command' }).click();
    await entry.getByLabel('Device of step 1').selectOption('avr');
    await entry.getByLabel('Command of step 1').selectOption(command);
  }
  await editor(page).getByRole('button', { name: 'Move entry 2 up' }).click();
  await save(page);
  await expect(lcd(page)).toContainText('PS5');
  await expect(lcd(page).getByRole('button')).toHaveText(['Sound off', 'Game']);
  await editor(page).getByRole('button', { name: 'Remove entry 2' }).click();
  await save(page);
  await expect(lcd(page).getByRole('button')).toHaveText(['Sound off']);
  const button = editor(page).getByRole('button', { name: 'Save', exact: true });
  await expect(button).toBeDisabled(); // nothing is unsaved any more
  await editor(page).getByLabel('Name', { exact: true }).fill('Play PS5 '); // saved without the space: no change
  await save(page);
  await expect(editor(page).getByLabel('Name', { exact: true })).toHaveValue('Play PS5');
  await expect(button).toBeDisabled();
  await page.getByRole('radio', { name: 'Use' }).click();
  await startOnScreen(page, 'PS5');
  const before = (await sent(page)).length;
  await key(page, 'screen-1').click();
  await expect.poll(async () => (await sent(page)).slice(before)).toEqual(['avr: Mute']);
});

async function startOnScreen(page: Page, name: string) {
  const entry = lcd(page).getByRole('button', { name, exact: true });
  if (!await entry.isVisible()) await key(page, 'activities').click();
  await entry.click();
  await expect(lcd(page)).not.toContainText('Starting');
  await expect.poll(async () => (await (await page.request.get('/api/state')).json()).current_activity).toBe('play_ps5');
  await expect(lcd(page).locator('p')).toHaveText(name);
}

test('a silver key opens the screen editor; empty labels cannot be saved', async ({ page }) => {
  await customize(page);
  await key(page, 'screen-2').click();
  await editor(page).getByRole('button', { name: 'Add an entry' }).click();
  await expect(editor(page).getByRole('button', { name: 'Save', exact: true })).toBeDisabled();
  await editor(page).getByLabel('Label').last().fill('x');
  await expect(editor(page).getByRole('button', { name: 'Save', exact: true })).toBeEnabled();
  await editor(page).getByLabel('Name', { exact: true }).fill('');
  await expect(editor(page).getByRole('button', { name: 'Save', exact: true })).toBeDisabled();
});

test('which activities the remote has, and their order', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('');
  await expect(lcd(page).getByRole('button')).toHaveText(['Watch App…', 'Play PS5', 'Movies']);
  await editor(page).getByRole('button', { name: 'Move Movie Night with Friends up' }).click();
  await editor(page).getByRole('button', { name: 'Remove Watch Apple TV' }).click();
  await save(page);
  await expect(lcd(page).getByRole('button')).toHaveText(['Movies', 'Play PS5']);
  await page.getByRole('radio', { name: 'Use' }).click();
  await expect(page.getByTestId('remote-screen')).toBeVisible();
  const r = (await (await page.request.get('/api/remotes')).json()).remotes[0];
  expect(r.activities).toEqual(['movie_night', 'play_ps5']);
  await page.getByRole('radio', { name: 'Customize' }).click();
  await page.getByLabel('Activity', { exact: true }).selectOption('');
  await editor(page).getByRole('button', { name: 'Add Watch Apple TV' }).click();
  await editor(page).getByRole('button', { name: 'Use all activities' }).click();
  await expect(lcd(page).getByRole('button')).toHaveText(['Watch App…', 'Play PS5', 'Movies']);
});

test('a remote without a screen edits the names in the same place', async ({ page }) => {
  await customize(page, 'Smart Control');
  await page.getByLabel('Activity', { exact: true }).selectOption('play_ps5');
  await page.getByRole('button', { name: 'Name' }).click();
  await expect(editor(page).getByRole('button', { name: 'Add an entry' })).toHaveCount(0);
  await editor(page).getByLabel('Name', { exact: true }).fill('PlayStation');
  await save(page);
  await expect(page.getByLabel('Activity', { exact: true })).toContainText('PlayStation');
});

test('a conflict keeps the typed names', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('play_ps5');
  await key(page, 'screen-1').click();
  await editor(page).getByLabel('Short name').fill('Mine');
  await page.request.patch('/api/activities/play_ps5', { data: { short_name: 'Theirs' } });
  await save(page);
  await expect(editor(page).getByRole('alert')).toContainText('changed elsewhere');
  await expect(editor(page).getByLabel('Short name')).toHaveValue('Mine');
  await editor(page).getByRole('button', { name: 'Load the new version' }).click();
  await expect(editor(page).getByLabel('Short name')).toHaveValue('Theirs');
});

test('the editor of the activity before is gone while the next one loads', async ({ page }) => {
  await customize(page);
  await key(page, 'a').click();
  await expect(editor(page)).toBeVisible();
  let go = () => {};
  const held = new Promise<void>((resolve) => { go = resolve; });
  await page.route('**/api/activities/movie_night', async (route) => { await held; await route.continue(); });
  await page.getByLabel('Activity', { exact: true }).selectOption('movie_night');
  await expect(page.getByText('Loading…')).toBeVisible();
  await expect(editor(page)).toHaveCount(0);
  go();
  await expect(editor(page)).toBeVisible();
});

test('a change made elsewhere does not touch an unsaved list of activities', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('');
  await editor(page).getByRole('button', { name: 'Remove Watch Apple TV' }).click();
  await page.request.patch('/api/activities/play_ps5', { data: { short_name: 'Theirs' } });
  await page.waitForTimeout(3500); // one refresh of the page
  await expect(editor(page).getByRole('button', { name: 'Add Watch Apple TV' })).toBeVisible();
  await save(page);
  await expect(editor(page).getByRole('alert')).toContainText('changed elsewhere');
  await editor(page).getByRole('button', { name: 'Load the new version' }).click();
  await expect(editor(page).getByRole('button', { name: 'Remove Watch Apple TV' })).toBeVisible();
  await editor(page).getByRole('button', { name: 'Remove Watch Apple TV' }).click();
  await save(page);
  await expect(lcd(page).getByRole('button')).toHaveText(['Theirs', 'Movies']);
});

test('an activity deleted elsewhere is said, and what was typed stays until then', async ({ page }) => {
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('movie_night');
  await key(page, 'screen-1').click();
  await editor(page).getByLabel('Short name').fill('Mine');
  await page.request.delete('/api/activities/movie_night');
  const gone = page.getByRole('alert').filter({ hasText: 'deleted elsewhere' });
  await expect(gone).toBeVisible();
  await expect(editor(page).getByLabel('Short name')).toHaveValue('Mine');
  await gone.getByRole('button', { name: 'Discard my changes' }).click();
  await expect(page.getByLabel('Activity', { exact: true })).toHaveValue('watch_appletv');
  await expect(editor(page)).toBeVisible();
  await page.getByRole('radio', { name: 'Use' }).click(); // nothing left to ask about
  await expect(page.getByRole('radio', { name: 'Use' })).toBeChecked();
});

test('a key for every activity shows the steps that come back without it', async ({ page }) => {
  await page.request.patch('/api/activities/watch_appletv', { data: { buttons: {
    Guide: [{ kind: 'command', device: 'avr', command: 'Mute' }] } } });
  await page.request.put('/api/global-buttons/Guide', { data: { target: 'play_ps5' } });
  await customize(page);
  await page.getByLabel('Activity', { exact: true }).selectOption('watch_appletv');
  await key(page, 'guide').click();
  await editor(page).getByLabel('In every activity').selectOption('');
  await expect(editor(page).getByLabel('Command of step 1')).toHaveValue('Mute');
});
