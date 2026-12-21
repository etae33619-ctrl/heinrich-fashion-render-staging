export class ApiError extends Error {
  status: number
  code?: string
  requestId?: string
  constructor(message: string, status: number, code?: string, requestId?: string) {
    super(message); this.name = 'ApiError'; this.status = status; this.code = code; this.requestId = requestId
  }
}

export type ApiBanner = { title: string; body?: string | null; image_url?: string | null; target_url?: string | null; locale: string }
const configuredBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/$/, '')
export const apiConfigured = !import.meta.env.DEV || Boolean(configuredBase) || import.meta.env.VITE_USE_API === 'true'
const baseUrl = configuredBase || ''

async function request<T>(path: string, init: RequestInit = {}, locale: 'en' | 'fr' = 'en'): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}/api/v1${path}`, {
      ...init, headers: { Accept: 'application/json', 'Accept-Language': locale, ...init.headers },
      cache: init.method && init.method !== 'GET' ? 'no-store' : 'default',
    })
  } catch { throw new ApiError('The store service could not be reached. Check the connection and try again.', 0, 'NETWORK_ERROR') }
  const requestId = response.headers.get('X-Request-ID') || undefined
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { error?: { code?: string; message?: string }; request_id?: string } | null
    throw new ApiError(payload?.error?.message || `Request failed (${response.status}).`, response.status, payload?.error?.code, payload?.request_id || requestId)
  }
  return response.json() as Promise<T>
}

type ApiProduct = { id: string; slug: string; name: string; description?: string | null; condition?: 'new' | 'second_hand' | null; condition_notes?: string | null; category?: string | null; brand?: string | null; collections?: string[]; variants?: { id: string; price?: number | string; currency?: string; options?: Record<string, string>; available?: boolean | null }[]; media?: { id: string; alt_text?: string | null; sort_order: number; url?: string | null }[] }
type CatalogueResponse = { items: ApiProduct[]; limit?: number; offset?: number }
export async function getCatalogue(locale: 'en' | 'fr') {
  const result: ApiProduct[] = []
  let offset = 0
  while (offset < 2000) {
    const page = await request<CatalogueResponse>(`/catalog/products?limit=100&offset=${offset}&locale=${locale}`, {}, locale)
    result.push(...(page.items || []))
    if (page.items.length < 100) break
    offset += 100
  }
  return result.map(mapProduct)
}

function mapProduct(row: ApiProduct) {
    const variants = row.variants || []
    const cheapest = variants.map(v => Number(v.price)).filter(Number.isFinite).sort((a, b) => a - b)[0] ?? 0
    const optionEntries = variants.flatMap(v => Object.entries(v.options || {}))
    const values = optionEntries.map(([, value]) => value)
    const categoryNames: Record<string, string> = { clothing: 'Clothing', shoes: 'Shoes', bags: 'Bags', accessories: 'Accessories' }
    const colors = [...new Set(values.filter(v => /black|blue|navy|ivory|burgundy|brown|red|white|green/i.test(v)))].map(name => ({ name, hex: ({ black: '#171719', blue: '#55789d', navy: '#1b2945', ivory: '#f4eadb', burgundy: '#781e38', brown: '#8b4a24', red: '#a11d33', white: '#ffffff', green: '#426b50' } as Record<string,string>)[name.toLowerCase()] || '#777777' }))
    const available = variants.some(v => v.available === true) ? true : variants.length && variants.every(v => v.available === false) ? false : null
    const image = [...(row.media || [])].filter(media => media.url).sort((a,b) => a.sort_order-b.sort_order)[0]
    return { id: row.id, slug: row.slug, name: row.name, french: row.name, category: categoryNames[(row.category || '').toLowerCase()] || row.category || 'Products', department: 'Not specified', condition: row.condition === 'new' ? 'New' as const : row.condition === 'second_hand' ? 'Second-hand' as const : 'Not specified' as const, conditionNotes: row.condition_notes || undefined, price: cheapest, currency: variants[0]?.currency || 'XAF', source: 'api' as const, description: row.description || undefined, image: image?.url || '/product-placeholder.svg', alt: image?.alt_text || row.name, colors, collections: (row.collections || []).filter(Boolean), sizes: values.filter(v => /^(XS|S|M|L|XL|XXL|[0-9]{2})$/i.test(v)), availability: available, apiVariants: variants.map((variant) => ({ id: variant.id, options: variant.options || {}, available: variant.available ?? null })) }
}
export function getProduct(slug: string, locale: 'en'|'fr') { return request<ApiProduct>(`/catalog/products/${encodeURIComponent(slug)}`, {}, locale).then(mapProduct) }
export function getBanners(locale: 'en'|'fr') { return request<{items: ApiBanner[]}>('/marketing/banners?locale='+locale, {}, locale).then(r => r.items || []) }
export function getWhatsAppContact(locale: 'en'|'fr') { return request<{url: string | null}>('/marketing/whatsapp', {}, locale).then(r => r.url || null) }
export function subscribeNewsletter(email: string, locale: 'en'|'fr') { return request('/marketing/newsletter-consent', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({email, locale, consent:true})}, locale) }
export function getPublishedReviews(productId: string, locale: 'en'|'fr') { return request<{items:{id:string; rating:number; title?:string|null; body:string}[]}>(`/products/${encodeURIComponent(productId)}/reviews`, {}, locale).then(r => r.items || []) }
export function userFacingError(error: unknown, locale: 'en'|'fr') {
  if (error instanceof ApiError) return error.message
  return locale === 'fr' ? 'Une erreur est survenue. Veuillez réessayer.' : 'Something went wrong. Please try again.'
}

