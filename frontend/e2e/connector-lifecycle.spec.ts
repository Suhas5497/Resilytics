import { expect, test } from '@playwright/test';

import { installMockApi, seedAuthenticatedSession } from './support/mockApi';

test('connector onboarding shows auth proof and sync history', async ({ page }) => {
  await seedAuthenticatedSession(page);
  await installMockApi(page, {
    workspaceStatus: {
      has_data: false,
      data_state: 'no_data',
    },
  });

  await page.goto('/dashboard/onboarding');
  await page.getByRole('button', { name: /Connect source/i }).click();

  await expect(page.getByText('Authorization proof')).toBeVisible();
  await expect(page.getByText('OAuth 2.0', { exact: true })).toBeVisible();
  await expect(page.getByText('Sync history')).toBeVisible();
  await expect(page.getByText('job-sync-1', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Refresh token available')).toBeVisible();
});
