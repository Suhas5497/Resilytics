import { expect, test } from '@playwright/test';

import { installMockApi, seedAuthenticatedSession } from './support/mockApi';

test('hubspot onboarding opens provider authorization flow', async ({ page }) => {
  await seedAuthenticatedSession(page);
  await installMockApi(page, {
    workspaceStatus: {
      has_data: false,
      data_state: 'no_data',
    },
    connectorCatalog: {
      connectors: [{ key: 'hubspot', label: 'HubSpot CRM' }],
      templates: {
        hubspot: {
          source_object: 'deals',
          auth: {
            mode: 'oauth',
            label: 'OAuth 2.0 or private app token',
            supports_refresh: true,
            required_scopes: ['crm.objects.deals.read'],
          },
          mapping: {},
        },
      },
    },
    connectorStatus: {
      connector: {
        id: 21,
        company_id: 1,
        connector_type: 'hubspot',
        display_name: 'HubSpot CRM',
        status: 'configured',
        has_encrypted_credentials: true,
        metadata: {},
      },
      lifecycle_state: 'CONFIGURING',
      lifecycle_label: 'Configuring connector',
      auth_status: {
        mode: 'oauth',
        label: 'OAuth 2.0',
        supports_refresh: true,
        required_scopes: ['crm.objects.deals.read'],
        granted_scopes: [],
        missing_scopes: ['crm.objects.deals.read'],
        scope_status: 'missing_scopes',
        connection_state: 'pending_authorization',
        token_status: 'pending',
        refresh_available: false,
        proof_summary: 'OAuth 2.0 lifecycle is tracked with token status pending.',
        reauth_required: true,
        next_action: 'Complete connector authorization before the first sync.',
      },
      sync_history: [],
      activation_payload: null,
    },
  });
  await page.route('https://oauth.example.local/**', async (route) => {
    await route.fulfill({ status: 200, contentType: 'text/html', body: '<html><body>OAuth provider stub</body></html>' });
  });

  await page.goto('/dashboard/onboarding');
  await page.getByRole('button', { name: /Connect source/i }).click();

  await expect(page.getByRole('button', { name: /Authorize with HubSpot CRM/i })).toBeVisible();
  await page.getByRole('button', { name: /Authorize with HubSpot CRM/i }).click();
  await expect(page).toHaveURL(/oauth\.example\.local\/hubspot\/authorize/);
});

test('quickbooks callback state restores onboarding and shows queue action', async ({ page }) => {
  await seedAuthenticatedSession(page);
  await installMockApi(page, {
    workspaceStatus: {
      has_data: false,
      data_state: 'no_data',
    },
    connectorCatalog: {
      connectors: [
        { key: 'hubspot', label: 'HubSpot CRM' },
        { key: 'quickbooks', label: 'QuickBooks Online' },
      ],
      templates: {
        hubspot: {
          source_object: 'deals',
          auth: {
            mode: 'oauth',
            label: 'OAuth 2.0 or private app token',
            supports_refresh: true,
            required_scopes: ['crm.objects.deals.read'],
          },
          mapping: {},
        },
        quickbooks: {
          source_object: 'invoice',
          auth: {
            mode: 'oauth',
            label: 'OAuth 2.0',
            supports_refresh: true,
            required_scopes: ['com.intuit.quickbooks.accounting'],
          },
          mapping: {},
        },
      },
    },
    connectorStatus: {
      connector: {
        id: 42,
        company_id: 1,
        connector_type: 'quickbooks',
        display_name: 'QuickBooks Online',
        status: 'configured',
        has_encrypted_credentials: true,
        metadata: {},
      },
      lifecycle_state: 'CONFIGURING',
      lifecycle_label: 'Configuring connector',
      auth_status: {
        mode: 'oauth',
        label: 'OAuth 2.0',
        supports_refresh: true,
        required_scopes: ['com.intuit.quickbooks.accounting'],
        granted_scopes: ['com.intuit.quickbooks.accounting'],
        missing_scopes: [],
        scope_status: 'verified',
        connection_state: 'connected',
        token_status: 'active',
        refresh_available: true,
        proof_summary: 'OAuth 2.0 lifecycle is tracked with token status active and 1 granted scopes.',
        reauth_required: false,
        next_action: 'Sync can run with the current connector authorization.',
      },
      ingestion_job: null,
      sync_history: [],
      activation_payload: null,
    },
  });

  await page.goto(
    '/dashboard/onboarding?connector_oauth=success&connector_id=42&connector_type=quickbooks&message=QuickBooks%20authorization%20connected.',
  );

  await expect(page.getByRole('button', { name: /Queue first sync/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /Authorize with QuickBooks/i })).toBeVisible();
});
