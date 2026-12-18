import { expect, test } from '@playwright/test';

const password = 'E2e-Tracepoint-Password-928!';

test('register, sign in, create an investigation, and load its live detail', async ({ page }) => {
  // The backend's EmailStr validator rejects the reserved .test TLD; use example.com,
  // as in the A–H workflow test, to keep this synthetic account non-deliverable.
  const email = `playwright-${Date.now()}@example.com`;
  await page.goto('/register');
  await page.getByLabel('Display name').fill('Playwright Investigator');
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page).toHaveURL(/\/login\?registered=1/);

  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole('heading', { name: 'Investigation overview' })).toBeVisible();

  await page.goto('/investigations/new');
  await page.getByLabel('Investigation title').fill(`Browser acceptance ${Date.now()}`);
  await page.getByLabel('Description').fill('Created by the local Playwright acceptance journey.');
  await page.getByRole('button', { name: 'Create investigation' }).click();
  await expect(page).toHaveURL(/\/investigations\/[0-9a-f-]{36}$/i);
  await expect(page.getByRole('heading', { name: 'Investigation details' })).toBeVisible();
  await expect(page.getByText(/case number/i)).toBeVisible();
});
