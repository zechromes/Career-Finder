<script setup lang="ts">
import { computed } from 'vue'
import { useSnackbarStore } from '../stores/snackbar'

const props = defineProps<{ value: unknown }>()
const snackbar = useSnackbarStore()

// A string is matched whole first, so digits or "true" inside one are never recolored.
const TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g
const COLORS: Record<string, string> = {
  key: 'text-indigo-700 dark:text-indigo-300',
  string: 'text-emerald-800 dark:text-emerald-300',
  number: 'text-amber-800 dark:text-amber-300',
  literal: 'text-rose-700 dark:text-rose-300',
}

const json = computed(() => JSON.stringify(props.value, null, 2) ?? '')

async function copy() {
  try {
    await navigator.clipboard.writeText(json.value)
    snackbar.show('JSON copied to clipboard.')
  } catch {
    snackbar.show('Could not copy the JSON. Select the text to copy it manually.')
  }
}

const parts = computed(() => {
  const text = json.value
  const out: { text: string; kind: string }[] = []
  let last = 0
  for (const match of text.matchAll(TOKEN)) {
    out.push({ text: text.slice(last, match.index), kind: '' })
    const kind = match[1] ? (match[2] ? 'key' : 'string') : match[3] ? 'literal' : 'number'
    out.push({ text: match[1] ?? match[0], kind })
    if (match[2]) out.push({ text: match[2], kind: '' })
    last = match.index + match[0].length
  }
  out.push({ text: text.slice(last), kind: '' })
  return out
})
</script>

<!-- One line: whitespace between spans would show inside <pre>. -->
<template>
  <div class="relative">
    <button type="button" class="btn-secondary absolute right-2 top-2 text-xs" @click="copy">
      Copy JSON
    </button>
    <pre
      class="panel whitespace-pre-wrap break-words text-sm"
    ><span v-for="(part, index) in parts" :key="index" :class="COLORS[part.kind]">{{ part.text }}</span></pre>
  </div>
</template>
