// JSON view keeps the exact text and colors only real tokens.
import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import JsonBlock from '../src/components/JsonBlock.vue'

it('shows indented JSON and colors keys, strings, numbers and literals', () => {
  // The copy button reports through the snackbar store.
  setActivePinia(createPinia())
  const value = { name: 'Role "2" true', years: 2.5, remote: false, note: null, tags: ['a:b'] }
  const wrapper = mount(JsonBlock, { props: { value } })
  expect(wrapper.get('pre').text()).toBe(JSON.stringify(value, null, 2))
  const colored = (cls: string) =>
    wrapper.findAll(`span.${cls}`).map((span) => span.text())
  expect(colored('text-indigo-700')).toEqual(['"name"', '"years"', '"remote"', '"note"', '"tags"'])
  // Digits and "true" inside a string stay part of the string.
  expect(colored('text-emerald-800')).toEqual(['"Role \\"2\\" true"', '"a:b"'])
  expect(colored('text-amber-800')).toEqual(['2.5'])
  expect(colored('text-rose-700')).toEqual(['false', 'null'])
})
