const { test, expect } = require('@playwright/test');

test('HUD login and roster poll shell', async ({ page }) => {
  await page.goto('/hud/login');
  await page.fill('input[name="extension"]', '801');
  await page.fill('input[name="password"]', '801');
  await page.click('button[type="submit"]');
  await expect(page).toHaveURL(/\/hud$/);
  await expect(page.locator('#roster')).toBeVisible();
  await expect(page.locator('#parking')).toBeVisible();
  await expect(page.locator('#holds')).toBeVisible();
  await expect(page.locator('#queues')).toBeVisible();
});
