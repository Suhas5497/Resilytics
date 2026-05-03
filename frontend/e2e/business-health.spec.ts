import { expect, test } from '@playwright/test';

import { installMockApi, seedAuthenticatedSession } from './support/mockApi';

test('business health shows forecast audit state when calibration is provisional', async ({ page }) => {
  await seedAuthenticatedSession(page);
  await installMockApi(page, {
    workspaceStatus: {
      has_data: true,
      data_state: 'live_data',
      data_origin: 'live',
      active_dataset_version_id: 77,
      active_dataset_version_label: 'fresh_sales.csv',
      active_dataset_source_name: 'fresh_sales.csv',
    },
  });

  await page.goto('/dashboard/business-health');

  await expect(page.getByRole('heading', { name: 'Business Health' }).first()).toBeVisible();
  await expect(page.getByText('Audit Trail: Forecast Confidence')).toBeVisible();
  await expect(page.getByText('Directional only', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('Backtest gate has not passed yet.').first()).toBeVisible();
});
