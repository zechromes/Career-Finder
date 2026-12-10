<!-- One-page cover letter in the guide's layout: sender, date, recipient, subject, greeting,
paragraphs, sign-off. Plain Arial on white paper, with a letter header (name and one contact
detail per line), not the resume's; used for the preview and for printing. -->
<script setup lang="ts">
import type { components } from '../types/api'
defineProps<{ letter: components['schemas']['CoverLetter']; dated: string }>()
</script>

<template>
  <article class="letter-sheet">
    <header class="break-words">
      <p>{{ letter.name }}</p>
      <p v-for="item in letter.contact" :key="item">{{ item }}</p>
    </header>
    <p class="mt-6">{{ dated }}</p>
    <address v-if="letter.recipient?.length" class="mt-4 not-italic">
      <p v-for="item in letter.recipient" :key="item">{{ item }}</p>
    </address>
    <p v-if="letter.subject" class="mt-6 text-center font-bold">{{ letter.subject }}</p>
    <p class="mt-4">{{ letter.greeting }}</p>
    <p v-for="(paragraph, index) in letter.paragraphs" :key="index" class="mt-3 text-pretty">
      {{ paragraph }}
    </p>
    <p class="mt-6">{{ letter.sign_off }},</p>
    <!-- Room for a handwritten signature above the printed name. -->
    <p class="mt-10 font-bold">{{ letter.name }}</p>
  </article>
</template>
