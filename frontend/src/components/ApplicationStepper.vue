<!-- Map backend progress to navigable stages while disabling unavailable transitions. -->
<script setup lang="ts">
import { computed } from 'vue'
import { CheckIcon } from '@heroicons/vue/24/outline'
import type { Run } from '../types/domain'

const props = defineProps<{
  run?: Run | null
  loading?: boolean
  editing?: boolean
  navigableSteps?: number[]
}>()
const emit = defineEmits<{ navigate: [step: number] }>()
const steps = [
  { title: 'Upload resume', detail: 'Turn your PDF into a career profile.' },
  { title: 'Review your profile', detail: 'Confirm your experience, roles and locations.' },
  { title: 'Find opportunities', detail: 'Collect openings, match skills and evaluate fit.' },
  { title: 'Explore results', detail: 'Review your matches and export your shortlist.' },
]
const currentStep = computed(() => {
  if (props.editing) return 1
  if (!props.run) return 0
  if (props.run.status === 'complete') return 3
  if (props.run.status === 'awaiting_search') return 1
  if (props.run.phase >= 2) return 2
  return 0
})
// Derive each stage’s completed, active, or upcoming appearance.
function state(index: number) {
  if (index < currentStep.value || (props.run?.status === 'complete' && !props.editing))
    return 'done'
  if (index > currentStep.value) return 'pending'
  if (props.run?.status === 'error' && !props.editing) return 'failed'
  if (props.run?.status === 'cancelled' && !props.editing) return 'paused'
  return 'active'
}
const progressPercent = computed(() => {
  const run = props.run
  // A retry reports its own counters; the search-wide ones are already near 100%.
  const [done, total] = run?.retry_total
    ? [run.retry_done, run.retry_total]
    : [run?.evaluated_jobs, run?.evaluation_total]
  if (run?.phase !== 4 || !total) return undefined
  return Math.min(100, Math.max(0, Math.round((100 * (done || 0)) / total)))
})
// Tailwind classes for each stage state: progress bar, marker and status text.
const tone = {
  done: {
    bar: 'bg-indigo-600 dark:bg-indigo-400',
    marker:
      'border-indigo-600 bg-indigo-600 text-white dark:border-indigo-400 dark:bg-indigo-400 dark:text-slate-950',
    status: 'text-indigo-700 dark:text-indigo-300',
  },
  active: {
    bar: 'bg-indigo-300 dark:bg-indigo-700',
    marker:
      'border-indigo-600 bg-indigo-50 text-indigo-700 ring-4 ring-indigo-100 dark:border-indigo-400 dark:bg-indigo-950 dark:text-indigo-200 dark:ring-indigo-950',
    status: 'text-indigo-700 dark:text-indigo-300',
  },
  pending: {
    bar: 'bg-slate-200 dark:bg-slate-700',
    marker:
      'border-slate-300 bg-white text-slate-600 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-300',
    status: 'text-slate-600 dark:text-slate-300',
  },
  failed: {
    bar: 'bg-rose-500 dark:bg-rose-400',
    marker:
      'border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-300',
    status: 'text-rose-700 dark:text-rose-300',
  },
  paused: {
    bar: 'bg-amber-400 dark:bg-amber-500',
    marker:
      'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200',
    status: 'text-amber-900 dark:text-amber-200',
  },
}
const labels = {
  done: 'Complete',
  pending: 'Up next',
  active: 'Current stage',
  failed: 'Needs attention',
  paused: 'Paused',
}
</script>

<!-- Render the accessible interface from the state and handlers above. -->
<template>
  <section aria-label="Application timeline" class="panel mb-6">
    <p class="eyebrow">Your journey</p>
    <h2 class="mt-1 text-base font-bold text-slate-900 dark:text-slate-100">
      From resume to opportunity
    </h2>
    <ol class="mt-4 grid list-none gap-4 p-0 sm:grid-cols-2 lg:grid-cols-4">
      <li
        v-for="(step, index) in steps"
        :key="step.title"
        class="flex min-w-0 flex-col gap-3"
        :aria-current="index === currentStep && run?.status !== 'complete' ? 'step' : undefined"
      >
        <span class="h-1.5 rounded-full" :class="tone[state(index)].bar" aria-hidden="true" />
        <div class="flex items-start gap-3">
          <span
            class="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border font-mono text-xs font-bold"
            :class="tone[state(index)].marker"
            aria-hidden="true"
          >
            <CheckIcon v-if="state(index) === 'done'" class="h-4 w-4" /><span v-else
              >0{{ index + 1 }}</span
            >
          </span>
          <div class="min-w-0">
            <h3 class="text-sm font-bold text-slate-900 dark:text-slate-100">
              <button
                v-if="navigableSteps?.includes(index)"
                type="button"
                class="cursor-pointer rounded text-left underline underline-offset-4 hover:text-indigo-700 dark:hover:text-indigo-300"
                :aria-current="index === currentStep ? 'step' : undefined"
                @click="emit('navigate', index)"
              >
                {{ step.title }}</button
              ><template v-else>{{ step.title }}</template>
            </h3>
            <span
              class="mt-0.5 inline-flex items-center gap-1.5 text-xs font-semibold"
              :class="tone[state(index)].status"
              ><span
                v-if="loading && state(index) === 'active'"
                aria-hidden="true"
                class="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent motion-reduce:animate-none"
              />{{ labels[state(index)] }}</span
            >
            <p class="mt-1 text-xs leading-5 text-slate-600 dark:text-slate-300">
              {{ step.detail }}
            </p>
          </div>
        </div>
      </li>
    </ol>
    <div
      v-if="run"
      class="mt-5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 dark:border-slate-800 dark:bg-slate-950"
    >
      <div
        v-if="run.status === 'running'"
        role="progressbar"
        :aria-label="run.phase === 4 ? 'Job evaluation progress' : 'Job search progress'"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="progressPercent"
        :aria-valuetext="run.message || 'Working…'"
        class="mb-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
      >
        <div
          class="h-full rounded-full bg-indigo-600 dark:bg-indigo-400"
          :class="
            progressPercent === undefined
              ? 'progress-indeterminate'
              : 'transition-[width] motion-reduce:transition-none'
          "
          :style="{ width: progressPercent === undefined ? '35%' : `${progressPercent}%` }"
        />
      </div>
      <p aria-live="polite" class="text-sm text-slate-700 dark:text-slate-200">
        {{ run.message
        }}<span v-if="run.phase === 4 && run.retry_total">
          · {{ run.retry_done || 0 }} of {{ run.retry_total }} assessments retried</span
        ><span v-else-if="run.phase === 4">
          · {{ run.evaluated_jobs || 0 }} of {{ run.evaluation_total || 0 }} evaluated</span
        ><span v-else-if="run.phase === 2"> · {{ run.jobs_found || 0 }} postings found</span
        ><span v-else-if="run.phase === 3">
          · {{ run.jobs_screened || 0 }} candidates for matching</span
        >
      </p>
      <p
        v-if="run.status === 'awaiting_search'"
        class="mt-2 text-sm font-semibold text-indigo-700 dark:text-indigo-300"
      >
        Profile review — confirm your details before scraping starts.
      </p>
    </div>
  </section>
</template>
