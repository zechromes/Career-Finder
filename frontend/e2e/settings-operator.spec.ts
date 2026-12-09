// On a hosted server, caches stay locked until the operator enters the operator token.
import { test, expect } from '@playwright/test'

test('the operator token unlocks caches only in this browser', async ({ page }) => {
  await page.addInitScript(() => sessionStorage.setItem('mock-scenario', 'operator-locked'))
  await page.goto('/')
  await page.getByRole('link', { name: 'Settings' }).click()
  // A visitor still sees and uses the keys section.
  await expect(page.getByRole('heading', { name: 'Bring your own keys' })).toBeVisible()
  await page.getByRole('link', { name: 'Cache' }).click()
  await expect(page.getByRole('button', { name: 'Clear all' })).toHaveCount(0)

  const token = page.getByLabel('Operator token')
  await token.fill('wrong-token')
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByText('That operator token was not accepted.')).toBeVisible()

  await token.fill('mock-operator-token')
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByText('Operator access unlocked in this browser.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Clear all' })).toBeVisible()

  await page.getByRole('button', { name: 'Forget operator token' }).click()
  await expect(page.getByLabel('Operator token')).toBeVisible()
})
