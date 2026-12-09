// Which providers have no key in this browser or the server's .env; their boards and
// models are skipped during a search.
import { api } from '../stores/pipeline'
import { loadKeys } from './keyVault'
import type { components } from '../types/api'

type KeyStatus = components['schemas']['ApiKeyStatus']

export async function unsetProviders(): Promise<Set<string>> {
  const [statuses, saved] = await Promise.all([
    api<KeyStatus[]>('/api/settings/keys'),
    loadKeys(),
  ])
  return new Set(
    statuses
      .filter((item) => !item.source && !item.variables.every((name) => saved[name]))
      .map((item) => item.provider),
  )
}
