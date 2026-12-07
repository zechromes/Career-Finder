<!-- Playground: run each pipeline stage on its own and inspect its output. Nothing is saved on
the server; retrieval relevance marks and generation verdicts stay in this browser only. -->
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../stores/pipeline'
import type { components } from '../types/api'
import ChipInput from '../components/ChipInput.vue'
import JsonBlock from '../components/JsonBlock.vue'
import LocationInput from '../components/LocationInput.vue'
import UploadCheck from '../components/UploadCheck.vue'
import Tabs from '../components/Tabs.vue'
import LatencyPanel from '../components/LatencyPanel.vue'
import RankedJobs from '../components/RankedJobs.vue'
import { displayTimelineEntry } from '../utils/profileTimeline'
import { jobKey, type RelevanceMarks } from '../utils/retrievalMetrics'
import { fitChipClass, fitLabel } from '../utils/fitCategory'
type S = components['schemas']
const route = useRoute()
const router = useRouter()
// One tab per stage, in pipeline order, kept in the URL so a stage can be linked directly.
const stages = [
  { value: 'upload', label: '1. Upload' },
  { value: 'ingestion', label: '2. Ingestion' },
  { value: 'pre-retrieval', label: '3. Pre-Retrieval' },
  { value: 'retrieval', label: '4. Retrieval' },
  { value: 'post-retrieval', label: '5. Post-Retrieval' },
  { value: 'generation', label: '6. Generation' },
]
const stage = computed(() =>
  stages.some((item) => item.value === route.query.stage) ? String(route.query.stage) : 'upload',
)
function setStage(value: string) {
  void router.replace({ query: { stage: value } })
}
// The action in flight ('' when idle); one at a time, and tabs lock while it runs.
const running = ref('')
const busy = computed(() => running.value !== '')
const error = ref('')

const file = ref<File | null>(null)
const uploaded = ref<S['UploadPlayground'] | null>(null)
const uploadViews = computed(() => [
  { value: 'profile', label: 'Extracted profile' },
  { value: 'text', label: 'Resume text' },
  { value: 'json', label: 'JSON' },
])
const uploadView = ref('profile')
// Empty uses the configured upload model; a lighter one can be compared on the same resume.
const uploadModel = ref('')
const uploadPipeline = ref<'fast' | 'structured'>('structured')
// Models to compare: claude-* uses the Anthropic key, ollama/<name> a local Ollama model,
// the rest OpenAI. Any model ID those can use may be typed instead.
const LIGHT_MODELS = [
  'gpt-4o-mini',
  'gpt-4.1-mini',
  'gpt-5-mini',
  'gpt-5.4-mini',
  'gpt-5.4-nano',
  'claude-haiku-5-5',
  'claude-sonnet-5-5',
  'ollama/qwen2.5',
]
const modelSuggestions = ref(LIGHT_MODELS)
api<S['ModelOption'][]>('/api/models/resume')
  .then((options) => {
    modelSuggestions.value = [
      ...new Set([...options.map((option) => option.model_id), ...LIGHT_MODELS]),
    ]
  })
  .catch(() => {
    // Suggestions only; any model ID can still be typed.
  })
async function runUpload() {
  if (!file.value) return
  running.value = 'upload'
  error.value = ''
  const previousRoles = uploaded.value?.profile.preferred_domains || []
  uploaded.value = null
  try {
    const body = new FormData()
    body.append('resume', file.value)
    if (uploadModel.value.trim()) body.append('model', uploadModel.value.trim())
    body.append('pipeline', uploadPipeline.value)
    const result: S['UploadPlayground'] = await api('/api/playground/upload', {
      method: 'POST',
      body,
    })
    uploaded.value = result
    // Prefill Ingestion's roles with the suggestions unless the user typed their own.
    const current = search.value.queries
    if (!current.length || current.join('\n') === previousRoles.join('\n')) {
      search.value.queries = [...(result.profile.preferred_domains || [])]
    }
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}
function seconds(value: number | null) {
  return value === null ? '—' : `${value.toFixed(1)} s`
}

const search = ref({
  queries: [] as string[],
  locations: [] as string[],
  platforms: ['linkedin'] as S['Preferences']['platforms'],
  posted_days_old: 7 as S['Preferences']['posted_days_old'],
  work_type: 'any' as S['Preferences']['work_type'],
})
const collected = ref<S['IngestionPlayground'] | null>(null)
// Readable names for the collection step that dropped a job.
const stageNames: Record<string, string> = {
  filter: 'Filtered out',
  deduplicate: 'Duplicate',
  description: 'No description',
  budget: 'Collection limit',
}
const summary = computed(() => {
  const result = collected.value
  if (!result) return null
  const total = (rows: { count: number }[]) => rows.reduce((sum, row) => sum + row.count, 0)
  const boards = [
    ...new Set([
      ...Object.keys(result.collected),
      ...result.jobs.map((job) => job.board),
      ...result.counts.map((row) => row.board),
    ]),
  ]
  const reasons = new Map<
    string,
    { stage: string; reason: string; count: number; boards: string[] }
  >()
  for (const row of result.counts) {
    const key = `${row.stage}|${row.reason}`
    const entry = reasons.get(key) || { stage: row.stage, reason: row.reason, count: 0, boards: [] }
    entry.count += row.count
    entry.boards.push(`${row.board} ${row.count}`)
    reasons.set(key, entry)
  }
  return {
    collected: Object.values(result.collected).reduce((sum, count) => sum + count, 0),
    kept: result.jobs.length,
    dropped: total(result.counts),
    boards: boards.map((board) => ({
      board,
      collected: result.collected[board] || 0,
      kept: result.jobs.filter((job) => job.board === board).length,
      dropped: total(result.counts.filter((row) => row.board === board)),
    })),
    reasons: [...reasons.values()].sort((a, b) => b.count - a.count),
  }
})
// Search and board filter over the kept and dropped job lists.
const jobSearch = ref('')
const jobBoard = ref('')
function jobShown(job: { title: string; company: string; location: string; board: string }) {
  const words = jobSearch.value.trim().toLowerCase()
  const text = `${job.title} ${job.company} ${job.location}`.toLowerCase()
  return (!jobBoard.value || job.board === jobBoard.value) && (!words || text.includes(words))
}
// Records line up with jobs by index, so pair them before filtering.
const keptJobs = computed(() =>
  (collected.value?.jobs || [])
    .map((job, index) => ({ job, record: collected.value!.records[index] }))
    .filter(({ job }) => jobShown(job)),
)
const droppedShown = computed(() => (collected.value?.dropped || []).filter(jobShown))
const droppedByReason = computed(() => {
  const groups = new Map<string, S['DroppedJob'][]>()
  for (const job of droppedShown.value) {
    const label = `${stageNames[job.stage] || job.stage}: ${job.reason}`
    groups.set(label, [...(groups.get(label) || []), job])
  }
  return [...groups].map(([label, jobs]) => ({ label, jobs }))
})
function postedOn(value: string) {
  const date = new Date(value)
  return value && !Number.isNaN(date.getTime()) ? date.toLocaleDateString() : ''
}
// Live status of the collection in flight, polled once a second while its POST runs.
const ingestionProgress = ref<S['IngestionProgress'] | null>(null)
const ingestionSeconds = ref(0)
let progressTimer: ReturnType<typeof setInterval> | undefined
onBeforeUnmount(() => clearInterval(progressTimer))
async function runIngestion() {
  running.value = 'ingestion'
  error.value = ''
  collected.value = null
  ingestionProgress.value = null
  ingestionSeconds.value = 0
  const started = Date.now()
  progressTimer = setInterval(async () => {
    ingestionSeconds.value = Math.round((Date.now() - started) / 1000)
    try {
      const progress = await api<S['IngestionProgress']>('/api/playground/ingestion/progress')
      if (running.value === 'ingestion') ingestionProgress.value = progress
    } catch {
      /* the next poll retries; the final response is what counts */
    }
  }, 1000)
  try {
    collected.value = await api('/api/playground/ingestion', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(search.value),
    })
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    clearInterval(progressTimer)
    running.value = ''
  }
}

// Pre-Retrieval has two independent parts: the hard pre-filter and search queries.
const preViews = [
  { value: 'filter', label: 'A. Hard pre-filter' },
  { value: 'queries', label: 'B. Search queries' },
]
const preView = ref('filter')
const preFilterError = ref('')
// Hard pre-filter: location, work arrangement and freshness, normalized with the ingestion
// rules, become a Chroma `where` that Retrieval's dense and BM25 search apply. Metrics still
// count the whole collected pool, so a relevant job the filter drops shows as a miss.
const preFiltered = ref<S['PreFilterPlayground'] | null>(null)
const preFilterDropped = computed(() =>
  (preFiltered.value?.results || []).filter((result) => !result.kept),
)
watch([collected, () => uploaded.value?.profile, () => JSON.stringify(search.value)], () => {
  preFiltered.value = null
})
async function runPreFilter() {
  if (!collected.value?.jobs.length) return
  running.value = 'filter'
  preFilterError.value = ''
  try {
    preFiltered.value = await api('/api/playground/pre-filter', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: uploaded.value?.profile ?? null,
        locations: search.value.locations,
        work_type: search.value.work_type,
        posted_days_old: search.value.posted_days_old,
        records: collected.value.records.map((record) => record.metadata),
      }),
    })
  } catch (cause) {
    preFilterError.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}
// Search queries: one query-architect call over the Upload profile and Ingestion target roles.
// Generated queries; Retrieval searches exactly these, so it never rebuilds them.
const generated = ref<S['QueryPlayground'] | null>(null)
const retrievalRoles = computed(() =>
  search.value.queries.length
    ? search.value.queries
    : uploaded.value?.profile.preferred_domains || [],
)
// What each query is searched with, read from its marker.
function queryKind(text: string) {
  if (text.startsWith('Job ad: ')) return 'HyDE ad · meaning'
  if (text.startsWith('Keywords: ')) return 'Keyword stack · BM25'
  return 'Skill group · meaning + BM25'
}
// Different roles or profile make the shown queries stale.
watch(
  () => [retrievalRoles.value.join('\n'), uploaded.value],
  () => {
    generated.value = null
  },
)
async function generateQueries() {
  if (!uploaded.value) return
  running.value = 'queries'
  error.value = ''
  generated.value = null
  try {
    generated.value = await api('/api/playground/queries', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile: uploaded.value.profile, queries: retrievalRoles.value }),
    })
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}

// Relevance marks per job, kept in this browser so another run reuses them.
const MARKS_KEY = 'playground-relevance-marks'
function loadMarks(): RelevanceMarks {
  try {
    return JSON.parse(localStorage.getItem(MARKS_KEY) || '{}')
  } catch {
    return {}
  }
}
const marks = ref<RelevanceMarks>(loadMarks())
// Choosing the current mark again clears it back to unknown.
function setMark(key: string, relevant: boolean) {
  const next = { ...marks.value }
  if (next[key] === relevant) delete next[key]
  else next[key] = relevant
  marks.value = next
  try {
    localStorage.setItem(MARKS_KEY, JSON.stringify(next))
  } catch {
    // Storage can be blocked; marks still work for this visit.
  }
}
const pool = computed(() => (collected.value?.jobs || []).map(jobKey))

// Retrieval is the plain hybrid search over every job; Post-Retrieval runs the six-step
// funnel on that list (no new search), so penalty and reranker changes show at once.
const retrieved = ref<S['RetrievalPlayground'] | null>(null)
const refined = ref<S['PostRetrievalPlayground'] | null>(null)
const post = ref({
  rerank: true,
  rerank_pool_size: 100 as S['PostRetrievalRequest']['rerank_pool_size'],
  seniority_penalty: true,
  years_rule: 'skill_score' as S['PostRetrievalRequest']['years_rule'],
  top_k: 15 as S['PostRetrievalRequest']['top_k'],
})
// New queries or a different job set make both rankings stale.
watch([generated, collected, preFiltered], () => {
  retrieved.value = null
})
watch(retrieved, () => {
  refined.value = null
})
async function runRetrieval() {
  if (!uploaded.value || !collected.value || !generated.value) return
  running.value = 'retrieval'
  error.value = ''
  retrieved.value = null
  try {
    retrieved.value = await api<S['RetrievalPlayground']>('/api/playground/retrieval', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: uploaded.value.profile,
        queries: retrievalRoles.value,
        jobs: collected.value.jobs,
        search_queries: generated.value.queries,
        where: preFiltered.value?.where ?? null,
      }),
    })
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}
// New controls make the shown shortlist stale.
watch(post, () => (refined.value = null), { deep: true })
async function runPostRetrieval() {
  // Career level and relevant years come from Pre-Retrieval, never re-derived here.
  if (!retrieved.value || !preFiltered.value) return
  running.value = 'post-retrieval'
  error.value = ''
  refined.value = null
  try {
    refined.value = await api<S['PostRetrievalPlayground']>('/api/playground/post-retrieval', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: uploaded.value!.profile,
        jobs: collected.value!.jobs,
        ranked: retrieved.value.ranked,
        career_level: preFiltered.value.user.target_seniority,
        relevant_years_experience: preFiltered.value.user.years_exp,
        ...post.value,
      }),
    })
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}

const postCandidate = computed(() => ({
  level: preFiltered.value?.user.target_seniority ?? 'unknown',
  years: preFiltered.value?.user.years_exp ?? null,
  rule: post.value.years_rule,
  penalty: post.value.seniority_penalty,
}))

// Generation: each chosen model assesses the shortlist; your verdicts score them.
type Provider = S['GenerationRequest']['providers'][number]
const modelChoices: { value: Provider; label: string }[] = [
  { value: 'gemini', label: 'Google Gemini' },
  { value: 'claude', label: 'Anthropic Claude' },
  { value: 'gpt', label: 'OpenAI GPT' },
  { value: 'ollama', label: 'Ollama (local)' },
]
const chosenModels = ref<Provider[]>(modelChoices.map((choice) => choice.value))
const assessed = ref<S['GenerationPlayground'] | null>(null)
watch([refined, chosenModels], () => (assessed.value = null), { deep: true })
type Verdict = 'strong_match' | 'review' | 'not_suitable'
const VERDICTS_KEY = 'playground-generation-verdicts'
function loadVerdicts(): Record<string, Verdict> {
  try {
    return JSON.parse(localStorage.getItem(VERDICTS_KEY) || '{}')
  } catch {
    return {}
  }
}
const verdicts = ref<Record<string, Verdict>>(loadVerdicts())
function setVerdict(key: string, value: string) {
  const next = { ...verdicts.value }
  if (value) next[key] = value as Verdict
  else delete next[key]
  verdicts.value = next
  try {
    localStorage.setItem(VERDICTS_KEY, JSON.stringify(next))
  } catch {
    // Storage can be blocked; verdicts still work for this visit.
  }
}
// Per model: how many of your labelled jobs it judged the same way. A failure counts as a miss.
const modelScores = computed(() => {
  const jobs = (assessed.value?.jobs || []).filter((job) => verdicts.value[jobKey(job)])
  return Object.fromEntries(
    (assessed.value?.models || []).map((model) => [
      model.provider,
      {
        agreed: jobs.filter(
          (job) => job.assessments[model.provider]?.fit_category === verdicts.value[jobKey(job)],
        ).length,
        labelled: jobs.length,
      },
    ]),
  )
})
async function runGeneration() {
  if (!refined.value || !chosenModels.value.length) return
  running.value = 'generation'
  error.value = ''
  assessed.value = null
  try {
    assessed.value = await api<S['GenerationPlayground']>('/api/playground/generation', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: uploaded.value!.profile,
        jobs: collected.value!.jobs,
        shortlist: refined.value.ranked,
        providers: chosenModels.value,
      }),
    })
  } catch (cause) {
    error.value = (cause as Error).message
  } finally {
    running.value = ''
  }
}
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-6">
    <header class="space-y-3">
      <h1 class="text-3xl font-bold">Pipeline playground</h1>
      <p>
        Run each stage of the matching pipeline on its own, in order, and see exactly what it
        produces. Each stage uses the results of the ones before it. Runs make live calls but are
        never saved and never touch your searches.
      </p>
    </header>
    <Tabs
      :tabs="stages"
      :model-value="stage"
      label="Pipeline stages"
      :disabled="busy"
      @update:model-value="setStage"
    />
    <p
      v-if="error"
      role="alert"
      class="rounded-lg bg-rose-50 p-4 text-rose-900 dark:bg-rose-950 dark:text-rose-200"
    >
      {{ error }}
    </p>

    <section v-if="stage === 'upload'" aria-labelledby="upload-title" class="space-y-4">
      <h2 id="upload-title" class="text-2xl font-semibold">1. Upload: reading a resume</h2>
      <p>
        Reads a PDF into a profile exactly as an upload does, then checks the profile against the
        resume's own text. Later stages use this profile.
      </p>
      <form class="panel flex flex-wrap items-end gap-3" @submit.prevent="runUpload">
        <label class="field-label"
          >Resume PDF
          <input
            type="file"
            accept="application/pdf,.pdf"
            class="field"
            @change="file = ($event.target as HTMLInputElement).files?.[0] || null"
        /></label>
        <label class="field-label"
          >Pipeline
          <select v-model="uploadPipeline" class="field" aria-describedby="upload-model-hint">
            <option value="structured">Structured: RAG schema</option>
            <option value="fast">Fast: sections in parallel</option>
          </select>
        </label>
        <label class="field-label"
          >{{ uploadPipeline === 'fast' ? 'Section model' : 'Model' }}
          <input
            v-model="uploadModel"
            list="upload-model-suggestions"
            class="field"
            placeholder="Configured model"
            autocomplete="off"
            spellcheck="false"
            aria-describedby="upload-model-hint"
          />
          <datalist id="upload-model-suggestions">
            <option v-for="model in modelSuggestions" :key="model" :value="model" />
          </datalist>
        </label>
        <button class="btn-primary" :disabled="busy || !file" :aria-busy="running === 'upload'">
          {{ running === 'upload' ? 'Reading…' : 'Run upload' }}
        </button>
        <p id="upload-model-hint" class="basis-full text-sm text-slate-600 dark:text-slate-300">
          <template v-if="uploadPipeline === 'fast'">
            Code splits the resume into sections; the light model reads each section in parallel,
            then adds skill groups, target roles and career level. Years come from the paid-job
            dates.
          </template>
          <template v-else>
            One call fills the schema in docs/prompts/Resume_extraction_structure.md (filters, retrieval,
            evaluation context); it is mapped onto the profile so later stages still run.
          </template>
          Leave the model empty for the configured one, or try another: claude-* models use your
          Anthropic key (Settings) and ollama/&lt;name&gt; models run locally in Ollama. Real
          uploads use the structured pipeline.
        </p>
      </form>
      <template v-if="uploaded">
        <p role="status" class="text-sm text-slate-600 dark:text-slate-300">
          Read by <span class="font-mono font-semibold">{{ uploaded.model }}</span> in
          {{ uploaded.latency.total_seconds.toFixed(1) }} s.
        </p>
        <LatencyPanel :latency="uploaded.latency" />
        <Tabs
          :tabs="uploadViews"
          :model-value="uploadView"
          label="Upload output"
          @update:model-value="uploadView = $event"
        />
        <article
          v-if="uploadView === 'profile'"
          aria-labelledby="extracted-title"
          class="panel space-y-6"
        >
          <header class="space-y-2">
            <p class="eyebrow">Extracted profile</p>
            <h3 id="extracted-title" class="text-2xl font-bold">
              {{ uploaded.profile.name || 'No name found' }}
            </h3>
            <p v-if="uploaded.profile.headline" class="text-lg">
              {{ uploaded.profile.headline }}
            </p>
            <div class="flex flex-wrap gap-2 text-sm">
              <span class="chip">Career level: {{ uploaded.profile.career_level }}</span>
              <span class="chip"
                >{{ uploaded.profile.years_of_experience ?? 'Unknown' }} years of paid
                experience</span
              >
            </div>
            <p v-if="uploaded.profile.profile" class="leading-7">{{ uploaded.profile.profile }}</p>
          </header>

          <section class="space-y-2">
            <h4 class="font-semibold">Suggested target roles</h4>
            <ul class="flex flex-wrap gap-2">
              <li v-for="role in uploaded.profile.preferred_domains" :key="role" class="chip">
                {{ role }}
              </li>
            </ul>
            <p
              v-if="uploaded.profile.target_roles_reason"
              class="text-sm text-slate-600 dark:text-slate-300"
            >
              {{ uploaded.profile.target_roles_reason }}
            </p>
          </section>

          <section class="grid gap-4 sm:grid-cols-2">
            <div
              v-for="(skills, label) in {
                'Technical skills': uploaded.profile.tech_skills,
                'Soft skills': uploaded.profile.soft_skills,
              }"
              :key="label"
              class="space-y-2"
            >
              <h4 class="font-semibold">{{ label }}</h4>
              <ul v-if="skills?.length" class="flex flex-wrap gap-2">
                <li v-for="skill in skills" :key="skill" class="chip">{{ skill }}</li>
              </ul>
              <p v-else class="text-sm text-slate-600 dark:text-slate-300">None found</p>
            </div>
          </section>

          <section
            v-for="group in [
              { heading: 'Work history', entries: uploaded.profile.work_history },
              { heading: 'Education', entries: uploaded.profile.education },
              ...(uploaded.profile.sections || []),
            ]"
            :key="group.heading"
            class="space-y-3"
          >
            <h4 class="border-b border-slate-200 pb-1 font-semibold dark:border-slate-700">
              {{ group.heading }}
            </h4>
            <p v-if="!group.entries?.length" class="text-sm text-slate-600 dark:text-slate-300">
              Nothing extracted
            </p>
            <div
              v-for="(entry, index) in group.entries"
              :key="index"
              class="rounded-xl bg-slate-50 p-4 dark:bg-slate-950"
            >
              <p class="font-semibold">{{ displayTimelineEntry(entry).title }}</p>
              <p class="text-sm text-slate-600 dark:text-slate-300">
                {{
                  [displayTimelineEntry(entry).company, displayTimelineEntry(entry).date]
                    .filter(Boolean)
                    .join(' · ')
                }}
              </p>
              <p
                v-if="displayTimelineEntry(entry).detail"
                class="mt-2 whitespace-pre-line text-sm leading-6"
              >
                {{ displayTimelineEntry(entry).detail }}
              </p>
            </div>
          </section>

          <section class="space-y-2 text-sm">
            <h4 class="font-semibold">Headings found in the resume</h4>
            <ul class="flex flex-wrap gap-2">
              <li v-for="heading in uploaded.profile.section_headings" :key="heading" class="chip">
                {{ heading }}
              </li>
            </ul>
          </section>
        </article>
        <pre v-else-if="uploadView === 'text'" class="panel whitespace-pre-wrap text-sm">{{
          uploaded.profile.source_text
        }}</pre>
        <!-- The structured pipeline shows its raw schema output; the others the mapped profile. -->
        <JsonBlock v-else :value="uploaded.structured ?? uploaded.profile" />
        <UploadCheck :report="uploaded.check" />
      </template>
    </section>

    <section v-else-if="stage === 'ingestion'" aria-labelledby="ingestion-title" class="space-y-4">
      <h2 id="ingestion-title" class="text-2xl font-semibold">2. Ingestion: collecting jobs</h2>
      <p>
        Searches the selected boards live, bypassing the collection cache, and shows which jobs were
        kept or dropped and why. Can take a few minutes; Google Jobs uses SerpApi credits.
      </p>
      <form class="panel grid gap-4 sm:grid-cols-2" @submit.prevent="runIngestion">
        <ChipInput v-model="search.queries" label="Target roles" placeholder="Add a role" />
        <LocationInput v-model="search.locations" />
        <fieldset>
          <legend class="field-label">Job boards</legend>
          <label
            v-for="board in ['linkedin', 'indeed', 'seek', 'google', 'adzuna']"
            :key="board"
            class="mr-4 inline-flex gap-2 text-sm capitalize"
            ><input v-model="search.platforms" type="checkbox" :value="board" />{{ board }}</label
          >
        </fieldset>
        <label class="field-label"
          >Posted within
          <select v-model="search.posted_days_old" class="field">
            <option :value="1">Today</option>
            <option :value="7">Last week</option>
            <option :value="30">Last month</option>
            <option :value="0">Any time</option>
          </select></label
        >
        <label class="field-label"
          >Work arrangement
          <select v-model="search.work_type" class="field">
            <option value="any">Any arrangement</option>
            <option value="remote">Remote</option>
            <option value="hybrid">Hybrid</option>
            <option value="on-site">On-site</option>
          </select></label
        >
        <div class="flex items-end">
          <button
            class="btn-primary"
            :disabled="busy || !search.queries.length || !search.platforms?.length"
            :aria-busy="running === 'ingestion'"
          >
            {{ running === 'ingestion' ? 'Collecting…' : 'Run ingestion' }}
          </button>
        </div>
      </form>
      <div
        v-if="running === 'ingestion'"
        class="rounded-xl bg-slate-50 px-4 py-3 dark:bg-slate-950"
      >
        <div
          role="progressbar"
          aria-label="Job collection progress"
          :aria-valuetext="ingestionProgress?.status || 'Starting the job search…'"
          class="mb-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
        >
          <div class="progress-indeterminate h-full w-[35%] rounded-full bg-indigo-600 dark:bg-indigo-400" />
        </div>
        <p aria-live="polite" class="text-sm text-slate-700 dark:text-slate-200">
          {{ ingestionProgress?.status || 'Starting the job search…' }}
        </p>
        <p class="mt-1 text-xs text-slate-600 dark:text-slate-300">
          {{ ingestionProgress?.jobs || 0 }} postings kept so far · {{ ingestionSeconds }} s elapsed
        </p>
      </div>
      <template v-if="collected && summary">
        <p role="status" class="text-sm text-slate-600 dark:text-slate-300">
          {{ collected.status || 'Collection finished.' }}
        </p>
        <ul
          v-if="collected.messages.length"
          class="space-y-1 rounded-xl bg-amber-50 p-4 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-300"
        >
          <li v-for="(message, index) in collected.messages" :key="index">{{ message }}</li>
        </ul>
        <LatencyPanel :latency="collected.latency" />

        <dl class="grid gap-3 sm:grid-cols-3">
          <div
            v-for="tile in [
              { label: 'Collected from the boards', value: summary.collected },
              { label: 'Kept for matching', value: summary.kept },
              { label: 'Dropped', value: summary.dropped },
            ]"
            :key="tile.label"
            class="panel"
          >
            <dt class="field-label">{{ tile.label }}</dt>
            <dd class="text-4xl font-bold">{{ tile.value }}</dd>
          </div>
        </dl>

        <div class="panel overflow-x-auto">
          <table class="w-full text-left text-sm">
            <caption class="mb-2 text-left text-lg font-semibold">
              By board
            </caption>
            <thead class="text-slate-600 dark:text-slate-300">
              <tr>
                <th scope="col" class="py-2">Board</th>
                <th scope="col" class="py-2 text-right">Collected</th>
                <th scope="col" class="py-2 text-right">Kept</th>
                <th scope="col" class="py-2 text-right">Dropped</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in summary.boards"
                :key="row.board"
                class="border-t border-slate-200 dark:border-slate-700"
              >
                <th scope="row" class="py-2 font-semibold capitalize">{{ row.board }}</th>
                <td class="py-2 text-right">{{ row.collected }}</td>
                <td class="py-2 text-right">{{ row.kept }}</td>
                <td class="py-2 text-right">{{ row.dropped }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="summary.reasons.length" class="panel overflow-x-auto">
          <table class="w-full text-left text-sm">
            <caption class="mb-2 text-left text-lg font-semibold">
              Why jobs were dropped
            </caption>
            <thead class="text-slate-600 dark:text-slate-300">
              <tr>
                <th scope="col" class="py-2">Step</th>
                <th scope="col" class="py-2">Reason</th>
                <th scope="col" class="py-2">Boards</th>
                <th scope="col" class="py-2 text-right">Jobs</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in summary.reasons"
                :key="row.stage + row.reason"
                class="border-t border-slate-200 dark:border-slate-700"
              >
                <td class="py-2">{{ stageNames[row.stage] || row.stage }}</td>
                <td class="py-2">{{ row.reason }}</td>
                <td class="py-2 text-slate-600 dark:text-slate-300">{{ row.boards.join(', ') }}</td>
                <td class="py-2 text-right font-semibold">{{ row.count }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="panel grid gap-4 sm:grid-cols-2" role="search" aria-label="Filter jobs">
          <label class="field-label"
            >Search jobs
            <input
              v-model="jobSearch"
              type="search"
              class="field"
              placeholder="Title, company or location"
          /></label>
          <label class="field-label"
            >Board
            <select v-model="jobBoard" class="field">
              <option value="">All boards</option>
              <option v-for="row in summary.boards" :key="row.board" :value="row.board">
                {{ row.board }}
              </option>
            </select></label
          >
        </div>
        <section aria-labelledby="kept-title" class="space-y-3">
          <h3 id="kept-title" class="text-lg font-semibold">
            Kept jobs ({{
              keptJobs.length === collected.jobs.length
                ? collected.jobs.length
                : `${keptJobs.length} of ${collected.jobs.length}`
            }})
          </h3>
          <p v-if="!collected.jobs.length" class="text-sm text-slate-600 dark:text-slate-300">
            No jobs were kept.
          </p>
          <p v-else-if="!keptJobs.length" class="text-sm text-slate-600 dark:text-slate-300">
            No kept jobs match the search.
          </p>
          <p v-else class="text-sm text-slate-600 dark:text-slate-300">
            Each job's <strong>Vector DB record</strong> is what a real search embeds and stores in
            ChromaDB: the embedded text is turned into a vector, and the metadata is stored beside
            it to trace a match back to its posting, and its normalized fields (seniority_level,
            min_years_exp, city, country, work_arrangement, posted_at_ts; -1 or "unknown" = not
            stated) are ready for filters. The shared index also drops requested_location and
            pre_screen_note and adds posting_id, version_id and last_seen_at.
          </p>
          <ul class="grid gap-3 md:grid-cols-2">
            <li
              v-for="{ job, record } in keptJobs"
              :key="job.url + job.title"
              class="rounded-xl border border-slate-200 p-4 dark:border-slate-700"
            >
              <a
                :href="job.url"
                target="_blank"
                rel="noopener"
                class="font-semibold text-indigo-700 underline dark:text-indigo-300"
                >{{ job.title }}</a
              >
              <p class="text-sm">{{ job.company }} · {{ job.location || 'No location' }}</p>
              <div class="mt-2 flex flex-wrap gap-2">
                <span class="chip capitalize">{{ job.board }}</span>
                <span v-if="postedOn(job.posted_at)" class="chip"
                  >Posted {{ postedOn(job.posted_at) }}</span
                >
                <span class="chip">{{ job.description_chars.toLocaleString() }} characters</span>
                <span class="chip">{{ record.tokens.toLocaleString() }} embedded tokens</span>
              </div>
              <details class="mt-3">
                <summary
                  class="cursor-pointer text-sm font-semibold text-indigo-700 dark:text-indigo-300"
                >
                  Show collected post
                </summary>
                <p
                  class="mt-2 max-h-96 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-sm leading-6 dark:bg-slate-950"
                  tabindex="0"
                  :aria-label="`Collected description for ${job.title}`"
                >
                  {{ job.description || 'No description was collected.' }}
                </p>
              </details>
              <details class="mt-2">
                <summary
                  class="cursor-pointer text-sm font-semibold text-indigo-700 dark:text-indigo-300"
                >
                  Vector DB record
                </summary>
                <h4 class="mt-2 text-sm font-semibold">
                  Embedded text ({{ record.tokens.toLocaleString() }} tokens)
                </h4>
                <p
                  class="mt-1 max-h-60 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-sm leading-6 dark:bg-slate-950"
                  tabindex="0"
                  :aria-label="`Embedded text for ${job.title}`"
                >
                  {{ record.text }}
                </p>
                <p v-if="record.metadata.city || record.metadata.country" class="mt-3 text-sm">
                  Normalized place:
                  <span class="font-semibold capitalize">{{
                    [record.metadata.city, record.metadata.country || 'country unknown']
                      .filter(Boolean)
                      .join(', ')
                  }}</span>
                </p>
                <h4 class="mt-3 text-sm font-semibold">Metadata</h4>
                <dl
                  class="mt-1 grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm"
                  :aria-label="`Vector metadata for ${job.title}`"
                >
                  <template v-for="(value, key) in record.metadata" :key="key">
                    <dt class="break-words font-mono text-xs leading-6">{{ key }}</dt>
                    <dd
                      class="max-h-32 overflow-y-auto whitespace-pre-wrap break-words"
                      :class="{ 'text-slate-600 dark:text-slate-300': value === '' }"
                    >
                      {{ value === '' ? '(empty)' : value }}
                    </dd>
                  </template>
                </dl>
              </details>
            </li>
          </ul>
        </section>
        <section v-if="collected.dropped.length" aria-labelledby="dropped-title" class="space-y-3">
          <h3 id="dropped-title" class="text-lg font-semibold">
            Dropped jobs ({{ droppedShown.length }} shown)
          </h3>
          <p class="text-sm text-slate-600 dark:text-slate-300">
            A sample capped per reason, so it can be shorter than the Dropped total.
          </p>
          <p v-if="!droppedShown.length" class="text-sm text-slate-600 dark:text-slate-300">
            No dropped jobs match the search.
          </p>
          <details
            v-for="group in droppedByReason"
            :key="group.label"
            class="rounded-xl border border-slate-200 p-4 dark:border-slate-700"
          >
            <summary class="cursor-pointer font-semibold">
              {{ group.label }} · {{ group.jobs.length }}
            </summary>
            <ul class="mt-3 grid gap-3 md:grid-cols-2">
              <li
                v-for="(job, index) in group.jobs"
                :key="index"
                class="rounded-xl bg-slate-50 p-4 dark:bg-slate-950"
              >
                <a
                  v-if="job.url"
                  :href="job.url"
                  target="_blank"
                  rel="noopener"
                  class="font-semibold text-indigo-700 underline dark:text-indigo-300"
                  >{{ job.title || 'Untitled job' }}</a
                >
                <p v-else class="font-semibold">{{ job.title || 'Untitled job' }}</p>
                <p class="text-sm">
                  {{ job.company || 'Unknown company' }} · {{ job.location || 'No location' }}
                </p>
                <span class="chip mt-2 capitalize">{{ job.board }}</span>
                <span v-if="job.posted_at" class="chip mt-2"
                  >Posted {{ postedOn(job.posted_at) || job.posted_at }}</span
                >
              </li>
            </ul>
          </details>
        </section>

        <details class="panel">
          <summary class="cursor-pointer font-semibold">Raw API response</summary>
          <pre
            class="mt-3 max-h-[32rem] overflow-auto whitespace-pre-wrap break-words text-xs"
            tabindex="0"
            aria-label="Raw ingestion API response"
            >{{ JSON.stringify(collected, null, 2) }}</pre
          >
        </details>
      </template>
    </section>

    <section v-else-if="stage === 'pre-retrieval'" aria-labelledby="pre-title" class="space-y-4">
      <h2 id="pre-title" class="text-2xl font-semibold">
        3. Pre-Retrieval: preparing jobs and queries
      </h2>
      <p>
        Two preparations before the search. <strong>A</strong> builds a hard pre-filter from your
        Ingestion settings. <strong>B</strong> builds the search queries from your profile.
        Retrieval needs B; A is optional.
      </p>
      <Tabs
        :tabs="preViews"
        :model-value="preView"
        label="Pre-Retrieval steps"
        :disabled="busy"
        @update:model-value="preView = $event"
      />

      <template v-if="preView === 'filter'">
        <p v-if="!collected?.jobs.length" role="status" class="panel">
          Run Ingestion (with at least one kept job) first; this step reads its jobs.
        </p>
        <template v-else>
          <section aria-labelledby="pre-filter-title" class="panel space-y-2">
            <h3 id="pre-filter-title" class="font-semibold">Hard pre-filter</h3>
            <p id="pre-filter-hint" class="text-sm text-slate-600 dark:text-slate-300">
              Normalizes Ingestion's locations, work arrangement and posting age with the rules
              jobs are indexed with, and turns them into a ChromaDB filter. Retrieval's meaning and
              keyword search then scan only the eligible jobs. Unknown values keep the job.
              Seniority and years never filter; they are passed on for Post-Retrieval. No model
              call.
            </p>
            <button
              type="button"
              class="btn-secondary"
              :disabled="busy"
              aria-describedby="pre-filter-hint"
              @click="runPreFilter"
            >
              {{ running === 'filter' ? 'Filtering…' : 'Build pre-filter' }}
            </button>
            <template v-if="preFiltered">
              <p role="status" class="text-sm">
                {{ collected.jobs.length - preFilterDropped.length }} of
                {{ collected.jobs.length }} jobs eligible for Retrieval
              </p>
              <dl class="grid grid-cols-[auto_1fr] gap-x-3 text-sm">
                <dt class="font-medium">Places</dt>
                <dd>
                  {{
                    preFiltered.user.places
                      .map((place) => [place.city, place.country].filter(Boolean).join(', '))
                      .join(' · ') || 'any'
                  }}
                </dd>
                <dt class="font-medium">Work arrangement</dt>
                <dd>
                  {{
                    preFiltered.user.work_arrangement === 'unknown'
                      ? 'any'
                      : preFiltered.user.work_arrangement
                  }}
                </dd>
                <dt class="font-medium">Posted after</dt>
                <dd>
                  {{
                    preFiltered.user.posted_after_ts === null
                      ? 'any time'
                      : new Date(preFiltered.user.posted_after_ts * 1000).toLocaleString()
                  }}
                </dd>
                <dt class="font-medium">Years (soft)</dt>
                <dd>{{ preFiltered.user.years_exp ?? 'unknown' }}</dd>
                <dt class="font-medium">Target seniority (soft)</dt>
                <dd>{{ preFiltered.user.target_seniority }}</dd>
              </dl>
              <details>
                <summary class="cursor-pointer font-semibold text-indigo-700 dark:text-indigo-300">
                  ChromaDB where filter
                </summary>
                <pre class="mt-2 overflow-x-auto text-xs">{{
                  preFiltered.where ? JSON.stringify(preFiltered.where, null, 2) : 'none'
                }}</pre>
              </details>
              <ul v-if="preFilterDropped.length" class="space-y-1 text-sm">
                <li v-for="result in preFilterDropped" :key="result.index">
                  Dropped: {{ collected.jobs[result.index]?.title }} ·
                  {{ result.reasons.join('; ') }}
                </li>
              </ul>
            </template>
          </section>
          <p
            v-if="preFilterError"
            role="alert"
            class="rounded-lg bg-rose-50 p-3 text-sm text-rose-900 dark:bg-rose-950 dark:text-rose-200"
          >
            {{ preFilterError }}
          </p>
        </template>
      </template>

      <template v-else>
        <p v-if="!uploaded" role="status" class="panel">
          Run Upload first; queries are built from its profile.
        </p>
        <template v-else>
          <form class="panel space-y-4" @submit.prevent="generateQueries">
            <p class="text-sm">
              Target roles (from Ingestion, else the profile's suggestions):
              {{ retrievalRoles.join(', ') || 'none' }}
            </p>
            <p id="queries-hint" class="text-sm text-slate-600 dark:text-slate-300">
              One query-architect model call (cached), for any industry, writes 2–3 market-style
              job ads (one per career track, at your level and relevant years), 3–4 skill groups
              of at most 5 terms including your field's core skills, and 2–3 keyword stacks of 5–6
              co-occurring terms. Ads are
              searched by meaning, skill groups by meaning and keywords, keyword stacks by BM25
              only. Playground only: a real search still builds its own queries.
            </p>
            <button
              class="btn-primary"
              :disabled="busy"
              :aria-busy="running === 'queries'"
              aria-describedby="queries-hint"
            >
              {{ running === 'queries' ? 'Generating…' : 'Generate queries' }}
            </button>
          </form>
          <template v-if="generated">
            <LatencyPanel :latency="generated.latency" />
            <section aria-labelledby="queries-title" class="panel space-y-2">
              <h3 id="queries-title" class="text-lg font-semibold">
                Queries built from the profile
              </h3>
              <p class="text-sm text-slate-600 dark:text-slate-300">
                Each of the three families gets a third of the weight, split evenly among its
                queries (untuned).
              </p>
              <table class="w-full text-left text-sm">
                <thead>
                  <tr>
                    <th class="py-2">Query</th>
                    <th class="py-2 pr-4">Searched as</th>
                    <th class="py-2 text-right">Weight</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="query in generated.queries"
                    :key="query.text"
                    class="border-t border-slate-200 dark:border-slate-700"
                  >
                    <td class="py-2 pr-4 whitespace-pre-line">{{ query.text }}</td>
                    <td class="py-2 pr-4 text-slate-600 dark:text-slate-300">
                      {{ queryKind(query.text) }}
                    </td>
                    <td class="py-2 text-right tabular-nums">{{ query.weight.toFixed(3) }}</td>
                  </tr>
                </tbody>
              </table>
            </section>
          </template>
        </template>
      </template>
    </section>

    <section v-else-if="stage === 'retrieval'" aria-labelledby="retrieval-title" class="space-y-4">
      <h2 id="retrieval-title" class="text-2xl font-semibold">4. Retrieval: searching the jobs</h2>
      <p>
        Searches the kept jobs with the Pre-Retrieval queries, as a real search does: each query is
        matched by meaning and by keywords, then the lists are merged by weight. Every job is
        ranked, with no reranking or seniority adjustment; those happen in Post-Retrieval. Embeds
        jobs with OpenAI unless they are already in the embedding cache.
      </p>
      <p v-if="!uploaded || !collected?.jobs.length || !generated" role="status" class="panel">
        Still needed first:
        {{
          [
            !uploaded && 'Upload',
            !collected?.jobs.length && 'Ingestion (with at least one kept job)',
            !generated && 'Pre-Retrieval › B. Search queries',
          ]
            .filter(Boolean)
            .join(', ')
        }}.
      </p>
      <form v-else class="panel flex flex-wrap items-center gap-3" @submit.prevent="runRetrieval">
        <p class="grow text-sm">
          <template v-if="preFiltered"
            >{{ collected.jobs.length - preFilterDropped.length }} of
            {{ collected.jobs.length }} jobs eligible under the hard pre-filter</template
          ><template v-else>{{ collected.jobs.length }} jobs</template>
          · {{ generated.queries.length }} queries
        </p>
        <button class="btn-primary" :disabled="busy" :aria-busy="running === 'retrieval'">
          {{ running === 'retrieval' ? 'Searching…' : 'Run retrieval' }}
        </button>
      </form>
      <template v-if="retrieved">
        <LatencyPanel :latency="retrieved.latency" />
        <RankedJobs
          title="Retrieved"
          :ranked="retrieved.ranked"
          :total="retrieved.total_jobs"
          :pool="pool"
          :marks="marks"
          @mark="setMark"
        />
      </template>
    </section>

    <section v-else-if="stage === 'post-retrieval'" aria-labelledby="post-title" class="space-y-4">
      <h2 id="post-title" class="text-2xl font-semibold">
        5. Post-Retrieval: reordering and shortlisting
      </h2>
      <p>
        Scores Retrieval's list without searching again, in six steps. Playground only; the
        multipliers are untuned. Open a shortlisted job's score to see each part of it.
      </p>
      <p v-if="!retrieved || !preFiltered" role="status" class="panel">
        Still needed first:
        {{
          [!preFiltered && 'Pre-Retrieval › A. Build pre-filter', !retrieved && 'Retrieval']
            .filter(Boolean)
            .join(', ')
        }}.
      </p>
      <form v-else class="panel grid gap-4 sm:grid-cols-2" @submit.prevent="runPostRetrieval">
        <p class="text-sm sm:col-span-2">
          Candidate: {{ preFiltered.user.target_seniority }} ·
          {{ preFiltered.user.years_exp ?? 'unknown' }} relevant years (from Pre-Retrieval)
        </p>
        <label class="flex gap-2 text-sm">
          <input v-model="post.rerank" type="checkbox" class="mt-0.5" />
          Rerank with the local cross-encoder
        </label>
        <label class="flex gap-2 text-sm">
          <input v-model="post.seniority_penalty" type="checkbox" class="mt-0.5" />
          Seniority penalty
        </label>
        <label class="field-label"
          >Years rule
          <select v-model="post.years_rule" class="field">
            <option value="skill_score">Per skill: score (± 0.1)</option>
            <option value="skill_penalty">Per skill: penalty</option>
          </select></label
        >
        <label class="field-label"
          >Rerank pool cap
          <select v-model="post.rerank_pool_size" class="field">
            <option :value="50">Top 50</option>
            <option :value="100">Top 100</option>
            <option :value="150">Top 150</option>
            <option :value="0">All</option>
          </select></label
        >
        <label class="field-label"
          >Shortlist size
          <select v-model="post.top_k" class="field">
            <option :value="15">Top 15</option>
            <option :value="50">Top 50</option>
            <option :value="100">Top 100</option>
            <option :value="0">All</option>
          </select></label
        >
        <div class="flex items-end">
          <button class="btn-primary" :disabled="busy" :aria-busy="running === 'post-retrieval'">
            {{ running === 'post-retrieval' ? 'Ranking…' : 'Run post-retrieval' }}
          </button>
        </div>
      </form>
      <template v-if="refined">
        <LatencyPanel :latency="refined.latency" />
        <RankedJobs
          title="Shortlist"
          :ranked="refined.ranked"
          :total="refined.total_jobs"
          :pool="pool"
          :marks="marks"
          :candidate="postCandidate"
          @mark="setMark"
        />
      </template>
    </section>

    <section v-else aria-labelledby="generation-title" class="space-y-4">
      <h2 id="generation-title" class="text-2xl font-semibold">
        6. Generation: which model assesses the shortlist best
      </h2>
      <p>
        Each chosen model assesses every shortlisted job with the search's evaluation prompt, on
        the full posting and the same extracted requirements. Mark the right verdict for each job
        and each model is scored on how many of your marked jobs it judged the same way. Live
        calls, one per job per model, plus one requirement extraction per job; nothing is cached.
        Ollama runs on this computer and must be started first.
      </p>
      <p v-if="!refined" role="status" class="panel">Still needed first: Post-Retrieval.</p>
      <form v-else class="panel space-y-4" @submit.prevent="runGeneration">
        <fieldset>
          <legend class="text-sm font-medium">Models</legend>
          <div class="mt-2 flex flex-wrap gap-4">
            <label v-for="choice in modelChoices" :key="choice.value" class="flex gap-2 text-sm">
              <input
                v-model="chosenModels"
                type="checkbox"
                :value="choice.value"
                class="mt-0.5"
              />
              {{ choice.label }}
            </label>
          </div>
        </fieldset>
        <p class="text-sm">{{ refined.ranked.length }} shortlisted jobs from Post-Retrieval.</p>
        <button
          class="btn-primary"
          :disabled="busy || !chosenModels.length"
          :aria-busy="running === 'generation'"
        >
          {{ running === 'generation' ? 'Assessing…' : 'Run generation' }}
        </button>
      </form>
      <template v-if="assessed">
        <LatencyPanel :latency="assessed.latency" />
        <div class="panel overflow-x-auto">
          <table class="w-full text-left text-sm">
            <caption class="sr-only">
              Model comparison
            </caption>
            <thead>
              <tr>
                <th scope="col" class="py-2">Model</th>
                <th scope="col" class="py-2">Assessed</th>
                <th scope="col" class="py-2">Failed</th>
                <th scope="col" class="py-2">Seconds</th>
                <th scope="col" class="py-2">Matches your verdicts</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="model in assessed.models" :key="model.provider">
                <th scope="row" class="py-2 font-medium">{{ model.model_id }}</th>
                <td class="py-2">{{ model.evaluated }}</td>
                <td class="py-2">{{ model.failed }}</td>
                <td class="py-2">{{ model.seconds }}</td>
                <td class="py-2">
                  {{
                    modelScores[model.provider]?.labelled
                      ? `${modelScores[model.provider].agreed} of ${modelScores[model.provider].labelled}`
                      : 'Mark verdicts below'
                  }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <ol class="space-y-3">
          <li v-for="job in assessed.jobs" :key="jobKey(job)" class="panel space-y-3">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <p>
                <span class="font-medium">#{{ job.rank }} {{ job.title }}</span>
                · {{ job.company }} · {{ job.location }}
              </p>
              <label class="field-label"
                >Your verdict
                <select
                  class="field"
                  :value="verdicts[jobKey(job)] || ''"
                  @change="setVerdict(jobKey(job), ($event.target as HTMLSelectElement).value)"
                >
                  <option value="">Not marked</option>
                  <option value="strong_match">Strong match</option>
                  <option value="review">For review</option>
                  <option value="not_suitable">Not recommended</option>
                </select></label
              >
            </div>
            <ul class="grid gap-3 sm:grid-cols-2">
              <li
                v-for="model in assessed.models"
                :key="model.provider"
                class="space-y-1 text-sm"
              >
                <p class="font-medium">{{ model.model_id }}</p>
                <p v-if="job.assessments[model.provider]?.error" class="text-rose-700 dark:text-rose-300">
                  Failed: {{ job.assessments[model.provider]?.error }}
                </p>
                <template v-else>
                  <span
                    class="inline-block rounded px-2 py-0.5 text-xs font-medium"
                    :class="fitChipClass(job.assessments[model.provider]?.fit_category)"
                    >{{ fitLabel(job.assessments[model.provider]?.fit_category) }}</span
                  >
                  <p>{{ job.assessments[model.provider]?.rationale }}</p>
                  <p v-if="job.assessments[model.provider]?.mismatch_reason">
                    Reason: {{ job.assessments[model.provider]?.mismatch_reason }}
                  </p>
                  <p v-if="job.assessments[model.provider]?.missing_skills?.length">
                    Missing: {{ job.assessments[model.provider]?.missing_skills?.join(', ') }}
                  </p>
                </template>
              </li>
            </ul>
          </li>
        </ol>
      </template>
    </section>
  </div>
</template>
