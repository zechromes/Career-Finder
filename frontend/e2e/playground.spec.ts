// The playground runs one stage at a time and shows its output without saving anything.
import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

test('upload stage shows the extracted profile and its check', async ({ page }) => {
  await page.goto('/eval')
  await expect(page.getByRole('heading', { name: 'Pipeline playground' })).toBeVisible()
  await expect(page.getByRole('tab', { name: '1. Upload' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await page.getByLabel('Resume PDF').setInputFiles({
    name: 'resume.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4 mock fixture'),
  })
  await page.getByRole('combobox', { name: 'Model' }).fill('gpt-4o-mini')
  await page.getByRole('button', { name: 'Run upload' }).click()
  await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: 'Read by gpt-4o-mini' })).toBeVisible()
  await expect(page.getByText('Python and SQL work at a junior level.')).toBeVisible()
  // Entries are split into title, then company and dates.
  await expect(page.getByText('Example Co · March 2024 – Present')).toBeVisible()
  await expect(page.getByRole('listitem').filter({ hasText: 'Junior Data Analyst' })).toBeVisible()
  await expect(page.getByText('Kubernetes').last()).toBeVisible()
  await expect(page.getByText('Certifications').last()).toBeVisible()
  // Let the button's 200 ms fade back from disabled finish before checking contrast.
  await expect(page.getByRole('button', { name: 'Run upload' })).toBeEnabled()
  await page.waitForTimeout(300)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  // The fast pipeline runs on the same resume, with the model field as the section model.
  await page.getByRole('combobox', { name: 'Pipeline' }).selectOption('fast')
  await expect(page.getByRole('combobox', { name: 'Section model' })).toHaveValue('gpt-4o-mini')
  await page.getByRole('button', { name: 'Run upload' }).click()
  await expect(
    page.getByRole('status').filter({ hasText: 'fast pipeline: 3 sections with gpt-4o-mini' }),
  ).toBeVisible()
})

test('ingestion stage shows kept and dropped jobs and stays linkable', async ({ page }) => {
  await page.goto('/eval')
  await page.getByRole('tab', { name: '2. Ingestion' }).click()
  await expect(page).toHaveURL(/stage=ingestion/)
  const roles = page.getByRole('textbox', { name: 'Target roles', exact: true })
  await roles.fill('Data Analyst')
  await roles.press('Enter')
  // No location means worldwide, as in a real search, and the hint sits under the field.
  await expect(page.getByRole('button', { name: 'Run ingestion' })).toBeEnabled()
  const hint = page.getByText('Leave empty to search worldwide.')
  const field = page.getByRole('combobox', { name: 'Locations', exact: true })
  expect((await hint.boundingBox())!.y).toBeGreaterThan((await field.boundingBox())!.y)
  expect(Math.abs((await hint.boundingBox())!.x - (await field.boundingBox())!.x)).toBeLessThan(40)
  const locations = page.getByRole('combobox', { name: 'Locations', exact: true })
  await locations.fill('Sydney')
  await locations.press('Enter')
  await page.getByRole('button', { name: 'Run ingestion' }).click()
  // While the boards are searched, a progress bar shows the live status and count.
  const progress = page.getByRole('progressbar', { name: 'Job collection progress' })
  await expect(progress).toHaveAttribute('aria-valuetext', /Collection round 2\/30: seek/)
  await expect(page.getByText('4 postings kept so far')).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: 'eligible postings' })).toBeVisible()
  await expect(progress).toBeHidden()
  await expect(page.getByRole('link', { name: 'Junior Data Analyst' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'posted too long ago' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Filtered out' })).toBeVisible()
  // Dropped jobs are grouped by reason, each group opening to job cards.
  await page.getByText('Filtered out: posted too long ago · 1').click()
  await expect(page.getByRole('link', { name: 'Old Analyst Role' })).toBeVisible()
  // Search and board filter narrow both the kept and the dropped lists.
  const jobSearch = page.getByRole('searchbox', { name: 'Search jobs' })
  await jobSearch.fill('old analyst')
  await expect(page.getByText('No kept jobs match the search.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Old Analyst Role' })).toBeVisible()
  await jobSearch.fill('example co')
  await expect(page.getByText('No dropped jobs match the search.')).toBeVisible()
  await jobSearch.fill('')
  await page.getByRole('combobox', { name: 'Board' }).selectOption('linkedin')
  await expect(page.getByRole('link', { name: 'Junior Data Analyst' })).toBeVisible()
  await page.getByRole('combobox', { name: 'Board' }).selectOption('')
  await expect(page.getByText('Kept for matching')).toBeVisible()
  // linkedin: 3 collected, 1 kept, 2 dropped.
  await expect(page.getByRole('row', { name: 'linkedin 3 1 2' })).toBeVisible()
  // Latency per step, the full collected post, and the raw API output.
  await page.getByText('Latency · 41.5 s total').click()
  await expect(page.getByRole('rowheader', { name: 'jobs.filter_descriptions' })).toBeVisible()
  await page.getByText('Show collected post').click()
  await expect(page.getByLabel('Collected description for Junior Data Analyst')).toContainText(
    'Synthetic posting: Python and SQL reporting.',
  )
  await expect(page.getByText('9 embedded tokens')).toBeVisible()
  // The record a real search stores in ChromaDB: embedded text plus metadata.
  await page.locator('summary', { hasText: 'Vector DB record' }).click()
  await expect(page.getByLabel('Embedded text for Junior Data Analyst')).toContainText(
    'Python and SQL reporting.',
  )
  await expect(page.getByLabel('Vector metadata for Junior Data Analyst')).toContainText(
    'focused-v1',
  )
  await expect(page.getByText('Normalized place: sydney, australia')).toBeVisible()
  await page.getByText('Raw API response').click()
  await expect(page.getByLabel('Raw ingestion API response')).toContainText(
    '"description_chars": 1800',
  )
  await expect(page.getByRole('button', { name: 'Run ingestion' })).toBeEnabled()
  await page.waitForTimeout(300)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.reload()
  await expect(page.getByRole('tab', { name: '2. Ingestion' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

test('pre-retrieval through generation run in pipeline order', async ({ page }) => {
  await page.goto('/eval?stage=retrieval')
  // Each stage names what it still needs.
  await expect(page.getByText('Still needed first: Upload, Ingestion')).toBeVisible()
  await page.getByRole('tab', { name: '1. Upload' }).click()
  await page.getByLabel('Resume PDF').setInputFiles({
    name: 'resume.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4 mock fixture'),
  })
  await page.getByRole('button', { name: 'Run upload' }).click()
  await expect(page.getByRole('heading', { name: 'Alex Example' })).toBeVisible()
  await page.getByRole('tab', { name: '2. Ingestion' }).click()
  const roles = page.getByRole('textbox', { name: 'Target roles', exact: true })
  await roles.fill('Junior Data Analyst')
  await roles.press('Enter')
  await page.getByRole('button', { name: 'Run ingestion' }).click()
  await expect(page.getByRole('link', { name: 'Junior Data Analyst' })).toBeVisible()
  await page.getByRole('tab', { name: '3. Pre-Retrieval' }).click()
  await expect(page).toHaveURL(/stage=pre-retrieval/)
  await page.getByRole('button', { name: 'Build pre-filter' }).click()
  await expect(page.getByText('1 of 1 jobs eligible for Retrieval')).toBeVisible()
  await expect(page.getByText('sydney, australia')).toBeVisible()
  await page.getByRole('tab', { name: 'B. Search queries' }).click()
  // No families to choose: the query architect builds all three kinds in one call.
  await expect(page.getByRole('checkbox')).toHaveCount(0)
  await page.getByRole('button', { name: 'Generate queries' }).click()
  await expect(page.getByRole('cell', { name: 'Keywords: Python SQL Excel' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Keyword stack · BM25' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'HyDE ad · meaning' })).toBeVisible()
  await expect(page.getByRole('cell', { name: '0.333' })).toHaveCount(3)
  await page.getByRole('tab', { name: '5. Post-Retrieval' }).click()
  await expect(page.getByText('Still needed first: Retrieval.')).toBeVisible()
  await page.getByRole('tab', { name: '4. Retrieval' }).click()
  await expect(page.getByText('1 of 1 jobs eligible under the hard pre-filter')).toBeVisible()
  await page.getByRole('button', { name: 'Run retrieval' }).click()
  await expect(page.getByRole('heading', { name: 'Retrieved: 1 of 1 jobs' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run retrieval' })).toBeEnabled()
  await page.waitForTimeout(300)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.getByRole('tab', { name: '5. Post-Retrieval' }).click()
  // Career level and years come from Pre-Retrieval; the four controls are all there is.
  await expect(page.getByText('Candidate: junior · 1 relevant years')).toBeVisible()
  await page.getByRole('checkbox', { name: 'Seniority penalty' }).uncheck()
  await page.getByLabel('Rerank pool cap').selectOption('150')
  await page.getByRole('button', { name: 'Run post-retrieval' }).click()
  await expect(page.getByRole('heading', { name: 'Shortlist: 1 of 1 jobs' })).toBeVisible()
  await expect(page.getByText('same rank')).toBeVisible()
  await expect(page.getByText(/final 0\.900 = rerank 0\.800 × seniority 1\.000/)).toBeVisible()
  await expect(page.getByText(/\+ skill 0\.100/)).toBeVisible()
  // The breakdown opens from the score line.
  await page.getByText(/final 0\.900 = rerank/).click()
  await expect(page.getByText('posting junior · you junior → ×1.000')).toBeVisible()
  await expect(page.getByText('python: needs 2y · you 3.0y (dated roles)')).toBeVisible()
  await expect(page.getByText('“2+ years of Python for reporting.”')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Junior Data Analyst' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run post-retrieval' })).toBeEnabled()
  await page.waitForTimeout(300)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  await page.getByRole('tab', { name: '6. Generation' }).click()
  await expect(page).toHaveURL(/stage=generation/)
  await expect(page.getByRole('checkbox', { name: 'Ollama (local)' })).toBeChecked()
  await page.getByRole('button', { name: 'Run generation' }).click()
  // A failed model is shown as a failure, never as a verdict.
  await expect(page.getByText('Failed: network: connection refused')).toBeVisible()
  await expect(page.getByText('Mark verdicts below')).toHaveCount(2)
  await page.getByLabel('Your verdict').selectOption('strong_match')
  await expect(page.getByRole('row', { name: /claude-test .* 1 of 1/ })).toBeVisible()
  await expect(page.getByRole('row', { name: /ollama-test .* 0 of 1/ })).toBeVisible()
  await page.waitForTimeout(300)
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
})
