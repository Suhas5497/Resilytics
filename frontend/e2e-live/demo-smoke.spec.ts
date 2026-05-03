import { expect, test, type Page } from '@playwright/test';

const loginEmail = process.env.PLAYWRIGHT_LOGIN_EMAIL || 'admin@resilytics.local';
const loginPassword = process.env.PLAYWRIGHT_LOGIN_PASSWORD || 'Admin@123456';

async function openDemoWorkspace(page: Page) {
  await page.goto('/login');

  const demoButton = page.getByRole('button', { name: 'Open Demo Workspace' });
  if (await demoButton.count()) {
    await demoButton.click();
  } else {
    await page.getByLabel('Email').fill(loginEmail);
    await page.getByLabel('Password').fill(loginPassword);
    await page.getByRole('button', { name: 'Sign In' }).click();
  }

  await expect(page).toHaveURL(/\/dashboard\/business-health$/);
}

test('seeded demo tenant opens business health on the live stack', async ({ page }) => {
  await openDemoWorkspace(page);

  await expect(page.getByRole('heading', { name: 'Business Health' }).first()).toBeVisible();
  await expect(page.getByText('Audit Trail: Forecast Confidence')).toBeVisible();
});

test('seeded demo tenant can open decisions and data freshness surfaces', async ({ page }) => {
  await openDemoWorkspace(page);

  await page.goto('/dashboard/decisions');
  await expect(page.getByText('Decision Command Center')).toBeVisible();

  await page.goto('/dashboard/data-upload');
  await expect(page.getByText('Live Data Freshness')).toBeVisible();
  await expect(page.getByText('Active Dataset')).toBeVisible();
});
