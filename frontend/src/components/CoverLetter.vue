<!-- Generate, preview, print and copy a one-page cover letter for one job from the user's resume. -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api, usePipelineStore } from '../stores/pipeline'
import { jobKey } from '../stores/jobs'
import LetterSheet from './LetterSheet.vue'
import { ChevronDownIcon } from '@heroicons/vue/24/outline'
import type { components } from '../types/api'
import type { Job } from '../types/domain'
type Letter = components['schemas']['CoverLetter']
const props = defineProps<{ job: Job; runId: string }>()
const store = usePipelineStore()
const generated = ref<Letter | null>(null)
const busy = ref(false)
const error = ref('')
const copied = ref('')
watch(
  () => jobKey(props.job),
  () => {
    generated.value = null
    error.value = ''
    copied.value = ''
  },
)
const letter = computed(() => generated.value || props.job.cover_letter || null)
// The letter is dated the day it was written, e.g. "29 November 2026".
const dated = computed(() =>
  letter.value?.generated_at
    ? new Date(letter.value.generated_at * 1000).toLocaleDateString('en-AU', {
        day: 'numeric',
        month: 'long',
        year: 'numeric',
      })
    : '',
)
async function generate() {
  busy.value = true
  error.value = ''
  copied.value = ''
  try {
    const result = await api<Letter>(`/api/searches/${props.runId}/cover-letter`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: jobKey(props.job) }),
    })
    generated.value = result
    // Keep the loaded results in step with what the server saved for this job.
    for (const row of [
      ...(store.run?.recommendations || []),
      ...(store.run?.excluded_recommendations || []),
    ])
      if (jobKey(row) === jobKey(props.job)) row.cover_letter = result
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    busy.value = false
  }
}
function plainText(value: Letter) {
  return [
    value.name,
    ...(value.contact || []),
    '',
    dated.value,
    '',
    ...(value.recipient || []),
    '',
    value.subject,
    '',
    value.greeting,
    '',
    ...(value.paragraphs || []).flatMap((paragraph) => [paragraph, '']),
    `${value.sign_off},`,
    value.name,
  ]
    .join('\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}
async function copy() {
  if (!letter.value) return
  try {
    await navigator.clipboard.writeText(plainText(letter.value))
    copied.value = 'Copied to the clipboard.'
  } catch {
    copied.value = 'Copy was blocked. Select the text in the preview instead.'
  }
}
// Same approach as the tailored resume: only the print copy shows, with no browser headers.
let finishPrint: (() => void) | null = null
function printLetter() {
  if (!letter.value || finishPrint) return
  const title = document.title
  const page = document.createElement('style')
  page.textContent = '@page { margin: 0; }'
  document.head.append(page)
  document.documentElement.classList.add('printing-letter')
  document.title = [letter.value.name, 'Cover Letter'].filter(Boolean).join(' ')
  finishPrint = () => {
    page.remove()
    document.documentElement.classList.remove('printing-letter')
    document.title = title
    window.removeEventListener('afterprint', finishPrint!)
    finishPrint = null
  }
  window.addEventListener('afterprint', finishPrint)
  window.print()
}
onBeforeUnmount(() => finishPrint?.())
const downloadMenu = ref<HTMLDetailsElement | null>(null)
// The server builds the Word file from the letter it saved with this job. Fetched rather than
// linked so a failed request shows its error instead of saving the error JSON as the file.
async function downloadDocx() {
  downloadMenu.value?.removeAttribute('open')
  error.value = ''
  try {
    const response = await fetch(
      `/api/searches/${props.runId}/cover-letter.docx?key=${encodeURIComponent(jobKey(props.job))}`,
    )
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new Error(data.detail || `Download failed (${response.status}). Please retry.`)
    }
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await response.blob())
    link.download = `${[letter.value?.name, 'Cover Letter'].filter(Boolean).join(' ')}.docx`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (cause) {
    error.value = `Word download failed: ${(cause as Error).message}`
  }
}
</script>

<template>
  <section class="panel" aria-labelledby="letter-heading">
    <div class="flex flex-wrap items-start justify-between gap-4 print:hidden">
      <div class="min-w-0 max-w-prose">
        <p class="eyebrow">For this job</p>
        <h2 id="letter-heading" class="mt-2 text-2xl font-bold">Cover letter</h2>
        <p class="mt-2 text-sm text-slate-600 dark:text-slate-300">
          One page, written by Claude from your resume and this posting: why
          {{ job.company || 'this company' }}, why you, and a request for an interview. It never
          adds experience or company facts that are not there.
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <button
          type="button"
          :class="letter ? 'btn-secondary' : 'btn-primary'"
          :disabled="busy"
          :aria-busy="busy"
          @click="generate"
        >
          <span
            v-if="busy"
            aria-hidden="true"
            class="mr-2 inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent motion-reduce:animate-none"
          />
          {{ busy ? 'Writing…' : letter ? 'Regenerate' : 'Generate cover letter' }}
        </button>
        <template v-if="letter">
          <details
            ref="downloadMenu"
            class="relative"
            @keydown.esc="downloadMenu?.removeAttribute('open')"
          >
            <summary
              class="btn-primary cursor-pointer list-none [&::-webkit-details-marker]:hidden"
              :class="{ 'pointer-events-none opacity-50': busy }"
              :aria-disabled="busy"
              @click="busy && $event.preventDefault()"
            >
              Download
              <ChevronDownIcon class="ml-1 inline h-4 w-4" aria-hidden="true" />
            </summary>
            <div
              class="absolute right-0 z-20 mt-2 w-44 rounded-xl border border-slate-200 bg-white p-1 text-sm shadow-xl dark:border-slate-600 dark:bg-slate-900"
            >
              <button
                type="button"
                class="download-option"
                @click="(downloadMenu?.removeAttribute('open'), printLetter())"
              >
                PDF
              </button>
              <button type="button" class="download-option" @click="downloadDocx">
                Word (.docx)
              </button>
            </div>
          </details>
          <button type="button" class="btn-secondary" :disabled="busy" @click="copy">
            Copy text
          </button>
        </template>
      </div>
    </div>
    <p
      v-if="busy"
      role="status"
      class="mt-4 text-sm text-slate-600 dark:text-slate-300 print:hidden"
    >
      Writing your cover letter with Claude. This can take up to a minute.
    </p>
    <p
      v-if="error"
      role="alert"
      class="mt-4 rounded-xl bg-rose-50 p-4 text-sm text-rose-900 dark:bg-rose-950 dark:text-rose-200 print:hidden"
    >
      {{ error }}
    </p>
    <p v-if="copied" role="status" class="mt-4 text-sm print:hidden">{{ copied }}</p>
    <p
      v-if="!letter && !busy"
      class="mt-6 rounded-xl border border-dashed border-slate-300 p-5 text-sm dark:border-slate-700 print:hidden"
    >
      No cover letter yet. Generate one to see it here; it is saved with this job.
    </p>
    <template v-if="letter">
      <section
        v-if="letter.unverified?.length"
        class="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200 print:hidden"
      >
        <h3 class="font-semibold">Check before sending</h3>
        <p class="mt-1">
          These name a figure found in neither your resume, the posting nor the company research.
          Remove them unless they are true.
        </p>
        <ul class="mt-2 list-disc space-y-1 pl-5">
          <li v-for="line in letter.unverified" :key="line">{{ line }}</li>
        </ul>
      </section>
      <section
        v-if="letter.sources?.length"
        class="mt-6 rounded-xl border border-slate-200 p-4 text-sm dark:border-slate-700 print:hidden"
      >
        <h3 class="font-semibold">Company research sources</h3>
        <p class="mt-1">
          Facts about the company came from these pages. Check them before sending.
        </p>
        <ul class="mt-2 list-disc space-y-1 pl-5">
          <li v-for="url in letter.sources" :key="url">
            <a :href="url" target="_blank" rel="noopener noreferrer" class="break-all underline">{{
              url
            }}</a>
          </li>
        </ul>
      </section>
      <!-- White paper in both themes; the print copy below is what the PDF contains. -->
      <div
        aria-label="Cover letter preview"
        class="mx-auto mt-6 max-w-[50rem] rounded-xl border border-slate-200 px-6 py-8 shadow-sm sm:px-12 sm:py-10 dark:border-slate-700"
      >
        <LetterSheet :letter="letter" :dated="dated" />
      </div>
      <Teleport to="body">
        <div class="letter-print-root">
          <LetterSheet :letter="letter" :dated="dated" />
        </div>
      </Teleport>
      <p class="mt-3 text-xs text-slate-600 dark:text-slate-300 print:hidden">
        Generated {{ new Date((letter.generated_at || 0) * 1000).toLocaleString() }} with
        {{ letter.model || 'Claude' }}. Read it through before you send it.
      </p>
    </template>
  </section>
</template>

<!-- Arial 10.5-11pt on white paper, as the guide recommends; printing shows only the copy. -->
<style>
.letter-sheet {
  background: #fff;
  color: #111;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 0.95rem;
  line-height: 1.55;
}
.letter-print-root {
  display: none;
}
.download-option {
  display: block;
  width: 100%;
  border-radius: 0.5rem;
  padding: 0.5rem 0.75rem;
  text-align: left;
}
.download-option:hover,
.download-option:focus-visible {
  background: #f1f5f9;
}
.dark .download-option:hover,
.dark .download-option:focus-visible {
  background: #1e293b;
}
@media print {
  html.printing-letter body > :not(.letter-print-root) {
    display: none !important;
  }
  html.printing-letter .letter-print-root {
    display: block;
  }
  html.printing-letter .letter-print-root .letter-sheet {
    padding: 18mm 20mm;
    font-size: 10.5pt;
    print-color-adjust: exact;
    -webkit-print-color-adjust: exact;
  }
}
</style>
