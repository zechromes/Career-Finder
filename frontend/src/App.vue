<!-- Provide the shared navigation, theme, and routed application content. -->
<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
import { BriefcaseIcon, Cog6ToothIcon } from '@heroicons/vue/24/outline'
import ThemeToggle from './components/ThemeToggle.vue'
import AppSnackbar from './components/AppSnackbar.vue'
import DismissJobDialog from './components/DismissJobDialog.vue'
</script>
<!-- Render the accessible interface from the state and handlers above. -->
<template>
  <a
    href="#main"
    class="sr-only z-50 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-bold text-white focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
    >Skip to content</a
  >
  <header
    class="border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-900/90"
  >
    <div
      class="mx-auto flex w-full max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-8"
    >
      <RouterLink
        to="/"
        class="flex items-center gap-2.5 rounded-lg font-display text-xl font-bold tracking-tight text-slate-900 dark:text-slate-100"
      >
        <span
          class="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white"
          aria-hidden="true"
          ><BriefcaseIcon class="h-5 w-5"
        /></span>
        Career Finder</RouterLink
      >
      <nav aria-label="Main navigation" class="flex items-center gap-2">
        <RouterLink to="/settings" class="btn-secondary"
          ><Cog6ToothIcon class="h-5 w-5" aria-hidden="true" />Settings</RouterLink
        >
        <ThemeToggle />
      </nav>
    </div>
  </header>
  <div class="mx-auto w-full max-w-[1600px] px-4 pb-6 pt-6 sm:px-8 sm:pt-8">
    <main id="main" tabindex="-1" class="outline-none"><RouterView /></main>
    <AppSnackbar />
    <DismissJobDialog />
    <footer
      class="mt-12 flex flex-wrap justify-between gap-2 border-t border-slate-200 dark:border-slate-800 py-5 text-xs text-slate-600 dark:text-slate-300"
    >
      <span>Career Finder</span
      ><RouterLink
        to="/privacy"
        class="underline underline-offset-2 hover:text-indigo-700 dark:hover:text-indigo-300"
        >Privacy &amp; data retention</RouterLink
      >
    </footer>
  </div>
</template>
