// Cover letter Word download: saves the file, or shows the server's error; no network.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import CoverLetter from '../src/components/CoverLetter.vue'

const letter = {
  name: 'Sam Example',
  greeting: 'Dear Hiring Manager,',
  paragraphs: ['I build pipelines.'],
  sign_off: 'Yours sincerely',
  generated_at: 1_800_000_000,
}
const job = {
  title: 'Data Engineer',
  company: 'Example Co',
  apply_url: 'https://example.test/1',
  cover_letter: letter,
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

function chooseWord() {
  const wrapper = mount(CoverLetter, { props: { job: job as any, runId: 'run1' } })
  const word = wrapper.findAll('button').find((item) => item.text() === 'Word (.docx)')!
  return { wrapper, click: word.trigger('click') }
}

it('downloads the saved letter as a Word file', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(new Blob(['docx']), { status: 200 }))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('URL', { ...URL, createObjectURL: () => 'blob:letter', revokeObjectURL: vi.fn() })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    expect(this.download).toBe('Sam Example Cover Letter.docx')
    expect(this.href).toBe('blob:letter')
  })
  const { wrapper } = chooseWord()
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith(
    '/api/searches/run1/cover-letter.docx?key=https%3A%2F%2Fexample.test%2F1',
  )
  expect(click).toHaveBeenCalledOnce()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  click.mockRestore()
})

it('shows the error instead of saving an error response', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json({ detail: 'Not Found' }, { status: 404 })),
  )
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click')
  const { wrapper } = chooseWord()
  await flushPromises()
  expect(click).not.toHaveBeenCalled()
  expect(wrapper.get('[role="alert"]').text()).toBe('Word download failed: Not Found')
  click.mockRestore()
})
