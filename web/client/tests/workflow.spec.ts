import {test, expect, Page} from '@playwright/test';
import {readFile} from 'node:fs/promises';

async function prepare(page:Page){
  await page.goto('/');
  await page.getByLabel('Mode').selectOption('fix');
  await page.getByRole('button',{name:'Run investigation'}).click();
  await expect(page.getByRole('heading',{name:'Review proposed patch'})).toBeVisible({timeout:20000});
}

test('sample review survives refresh; rejection denies download',async ({page})=>{
  await prepare(page);
  await page.reload();
  await expect(page.getByRole('heading',{name:'Review proposed patch'})).toBeVisible();
  await page.getByRole('button',{name:'Reject',exact:true}).click();
  await expect(page.getByText('Rejected. Patch download is disabled.')).toBeVisible();
  await expect(page.getByRole('link',{name:'Download approved patch'})).toHaveCount(0);
});

test('approved patch downloads exactly as reviewed',async ({page})=>{
  await prepare(page);
  const expected=await page.getByTestId('patch-diff').textContent();
  await page.getByRole('button',{name:'Approve download'}).click();
  const download=page.waitForEvent('download');
  await page.getByRole('link',{name:'Download approved patch'}).click();
  const file=await (await download).path();
  expect(file).not.toBeNull();
  expect(await readFile(file!,'utf8')).toBe(expected);
});
