<!-- Show how long a playground stage took and where the time went, step by step. -->
<script setup lang="ts">
import type { components } from '../types/api'

const props = defineProps<{ latency: components['schemas']['Latency'] }>()
const share = (seconds: number) =>
  props.latency.total_seconds ? Math.min(100, (seconds / props.latency.total_seconds) * 100) : 0
</script>

<template>
  <details class="panel">
    <summary class="cursor-pointer font-semibold">
      Latency · {{ latency.total_seconds.toFixed(1) }} s total
    </summary>
    <p class="mt-2 text-sm text-slate-600 dark:text-slate-300">
      Steps can nest or run at the same time, so they don't add up to the total.
    </p>
    <p v-if="!latency.phases.length" class="mt-3 text-sm">No named steps ran.</p>
    <table v-else class="mt-3 w-full text-left text-sm">
      <caption class="sr-only">
        Time per step
      </caption>
      <thead class="text-slate-600 dark:text-slate-300">
        <tr>
          <th scope="col" class="py-2">Step</th>
          <th scope="col" class="py-2 text-right">Calls</th>
          <th scope="col" class="py-2 text-right">Seconds</th>
          <th scope="col" class="w-1/3 py-2"><span class="sr-only">Share of total</span></th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="phase in latency.phases"
          :key="phase.name"
          class="border-t border-slate-200 dark:border-slate-700"
        >
          <th scope="row" class="py-2 font-mono text-xs font-normal">{{ phase.name }}</th>
          <td class="py-2 text-right">{{ phase.calls }}</td>
          <td class="py-2 text-right font-semibold">{{ phase.seconds.toFixed(2) }}</td>
          <td class="py-2 pl-3">
            <div class="h-2 rounded-full bg-slate-100 dark:bg-slate-800" aria-hidden="true">
              <div
                class="h-2 rounded-full bg-indigo-500"
                :style="{ width: `${share(phase.seconds)}%` }"
              ></div>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </details>
</template>
