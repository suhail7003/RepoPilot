import {test, expect, Page} from '@playwright/test';
import {readFile} from 'node:fs/promises';

async function openPatch(page: Page) {
  await page.getByRole('navigation', {name: 'Investigation views'}).getByRole('button', {name: 'Patch', exact: true}).click();
  await expect(page.getByRole('heading', {name: 'Proposed patch'})).toBeVisible();
}

async function prepare(page: Page) {
  await page.goto('/');
  await page.getByLabel('Use offline pagination sample').check();
  await page.getByLabel('Provider').selectOption('replay');
  await page.getByLabel('Mode').selectOption('fix');
  await page.getByRole('button', {name: 'Run investigation'}).click();
  await expect(page.getByRole('button', {name: /Review proposed patch/})).toBeVisible({timeout: 20000});
  await openPatch(page);
}

test('sample review survives refresh; rejection denies download', async ({page}) => {
  await prepare(page);
  await page.reload();
  await expect(page.getByRole('button', {name: /Review proposed patch/})).toBeVisible({timeout: 20000});
  await openPatch(page);
  await page.getByRole('button', {name: 'Reject', exact: true}).click();
  await expect(page.getByText('Rejected. Download disabled.')).toBeVisible();
  await expect(page.getByRole('link', {name: /Download approved patch/})).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('button', {name: /Review proposed patch/})).toBeVisible({timeout: 20000});
  await openPatch(page);
  await expect(page.getByText('Rejected. Download disabled.')).toBeVisible();
  await expect(page.getByRole('button', {name: 'Approve download'})).toBeDisabled();
});

test('approved patch downloads exactly as reviewed', async ({page}) => {
  await prepare(page);
  const diff = page.getByTestId('patch-diff');
  await expect(diff).not.toBeEmpty();
  const expected = await diff.textContent();
  await page.getByRole('button', {name: 'Approve download'}).click();
  const link = page.getByRole('link', {name: /Download approved patch/});
  await expect(link).toBeVisible();
  const download = page.waitForEvent('download');
  await link.click();
  const file = await (await download).path();
  expect(file).not.toBeNull();
  expect(await readFile(file!, 'utf8')).toBe(expected);
});
