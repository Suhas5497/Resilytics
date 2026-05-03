import { expect, test } from '@playwright/test';

import { installMockApi } from './support/mockApi';

test('login routes an empty tenant into onboarding', async ({ page }) => {
  await installMockApi(page, {
    workspaceStatus: {
      has_data: false,
      data_state: 'no_data',
      recommended_route: '/dashboard/onboarding',
    },
  });

  await page.goto('/login');
  await page.getByLabel('Email').fill('admin@resilytics.local');
  await page.getByLabel('Password').fill('Admin@123456');
  await page.getByRole('button', { name: 'Sign In' }).click();

  await expect(page).toHaveURL(/\/dashboard\/onboarding$/);
  await expect(page.getByText('Connect Sales Data To Unlock Decision Intelligence')).toBeVisible();
});
