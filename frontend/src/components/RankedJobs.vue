<!-- A playground ranking: metrics from the user's relevance marks, then the ranked jobs with
mark buttons. Post-Retrieval rows also show their movement and the scores behind it. -->
<script setup lang="ts">
import { computed } from 'vue'
import type { components } from '../types/api'
import { jobKey, retrievalMetrics, type RelevanceMarks } from '../utils/retrievalMetrics'
import PostScoreBreakdown from './PostScoreBreakdown.vue'

type Ranked = components['schemas']['RankedJob'] | components['schemas']['PostRankedJob']
const props = defineProps<{
  title: string
  ranked: Ranked[]
  total: number
  pool: string[]
  marks: RelevanceMarks
  // Post-Retrieval only: what each row's breakdown compares against.
  candidate?: InstanceType<typeof PostScoreBreakdown>['$props']['candidate']
}>()
defineEmits<{ mark: [key: string, relevant: boolean] }>()
const metrics = computed(() => retrievalMetrics(props.ranked.map(jobKey), props.pool, props.marks))
const percent = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`)
const post = (job: Ranked) => ('final_score' in job ? job : null)
function movement(job: Ranked) {
  const row = post(job)
  if (!row) return ''
  if (!row.rank_delta) return 'same rank'
  return row.rank_delta > 0
    ? `▲ up ${row.rank_delta} from #${row.retrieval_rank}`
    : `▼ down ${-row.rank_delta} from #${row.retrieval_rank}`
}
</script>

<template>
  <section class="panel space-y-3" aria-labelledby="metrics-title">
    <h3 id="metrics-title" class="text-lg font-semibold">Metrics from your marks</h3>
    <dl class="grid grid-cols-2 gap-3 sm:grid-cols-5">
      <div v-for="cut in metrics.recall" :key="cut.k">
        <dt class="text-sm text-slate-600 dark:text-slate-300">Recall@{{ cut.k }}</dt>
        <dd class="text-xl font-semibold tabular-nums">{{ percent(cut.value) }}</dd>
      </div>
      <div>
        <dt class="text-sm text-slate-600 dark:text-slate-300">Context precision</dt>
        <dd class="text-xl font-semibold tabular-nums">{{ percent(metrics.contextPrecision) }}</dd>
      </div>
      <div>
        <dt class="text-sm text-slate-600 dark:text-slate-300">Context relevance</dt>
        <dd class="text-xl font-semibold tabular-nums">{{ percent(metrics.contextRelevance) }}</dd>
      </div>
    </dl>
    <details class="text-sm text-slate-600 dark:text-slate-300">
      <summary class="cursor-pointer font-semibold text-indigo-700 dark:text-indigo-300">
        How these are counted
      </summary>
      <p class="mt-2">
        {{ metrics.markedInShortlist }} of {{ ranked.length }} listed jobs are marked;
        {{ metrics.relevantInPool }} relevant of {{ metrics.markedInPool }} marked in the pool of
        {{ pool.length }}. Unmarked jobs are unknown, not misses. Recall@k: relevant jobs in the top
        k ÷ relevant jobs marked in the pool. Context precision: whether relevant jobs sit near the
        top. Context relevance: share of marked listed jobs that are relevant. Marks are kept in
        this browser and shared by Retrieval and Post-Retrieval.
      </p>
    </details>
  </section>
  <section aria-labelledby="ranked-title" class="space-y-3">
    <h3 id="ranked-title" class="text-lg font-semibold">
      {{ title }}: {{ ranked.length }} of {{ total }} jobs
    </h3>
    <ol class="space-y-2">
      <li
        v-for="job in ranked"
        :key="job.rank"
        class="flex gap-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-950"
      >
        <span class="w-8 shrink-0 text-right font-semibold">{{ job.rank }}</span>
        <div class="min-w-0 flex-1">
          <a
            v-if="job.url"
            :href="job.url"
            target="_blank"
            rel="noopener"
            class="font-semibold text-indigo-700 underline dark:text-indigo-300"
            >{{ job.title }}</a
          >
          <p v-else class="font-semibold">{{ job.title }}</p>
          <p class="text-sm">{{ job.company }} · {{ job.location }}</p>
          <div class="mt-2 flex flex-wrap gap-2">
            <span class="chip capitalize">{{ job.board }}</span>
            <span v-if="movement(job)" class="chip">{{ movement(job) }}</span>
          </div>
          <PostScoreBreakdown v-if="post(job) && candidate" :job="post(job)!" :candidate="candidate" />
          <p v-else class="mt-2 text-xs text-slate-600 tabular-nums dark:text-slate-300">
            Retrieval score {{ job.score.toFixed(4) }}
          </p>
          <div class="mt-3 flex flex-wrap gap-2" role="group" :aria-label="`Mark ${job.title}`">
            <button
              type="button"
              class="btn-secondary"
              :class="{ 'ring-2 ring-emerald-600': marks[jobKey(job)] === true }"
              :aria-pressed="marks[jobKey(job)] === true"
              @click="$emit('mark', jobKey(job), true)"
            >
              Relevant
            </button>
            <button
              type="button"
              class="btn-secondary"
              :class="{ 'ring-2 ring-rose-600': marks[jobKey(job)] === false }"
              :aria-pressed="marks[jobKey(job)] === false"
              @click="$emit('mark', jobKey(job), false)"
            >
              Not relevant
            </button>
          </div>
        </div>
      </li>
    </ol>
  </section>
</template>
