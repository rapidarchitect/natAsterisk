const { defineConfig } = require('@playwright/test');

module.exports = defineConfig({
  testDir: './tests',
  timeout: 60_000,
  use: {
    baseURL: process.env.HUD_URL || 'http://127.0.0.1:18080',
    headless: true,
  },
});
