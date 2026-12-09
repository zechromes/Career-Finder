// API keys are verified, kept encrypted in this browser, and sent with every API request.
import { test, expect } from '@playwright/test'

const KEY = 'sk-synthetic-browser-key-1234'

test('a saved key stays encrypted in the browser and is sent as a header', async ({ page }) => {
  // Fresh opens start at home, so go through the Settings link.
  await page.goto('/')
  await page.getByRole('link', { name: 'Settings' }).click()
  const openai = page.getByRole('form', { name: 'OpenAI GPT' })
  await openai.getByLabel('API key').fill(KEY)
  await openai.getByRole('button', { name: 'Verify & save' }).click()
  await expect(openai.getByText('Key verified and saved in this browser.')).toBeVisible()
  await expect(openai.getByText('Saved in this browser …1234')).toBeVisible()

  // IndexedDB holds only ciphertext, never the key itself.
  const stored = await page.evaluate(
    () =>
      new Promise<string>((resolve) => {
        const open = indexedDB.open('career-keys')
        open.onsuccess = () => {
          const get = open.result.transaction('vault').objectStore('vault').get('keys')
          get.onsuccess = () => resolve(new TextDecoder().decode(get.result.data))
        }
      }),
  )
  expect(stored).not.toContain(KEY)

  // After a reload the key is decrypted again and goes out with API requests.
  const sent = page.waitForRequest((request) => request.url().endsWith('/api/settings/keys'))
  await page.reload()
  expect((await sent).headers()['x-key-openai-api-key']).toBe(KEY)
  await expect(openai.getByText('Saved in this browser …1234')).toBeVisible()

  await openai.getByRole('button', { name: 'Remove' }).click()
  await expect(openai.getByText('Key removed from this browser.')).toBeVisible()
  await expect(openai.getByText('Not set')).toBeVisible()
  const after = page.waitForRequest((request) => request.url().endsWith('/api/settings/keys'))
  await page.reload()
  expect((await after).headers()['x-key-openai-api-key']).toBeUndefined()
})

test('a direct link opens the Settings section it names', async ({ page }) => {
  await page.goto('/settings/keys')
  await expect(page.getByRole('heading', { name: 'Bring your own keys' })).toBeVisible()
  await page.goto('/settings/cache')
  await expect(page.getByRole('heading', { name: 'Cache' })).toBeVisible()
  // Other pages still start at home on a fresh open.
  await page.goto('/privacy')
  await expect(page).toHaveURL(/\/$/)
})
