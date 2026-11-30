<!-- One-page cover letter in the guide's layout: sender, date, recipient, subject, greeting,
paragraphs, sign-off. Plain Arial on white paper, with the same header as the tailored
resume; used for the preview and for printing. -->
<script setup lang="ts">
import type { components } from '../types/api'
defineProps<{ letter: components['schemas']['CoverLetter']; dated: string }>()
</script>

<template>
  <article class="letter-sheet">
    <header class="border-b border-[#111] pb-2">
      <h3 class="text-[1.75rem] font-bold leading-tight">{{ letter.name }}</h3>
      <p v-if="letter.contact?.length" class="mt-1 break-words text-sm">
        {{ letter.contact.join(' | ') }}
      </p>
    </header>
    <p class="mt-6">{{ dated }}</p>
    <address v-if="letter.recipient?.length" class="mt-4 not-italic">
      <p v-for="item in letter.recipient" :key="item">{{ item }}</p>
    </address>
    <p v-if="letter.subject" class="mt-6 font-bold">{{ letter.subject }}</p>
    <p class="mt-4">{{ letter.greeting }}</p>
    <p v-for="(paragraph, index) in letter.paragraphs" :key="index" class="mt-3 text-pretty">
      {{ paragraph }}
    </p>
    <p class="mt-6">{{ letter.sign_off }},</p>
    <!-- Room for a handwritten signature above the printed name. -->
    <p class="mt-10 font-bold">{{ letter.name }}</p>
  </article>
</template>
