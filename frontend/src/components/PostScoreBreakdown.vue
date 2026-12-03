<!-- One Post-Retrieval job's score, part by part: level, overall years, years per skill, the
seniority multiplier they make, the final score, and the posting sentences that state years. -->
<script setup lang="ts">
import { computed } from 'vue'
import type { components } from '../types/api'

type S = components['schemas']
const props = defineProps<{
  job: S['PostRankedJob']
  candidate: {
    level: string
    years: number | null
    rule: S['PostRetrievalRequest']['years_rule']
    penalty: boolean
  }
}>()

const fixed = (value: number) => value.toFixed(3)
const EVIDENCE = {
  undated: 'on your resume, no dates',
  listed: 'skills list only',
  none: 'not on your resume',
} as const
const skillYears = (m: S['SkillMatch']) =>
  `${m.skill}: needs ${m.required}y · you ${
    m.kind === 'dated' ? `${(m.years ?? 0).toFixed(1)}y (dated roles)` : EVIDENCE[m.kind]
  }`

const skills = computed(() => props.job.skill_matches ?? [])
// Mirrors post_retrieval.funnel: overall years always count; per skill adds a score or a penalty.
const skillNote = computed(() =>
  props.candidate.rule === 'skill_penalty'
    ? 'used: the lower of this and overall years sets the years multiplier'
    : `used as the skill score (${props.job.skill_adjustment >= 0 ? '+' : '−'}${fixed(Math.abs(props.job.skill_adjustment))})`,
)
// Years are mentioned but no rule picked any up: the case to read by hand.
const unparsed = computed(
  () => props.job.years_sentences.length > 0 && props.job.min_years_exp < 0 && !skills.value.length,
)
</script>

<template>
  <details class="mt-2 text-xs text-slate-600 dark:text-slate-300">
    <summary class="cursor-pointer tabular-nums">
      final {{ fixed(job.final_score) }} = rerank {{ fixed(job.rerank_score) }} × seniority
      {{ fixed(job.seniority_multiplier)
      }}<template v-if="job.skill_adjustment">
        {{ job.skill_adjustment > 0 ? '+' : '−' }} skill
        {{ fixed(Math.abs(job.skill_adjustment)) }}</template
      >
      · Retrieval score {{ job.score.toFixed(4) }}
      <span v-if="unparsed" class="chip ml-1">years in posting not counted</span>
    </summary>
    <dl class="mt-2 grid gap-x-4 gap-y-2 rounded-lg border border-slate-200 p-3 sm:grid-cols-[10rem_1fr] dark:border-slate-700">
      <dt class="font-medium">Level</dt>
      <dd class="tabular-nums">
        posting {{ job.seniority_level }} · you {{ candidate.level }} → ×{{ fixed(job.level_multiplier) }}
      </dd>

      <dt class="font-medium">Overall years</dt>
      <dd class="tabular-nums">
        <template v-if="job.min_years_exp >= 0"
          >posting {{ job.min_years_exp }}+ · you {{ candidate.years ?? 'unknown' }} (+1 stretch)</template
        >
        <template v-else>posting states none</template>
        · used
      </dd>

      <dt class="font-medium">Years per skill</dt>
      <dd>
        <ul v-if="skills.length" class="list-disc pl-5 tabular-nums">
          <li v-for="m in skills" :key="m.skill">{{ skillYears(m) }}</li>
        </ul>
        <template v-else>posting states none</template>
        <p>{{ skills.length ? skillNote : '' }}</p>
      </dd>

      <dt class="font-medium">Seniority</dt>
      <dd class="tabular-nums">
        <template v-if="candidate.penalty"
          >min(level ×{{ fixed(job.level_multiplier) }}, years ×{{ fixed(job.years_multiplier) }}) = ×{{
            fixed(job.seniority_multiplier)
          }}</template
        >
        <template v-else>penalty off: ×1.000</template>
      </dd>

      <dt class="font-medium">Years in the posting</dt>
      <dd>
        <ul v-if="job.years_sentences.length" class="space-y-1">
          <li v-for="(sentence, i) in job.years_sentences" :key="i" class="italic">“{{ sentence }}”</li>
        </ul>
        <template v-else>no sentence states a number of years</template>
      </dd>
    </dl>
  </details>
</template>
