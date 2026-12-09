// API keys stay in this browser: encrypted in IndexedDB and sent only to this app's server,
// which uses them per request and never stores them. The AES key is non-extractable, so the
// raw keys can't be copied out of the browser's files; page scripts can still decrypt them,
// which is why the server sends a strict Content Security Policy.
type Keys = Record<string, string> // environment variable name -> value
type Sealed = { iv: Uint8Array<ArrayBuffer>; data: ArrayBuffer }

const DB = 'career-keys'
const STORE = 'vault'
let cryptoKey: Promise<CryptoKey> | undefined
let cache: Promise<Keys> | undefined

// Run one request against the vault store, closing the connection afterwards.
async function request<T>(
  mode: IDBTransactionMode,
  action: (store: IDBObjectStore) => IDBRequest,
): Promise<T> {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open(DB, 1)
    open.onupgradeneeded = () => open.result.createObjectStore(STORE)
    open.onsuccess = () => resolve(open.result)
    open.onerror = () => reject(open.error)
  })
  try {
    return await new Promise<T>((resolve, reject) => {
      const pending = action(db.transaction(STORE, mode).objectStore(STORE))
      pending.onsuccess = () => resolve(pending.result as T)
      pending.onerror = () => reject(pending.error)
    })
  } finally {
    db.close()
  }
}

// Load this browser's AES key, creating it once; shared so two callers never make two keys.
function encryptionKey() {
  cryptoKey ??= (async () => {
    const saved = await request<CryptoKey | undefined>('readonly', (store) =>
      store.get('cryptoKey'),
    )
    if (saved) return saved
    const created = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, [
      'encrypt',
      'decrypt',
    ])
    await request('readwrite', (store) => store.put(created, 'cryptoKey'))
    return created
  })()
  return cryptoKey
}

// Decrypt the saved keys; anything unreadable (e.g. its AES key was cleared) counts as none.
export function loadKeys(): Promise<Keys> {
  cache ??= (async () => {
    try {
      const sealed = await request<Sealed | undefined>('readonly', (store) => store.get('keys'))
      if (!sealed) return {}
      const plain = await crypto.subtle.decrypt(
        { name: 'AES-GCM', iv: sealed.iv },
        await encryptionKey(),
        sealed.data,
      )
      return JSON.parse(new TextDecoder().decode(plain)) as Keys
    } catch {
      return {}
    }
  })()
  return cache
}

// Encrypt and store the whole set, with a fresh random IV each time.
async function store(keys: Keys) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const data = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv },
    await encryptionKey(),
    new TextEncoder().encode(JSON.stringify(keys)),
  )
  await request('readwrite', (vault) => vault.put({ iv, data } satisfies Sealed, 'keys'))
  cache = Promise.resolve(keys)
}

export async function saveKeys(values: Keys) {
  await store({ ...(await loadKeys()), ...values })
}

export async function removeKeys(variables: string[]) {
  const keys = { ...(await loadKeys()) }
  for (const variable of variables) delete keys[variable]
  await store(keys)
}

// Headers for every API request, matching the server's X-Key-<VARIABLE> names.
export async function keyHeaders(): Promise<Record<string, string>> {
  if (typeof indexedDB === 'undefined' || !globalThis.crypto?.subtle) return {}
  const keys = await loadKeys()
  return Object.fromEntries(
    Object.entries(keys).map(([variable, value]) => [
      `X-Key-${variable.replaceAll('_', '-')}`,
      value,
    ]),
  )
}
