<!-- Present a job summary, recorded dates, assessment details, and application link. -->
<script setup lang="ts">
import DateAdded from './DateAdded.vue'
import { RouterLink } from 'vue-router'
import { jobKey } from '../stores/jobs'
import { computed, useId } from 'vue'
import { groupRequirements } from '../utils/requirementGroups'
import { fitChipClass, fitLabel } from '../utils/fitCategory'
import type { Job } from '../types/domain'
import JobActions from './JobActions.vue'
import CompanyLogo from './CompanyLogo.vue'
import { CalendarIcon, MapPinIcon } from '@heroicons/vue/24/outline'
const props = defineProps<{ job: Job; runId?: string; expanded?: boolean }>()
const titleId = useId()
const requirementGroups = computed(() => groupRequirements(props.job.candidate_requirements || []))
const verdict = computed(() => fitLabel(props.job.fit_category))
// Only HTTP(S) application links are actionable; absent metadata uses explicit fallbacks.
const url = computed(() => {
  try {
    const value = new URL(props.job.apply_url || '')
    return ['http:', 'https:'].includes(value.protocol) ? value.href : ''
  } catch {
    return ''
  }
})
const location = computed(() => {
  const value = props.job.location?.trim()
  return !value || value.toLowerCase() === 'none' ? 'Worldwide' : value
})
const posted = computed(() => {
  if (!props.job.posted_at) return 'Posting date unavailable'
  const date = new Date(props.job.posted_at)
  if (Number.isNaN(date.getTime())) return 'Posting date unavailable'
  return `Posted on ${date.toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })}`
})
</script>
<!-- Render the accessible interface from the state and handlers above. -->
<template>
  <article
    :aria-labelledby="titleId"
    class="job-card flex min-w-0 flex-col rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 shadow-sm transition-colors duration-150 hover:border-indigo-300 dark:hover:border-indigo-700 focus-within:ring-2 focus-within:ring-indigo-400 sm:p-6"
  >
    <div class="flex items-start gap-3">
      <CompanyLogo :company="job.company" :src="job.company_logo" />
      <div class="min-w-0 flex-1">
        <h3 :id="titleId" class="break-words text-lg font-semibold leading-6">
          <RouterLink
            v-if="runId"
            :to="{ path: `/run/${runId}/job`, query: { job: jobKey(job) } }"
            class="text-slate-900 underline-offset-4 hover:text-indigo-700 hover:underline dark:text-slate-100 dark:hover:text-indigo-300"
            >{{ job.title }}</RouterLink
          ><template v-else>{{ job.title }}</template>
        </h3>
        <p class="mt-0.5 text-sm font-medium text-slate-700 dark:text-slate-200">
          {{ job.company || 'Company unavailable' }}
        </p>
      </div>
      <JobActions :job="job" />
    </div>
    <div class="mt-4 flex flex-wrap items-center gap-2">
      <span
        class="rounded-full px-3 py-1 text-sm font-semibold"
        :class="fitChipClass(job.fit_category)"
        ><template v-if="job.score != null"
          >{{ Object.keys(job.model_evaluations || {}).length ? 'Average ' : '' }}{{ job.score }}/10
          · </template
        >{{ verdict }}</span
      ><span
        title="The original posting has not been checked for current availability."
        class="text-xs text-slate-600 dark:text-slate-300"
        >Not verified</span
      >
    </div>
    <ul class="mt-4 space-y-1.5 text-sm text-slate-600 dark:text-slate-300">
      <li class="flex items-start gap-2">
        <MapPinIcon class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span
          >{{ location }} ·
          {{
            !job.work_type || job.work_type === 'unknown'
              ? 'Work arrangement not specified'
              : job.work_type
          }}</span
        >
      </li>
      <li class="flex flex-wrap items-center gap-x-2 gap-y-1">
        <CalendarIcon class="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{{ posted }}</span>
        <span
          class="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs text-slate-700 dark:text-slate-200"
          >{{ job.source || 'Unknown source' }}</span
        >
      </li>
      <li class="pl-6 text-xs">Date added: <DateAdded :value="job.added_at" /></li>
    </ul>
    <details
      :open="expanded"
      class="mt-5 rounded-xl border border-slate-200 px-4 text-sm dark:border-slate-800"
    >
      <summary
        :aria-label="`Assessment details for ${job.title} at ${job.company}`"
        class="cursor-pointer py-3 font-semibold text-indigo-700 dark:text-indigo-300"
      >
        Assessment details
      </summary>
      <div class="space-y-5 pb-4 leading-6">
        <section>
          <h4 class="font-semibold">Match rationale</h4>
          <p class="mt-1 whitespace-pre-line text-slate-700 dark:text-slate-200">
            {{ job.rationale || 'Rationale unavailable.' }}
          </p>
          <p v-if="job.assessment_summary" class="mt-2 text-sm text-slate-600 dark:text-slate-300">
            {{ job.assessment_summary }}
          </p>
          <p v-if="job.mismatch_reason" class="mt-2 text-amber-900 dark:text-amber-300">
            {{ job.mismatch_reason }}
          </p>
        </section>
        <p
          v-if="job.description_available === false"
          class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-300"
        >
          The source did not return a job description. Company details, requirements and skills gaps
          cannot be reliably assessed. Run a new search to retry description capture.
        </p>
        <section>
          <h4 class="font-semibold">About the company</h4>
          <p class="mt-1 text-slate-700 dark:text-slate-200">
            {{ job.about_company || 'Company information is unavailable for this assessment.' }}
          </p>
        </section>
        <section>
          <h4 class="font-semibold">What the company needs from the candidate</h4>
          <div v-if="requirementGroups.length" class="mt-3 space-y-3">
            <div
              v-for="group in requirementGroups"
              :key="group.title"
              class="rounded-lg border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950"
            >
              <h5 class="mb-3 text-sm font-semibold text-indigo-700 dark:text-indigo-300">
                {{ group.title }}
              </h5>
              <ul
                class="list-disc space-y-3 pl-4 text-sm leading-6 text-slate-700 dark:text-slate-200"
              >
                <li v-for="item in group.items" :key="item" class="pl-1">{{ item }}</li>
              </ul>
            </div>
          </div>
          <p v-else class="mt-1 text-slate-700 dark:text-slate-200">
            Candidate requirements are unavailable for this assessment.
          </p>
        </section>
        <section v-if="job.salary">
          <h4 class="font-semibold">Salary</h4>
          <p class="mt-1 text-slate-700 dark:text-slate-200">{{ job.salary }}</p>
        </section>
        <section>
          <h4 class="font-semibold">Missing skills</h4>
          <div v-if="job.missing_skills?.length" class="mt-2 flex flex-wrap gap-2">
            <span
              v-for="skill in job.missing_skills"
              :key="skill"
              class="rounded-lg bg-amber-50 dark:bg-amber-950 px-2 py-1 text-xs text-amber-900 dark:text-amber-300"
              >{{ skill }}</span
            >
          </div>
          <p v-else class="mt-1 text-slate-600 dark:text-slate-300">
            {{
              job.description_available === false || !job.candidate_requirements?.length
                ? 'Missing skills could not be assessed because job requirements are unavailable.'
                : 'No specific missing skills were identified from the available requirements. This does not confirm that every requirement is met.'
            }}
          </p>
        </section>
      </div>
    </details>
    <div class="mt-auto pt-5">
      <a
        v-if="url"
        :href="url"
        target="_blank"
        rel="noopener noreferrer"
        class="btn-primary w-full"
        :aria-label="`View application for ${job.title} at ${job.company} (opens in a new tab)`"
        >View application</a
      >
      <p v-else class="text-sm text-slate-600 dark:text-slate-300">Application link unavailable</p>
    </div>
  </article>
</template>

<!-- Component presentation and interaction styling. -->
<style scoped>
.job-card button,
.job-card a.btn-primary {
  min-height: 2.75rem;
}
summary:focus-visible {
  outline: 3px solid #818cf8;
  outline-offset: 4px;
  border-radius: 0.5rem;
}
</style>
