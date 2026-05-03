import { expect, test } from '@playwright/test';

import { installMockApi, seedAuthenticatedSession } from './support/mockApi';

test('decisions page exposes governance history and collaboration controls', async ({ page }) => {
  await seedAuthenticatedSession(page);
  await installMockApi(page, {
    workspaceStatus: {
      has_data: true,
      data_state: 'live_data',
      data_origin: 'live',
    },
  });

  await page.goto('/dashboard/decisions');

  await expect(page.getByText('Decision Command Center')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Save Note' })).toBeVisible();
  await expect(page.getByText('Status History')).toBeVisible();
  await expect(page.getByText('Collaboration Notes')).toBeVisible();

  const noteBox = page.getByPlaceholder(/Add approval rationale/i).first();
  await noteBox.fill('Browser regression confirmed governance note flow.');
  await page.getByRole('button', { name: 'Save Note' }).click();
  await expect(noteBox).toHaveValue('');
});
