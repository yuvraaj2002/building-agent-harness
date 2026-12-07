/**
 * Fast UI smoke: Ready after boot + send enters Running + fake-model path via API override.
 * Requires API :8000 and Vite :5173.
 */
import { chromium } from 'playwright'

const UI = process.env.UI_URL || 'http://127.0.0.1:5173'
const failures = []
const assert = (cond, msg) => {
  if (!cond) failures.push(msg)
}

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
const consoleErrors = []
page.on('console', (msg) => {
  if (msg.type() === 'error') consoleErrors.push(msg.text())
})
page.on('pageerror', (err) => consoleErrors.push(String(err)))

const apiPosts = []
page.on('response', (res) => {
  if (res.request().method() !== 'POST' || !res.url().includes('/api/sessions')) return
  apiPosts.push({ status: res.status(), path: new URL(res.url()).pathname })
})

// Force FakeModel for deterministic fast runs (UI default may be qwen3:4b).
await page.route('**/api/sessions', async (route) => {
  if (route.request().method() !== 'POST') return route.continue()
  const url = route.request().url()
  if (url.includes('/messages')) return route.continue()
  const raw = route.request().postData() || '{}'
  let body
  try {
    body = JSON.parse(raw)
  } catch {
    body = {}
  }
  body.model = 'fake-model'
  return route.continue({
    postData: JSON.stringify(body),
    headers: {
      ...route.request().headers(),
      'content-type': 'application/json',
    },
  })
})

try {
  await page.goto(UI, { waitUntil: 'domcontentloaded', timeout: 30_000 })

  await page
    .waitForFunction(() => {
      const badges = [...document.querySelectorAll('[role="status"]')]
      return badges.some((el) => /Ready|API error/i.test(el.textContent || ''))
    }, { timeout: 20_000 })
    .catch(() => failures.push('Never reached Ready (Strict Mode boot bug?)'))

  const bootStatus = await page.getByRole('status').first().innerText().catch(() => '')
  assert(/Ready/i.test(bootStatus), `Expected Ready after boot, got: ${bootStatus}`)

  const chip = page.getByRole('button', { name: 'List workspace' })
  await chip.waitFor({ timeout: 5_000 })
  await chip.click()

  await page
    .waitForFunction(() => {
      const badges = [...document.querySelectorAll('[role="status"]')]
      return badges.some((el) => /Running|Streaming|tools/i.test(el.textContent || ''))
    }, { timeout: 10_000 })
    .catch(() => failures.push('Send did not enter Running'))

  await page
    .waitForFunction(() => {
      const badges = [...document.querySelectorAll('[role="status"]')]
      return badges.some((el) => /Ready/i.test(el.textContent || ''))
    }, { timeout: 30_000 })
    .catch(() => failures.push('Did not return to Ready after fake-model send'))

  const bodyText = await page.locator('body').innerText()
  assert(
    /list_files|calculator\.py|README|Finished\.|What files are in the workspace/i.test(bodyText),
    `Missing transcript content: ${bodyText.slice(0, 500)}`,
  )

  assert(
    apiPosts.some((p) => p.path.includes('/messages') && p.status === 200),
    `Expected POST .../messages 200; saw ${JSON.stringify(apiPosts)}`,
  )

  console.log(JSON.stringify({ ok: failures.length === 0, failures, consoleErrors, apiPosts, bootStatus }, null, 2))
} finally {
  await browser.close()
}

process.exit(failures.length === 0 ? 0 : 1)
