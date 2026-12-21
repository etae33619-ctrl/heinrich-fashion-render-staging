import { useCallback, useEffect, useState, type FormEvent } from 'react'
import type { Language } from './App'
import './AdminPortal.css'

type Staff = { id: string; email: string; role: 'owner' | 'manager'; permissions: string[]; totp_enabled: boolean }
type AuthState = { state: 'signed_out' | 'active' | 'factor_required' | 'setup_required'; staff?: Staff; csrf_token?: string }
type Variant = { id: string; sku: string; options: Record<string, string>; price: string; currency: string; quantity_on_hand: number | null; quantity_reserved: number | null }
type Product = { id: string; slug: string; name: string; description?: string | null; condition?: string | null; status: string; category_slug?: string | null; variants: Variant[] }
type Stock = { product_id: string; product_name: string; status: string; variant_id: string; sku: string; options: Record<string, string>; quantity_on_hand: number | null; quantity_reserved: number | null; available: number | null }
type ModulePayload = { items?: unknown[]; [key: string]: unknown }

async function api<T>(path: string, csrf: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api/v1${path}`, { ...init, credentials: 'same-origin', headers: {
    Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}),
    ...(csrf && init.method && init.method !== 'GET' ? { 'X-CSRF-Token': csrf } : {}), ...init.headers,
  } })
  const body = await response.json().catch(() => null) as { error?: { message?: string }; request_id?: string } | null
  if (!response.ok) throw new Error(`${body?.error?.message || `Request failed (${response.status})`}${body?.request_id ? ` · ${body.request_id}` : ''}`)
  return body as T
}

const routes: { label: string; path: string; permission: string; coverage: string; endpoint?: string }[] = [
  { label: 'Dashboard', path: '/admin/dashboard', permission: 'dashboard.read', endpoint: '/staff/dashboard/metrics', coverage: 'Dashboard metrics route exists; role scopes follow the API grant.' },
  { label: 'Products', path: '/admin/products', permission: 'catalogue.read', coverage: 'Connected to live product list/create/publish routes.' },
  { label: 'Categories', path: '/admin/categories', permission: 'catalogue.read', endpoint: '/staff/catalog/categories', coverage: 'Live category list/create/update routes.' },
  { label: 'Brands', path: '/admin/brands', permission: 'catalogue.read', endpoint: '/staff/catalog/brands', coverage: 'Live brand list/create/update routes.' },
  { label: 'Collections', path: '/admin/collections', permission: 'catalogue.read', endpoint: '/staff/catalog/collections', coverage: 'Live collection membership list/create/update routes; featured placement is not modelled.' },
  { label: 'Inventory', path: '/admin/inventory', permission: 'inventory.read', coverage: 'Connected to live stock and adjustment history routes.' },
  { label: 'Orders', path: '/admin/orders', permission: 'orders.read', coverage: 'Order state and staff order mutation API is not implemented.' },
  { label: 'Payments', path: '/admin/payments', permission: 'payments.verify', coverage: 'Payment evidence/verification workflow is not implemented.' },
  { label: 'Delivery', path: '/admin/delivery', permission: 'fulfilment.manage', coverage: 'Fulfilment transition API is not implemented.' },
  { label: 'Returns & refunds', path: '/admin/returns', permission: 'refunds.manage', coverage: 'Return and payout workflow is not implemented.' },
  { label: 'Customers', path: '/admin/customers', permission: 'customers.read', coverage: 'Customer identity and staff customer reads are not implemented.' },
  { label: 'Reviews', path: '/admin/reviews', permission: 'review.moderate', endpoint: '/staff/reviews?status=pending', coverage: 'Staff moderation list and decision routes are connected.' },
  { label: 'Product requests', path: '/admin/requests', permission: 'product_request.read', endpoint: '/staff/product-requests', coverage: 'Staff list/reply/spam routes exist; this screen currently reads the staff queue.' },
  { label: 'Banners', path: '/admin/marketing/banners', permission: 'marketing.manage', endpoint: '/staff/marketing/banners', coverage: 'Staff banner read/create/update routes.' },
  { label: 'Promotions', path: '/admin/marketing/promotions', permission: 'marketing.manage', endpoint: '/staff/marketing/promotions', coverage: 'Staff promotion read/create/update routes.' },
  { label: 'Newsletter', path: '/admin/marketing/subscribers', permission: 'marketing.consent.read', endpoint: '/staff/newsletter-consents', coverage: 'Consent list is permission scoped.' },
  { label: 'Reports', path: '/admin/reports', permission: 'reports.products.read', coverage: 'Scoped export job routes exist; UI download integration remains.' },
  { label: 'Finance', path: '/admin/finance', permission: 'finance.read', endpoint: '/staff/finance/metrics', coverage: 'Finance API exists and requires Owner or a granted Manager with TOTP.' },
  { label: 'Staff & permissions', path: '/admin/staff', permission: 'staff.manage', coverage: 'Staff invitation/grant/deactivation routes are not implemented.' },
  { label: 'Audit log', path: '/admin/audit', permission: 'audit.read', endpoint: '/staff/audit-records', coverage: 'Audit read API exists.' },
  { label: 'Settings', path: '/admin/settings', permission: 'settings.read', endpoint: '/staff/settings', coverage: 'Versioned settings API exists.' },
]

export default function StaffAdmin({ path, language, setLanguage, navigate }: { path: string; language: Language; setLanguage: (language: Language) => void; navigate: (path: string) => void }) {
  const [auth, setAuth] = useState<AuthState>({ state: 'signed_out' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [enrolmentUri, setEnrolmentUri] = useState('')
  const [enrolmentSecret, setEnrolmentSecret] = useState('')
  const [products, setProducts] = useState<Product[]>([])
  const [stock, setStock] = useState<Stock[]>([])
  const [modulePayload, setModulePayload] = useState<ModulePayload | null>(null)
  const [selectedVariant, setSelectedVariant] = useState('')
  const [actionResult, setActionResult] = useState('')

  const refreshAuth = useCallback(async () => {
    try { const result = await api<AuthState>('/staff/auth/session', ''); setAuth(result) }
    catch (reason) { setAuth({ state: 'signed_out' }); setError(reason instanceof Error ? reason.message : 'Session check failed') }
  }, [])
  // These effects synchronize the view with server session/data state.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void refreshAuth() }, [refreshAuth])
  useEffect(() => { if (auth.state === 'active' && path === '/admin/login') navigate(auth.staff?.role === 'manager' ? '/admin/products' : '/admin/dashboard') }, [auth.state, auth.staff?.role, path, navigate])
  useEffect(() => {
    if (auth.state !== 'active' || auth.staff?.role !== 'owner' && !auth.staff?.permissions.includes('dashboard.read')) return
    if (path === '/admin/dashboard') void api<ModulePayload>('/staff/dashboard/metrics', auth.csrf_token || '').then(setModulePayload).catch(reason => setError(String(reason)))
  }, [auth.state, auth.csrf_token, auth.staff, path])

  const loadProducts = useCallback(async () => {
    const result = await api<{ items: Product[] }>('/staff/catalog/products', auth.csrf_token || '')
    setProducts(result.items)
  }, [auth.csrf_token])
  const loadStock = useCallback(async () => {
    const result = await api<{ items: Stock[] }>('/staff/inventory/stock', auth.csrf_token || '')
    setStock(result.items)
  }, [auth.csrf_token])
  useEffect(() => {
    if (auth.state !== 'active') return
    // These calls fetch server state after navigation; state updates happen after their promises resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (path === '/admin/products') void loadProducts().catch(reason => setError(String(reason)))
    if (path === '/admin/inventory') void loadStock().catch(reason => setError(String(reason)))
  }, [auth.state, path, loadProducts, loadStock])
  useEffect(() => {
    const route = routes.find(item => item.path === path && item.endpoint)
    if (!route?.endpoint || ['/admin/dashboard', '/admin/products', '/admin/inventory'].includes(path) || auth.state !== 'active') return
    void api<ModulePayload>(route.endpoint, auth.csrf_token || '').then(setModulePayload).catch(reason => setError(String(reason)))
  }, [auth.state, auth.csrf_token, path])

  const submitLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError('')
    const values = new FormData(event.currentTarget)
    try {
      const result = await api<AuthState>('/staff/auth/login', '', { method: 'POST', body: JSON.stringify({ email: values.get('email'), password: values.get('password') }) })
      setAuth(result); navigate(result.state === 'active' ? (result.staff?.role === 'manager' ? '/admin/products' : '/admin/dashboard') : '/admin/two-factor')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Sign-in failed') }
    finally { setBusy(false) }
  }
  const startTotp = async () => {
    setBusy(true); setError('')
    try { const result = await api<{ provisioning_uri: string; secret: string }>('/staff/auth/totp/enroll', auth.csrf_token || '', { method: 'POST', body: '{}' }); setEnrolmentUri(result.provisioning_uri); setEnrolmentSecret(result.secret) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not start TOTP enrollment') }
    finally { setBusy(false) }
  }
  const verifyTotp = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError('')
    const code = new FormData(event.currentTarget).get('code')
    try { const result = await api<AuthState>('/staff/auth/totp/verify', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ code }) }); setAuth(result); navigate('/admin/dashboard') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Authenticator verification failed') }
    finally { setBusy(false) }
  }
  const signOut = async () => {
    try { await api('/staff/auth/logout', auth.csrf_token || '', { method: 'POST', body: '{}' }) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Sign-out failed'); return }
    setAuth({ state: 'signed_out' }); navigate('/admin/login')
  }
  const createProduct = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); setActionResult('')
    const form = event.currentTarget
    const data = new FormData(form)
    const variant = { sku: String(data.get('sku')), options: { colour: String(data.get('colour')), size: String(data.get('size')) }, price: String(data.get('price')), currency: 'XAF', initial_stock: Number(data.get('quantity')) }
    try {
      const product = await api<Product>('/staff/catalog/products', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ slug: data.get('slug'), name: data.get('name'), description: data.get('description'), condition: data.get('condition') || null, category_slug: data.get('category_slug') || null, variants: [variant] }) })
      if (data.get('publish') === 'yes') await api(`/staff/catalog/products/${product.id}/publish`, auth.csrf_token || '', { method: 'POST', body: '{}' })
      setActionResult(`Saved ${product.name}${data.get('publish') === 'yes' ? ' and published' : ' as draft'}.`)
      form.reset(); await loadProducts()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Product save failed') }
    finally { setBusy(false) }
  }
  const adjustStock = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); setActionResult('')
    const form = event.currentTarget
    const data = new FormData(form)
    try {
      const result = await api<{ quantity_on_hand: number }>(`/staff/inventory/variants/${selectedVariant}/adjustments`, auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ quantity_delta: Number(data.get('quantity_delta')), reason: data.get('reason') }) })
      setActionResult(`Adjustment saved. New on-hand quantity: ${result.quantity_on_hand}.`); form.reset(); await loadStock()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Stock adjustment failed') }
    finally { setBusy(false) }
  }
  const refreshModule = async () => {
    const endpoint = routes.find(item => item.path === path)?.endpoint
    if (!endpoint) return
    setBusy(true); setError('')
    try { setModulePayload(await api<ModulePayload>(endpoint, auth.csrf_token || '')) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Refresh failed') }
    finally { setBusy(false) }
  }
  const moderateReview = async (id: string, status: 'published' | 'rejected') => {
    setBusy(true); setError('')
    try { await api(`/staff/reviews/${id}`, auth.csrf_token || '', { method: 'PUT', body: JSON.stringify({ status }) }); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Review moderation failed') }
    finally { setBusy(false) }
  }
  const markRequestSpam = async (id: string) => {
    setBusy(true); setError('')
    try { await api(`/staff/product-requests/${id}/spam`, auth.csrf_token || '', { method: 'POST', body: '{}' }); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Request moderation failed') }
    finally { setBusy(false) }
  }
  const replyProductRequest = async (id: string) => {
    const body = window.prompt('Reply to this product request:')
    if (!body?.trim()) return
    setBusy(true); setError('')
    try { await api(`/staff/product-requests/${id}/replies`, auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ body }) }); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Reply failed') }
    finally { setBusy(false) }
  }
  const createBanner = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    try { await api('/staff/marketing/banners', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ title: data.get('title'), body: data.get('body') || null, locale: data.get('locale'), target_url: data.get('target_url') || null, active: data.get('active') === 'yes', sort_order: 0 }) }); form.reset(); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Banner save failed') }
    finally { setBusy(false) }
  }
  const createPromotion = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    try { await api('/staff/marketing/promotions', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ code: data.get('code'), discount_type: data.get('discount_type'), discount_value: Number(data.get('discount_value')), minimum_subtotal: Number(data.get('minimum_subtotal')), currency: 'XAF', active: data.get('active') === 'yes' }) }); form.reset(); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Promotion save failed') }
    finally { setBusy(false) }
  }
  const createExpense = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    try { await api('/staff/finance/expenses', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ category: data.get('category'), description: data.get('description'), amount: Number(data.get('amount')), currency: 'XAF', occurred_at: new Date().toISOString() }) }); form.reset(); setModulePayload(await api<ModulePayload>('/staff/finance/metrics', auth.csrf_token || '')); setActionResult('Expense recorded in PostgreSQL.') }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Expense record failed') }
    finally { setBusy(false) }
  }
  const updateSetting = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    let value: unknown = data.get('value')
    try { value = JSON.parse(String(value)) } catch { /* A plain string setting is valid. */ }
    try { await api(`/staff/settings/${encodeURIComponent(String(data.get('key')))}`, auth.csrf_token || '', { method: 'PUT', body: JSON.stringify({ value }) }); setActionResult('A new setting version was saved to PostgreSQL.'); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Setting save failed') }
    finally { setBusy(false) }
  }
  const requestExport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    try { const result = await api<{ job_id: string; status: string }>('/staff/reports', auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ category: data.get('category'), file_format: data.get('file_format') }) }); setActionResult(`Export job ${result.job_id} is ${result.status}. Run the bounded report worker to generate it.`) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Report request failed') }
    finally { setBusy(false) }
  }
  const createTaxonomy = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError(''); const form = event.currentTarget; const data = new FormData(form)
    const key = path === '/admin/categories' ? 'categories' : path === '/admin/brands' ? 'brands' : 'collections'
    const productIds = String(data.get('product_ids') || '').split(',').map(value => value.trim()).filter(Boolean)
    try { await api(`/staff/catalog/${key}`, auth.csrf_token || '', { method: 'POST', body: JSON.stringify({ slug: data.get('slug'), name: data.get('name'), active: true, ...(key === 'collections' ? { product_ids: productIds } : {}) }) }); form.reset(); await refreshModule() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Catalogue record save failed') }
    finally { setBusy(false) }
  }

  const pageTitle = routes.find(item => item.path === path)?.label || 'Admin'
  const moduleItems = Array.isArray(modulePayload?.items) ? modulePayload.items as Record<string, unknown>[] : []
  const can = (permission: string) => auth.staff?.role === 'owner' || (auth.staff?.permissions.includes(permission) ?? false)
  const notice = error && <p className="admin-error" role="alert">{error}</p>
  if (auth.state === 'signed_out' && path !== '/admin/login') return <main className="admin-auth-page"><section className="admin-card"><h1>Staff sign-in required</h1><p>Your staff session is missing or expired.</p><button className="admin-primary" onClick={() => navigate('/admin/login')}>Go to sign in</button></section></main>
  if (path === '/admin/login' && auth.state === 'signed_out') return <div className="admin-app"><header className="admin-topbar"><a className="admin-wordmark" href="/">HEINRICH FASHION · STAFF</a><select aria-label="Language" value={language} onChange={e => setLanguage(e.target.value as Language)}><option value="en">English</option><option value="fr">Français</option></select></header><main className="admin-auth-page"><section className="admin-card admin-auth-card"><h1>Staff sign in</h1><p>Sign in with your local staff account. Owner and Finance grants require authenticator-app verification.</p><form className="admin-form" onSubmit={submitLogin}><label>Staff email<input name="email" type="email" autoComplete="username" required/></label><label>Password<input name="password" type="password" autoComplete="current-password" required/></label><button className="admin-primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></form>{notice}</section></main></div>
  if (auth.state === 'setup_required' || auth.state === 'factor_required') return <div className="admin-app"><header className="admin-topbar"><a className="admin-wordmark" href="/">HEINRICH FASHION · STAFF</a></header><main className="admin-auth-page"><section className="admin-card admin-auth-card"><h1>{auth.state === 'setup_required' ? 'Set up authenticator app' : 'Verify authenticator code'}</h1><p>This pending session can only access this verification step.</p>{auth.state === 'setup_required' && !enrolmentUri && <button className="admin-primary" disabled={busy} onClick={() => void startTotp()}>Start authenticator setup</button>}{enrolmentUri && <><p>Enter this key in your authenticator app. Keep it private.</p><code>{enrolmentSecret}</code><p><small>Provisioning URI: {enrolmentUri}</small></p></>}<form className="admin-form" onSubmit={verifyTotp}><label>Six-digit code<input name="code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} required/></label><button className="admin-primary" disabled={busy || (auth.state === 'setup_required' && !enrolmentUri)}>Verify and continue</button></form>{notice}</section></main></div>
  if (auth.state !== 'active' || !auth.staff) return <main className="admin-auth-page"><section className="admin-card"><p>Checking staff session…</p>{notice}</section></main>
  const currentRoute = routes.find(item => item.path === path)
  if (currentRoute && !can(currentRoute.permission)) return <main className="admin-auth-page"><section className="admin-card"><h1>Access denied</h1><p>Your current server grants do not allow this admin action.</p><button className="admin-primary" onClick={() => navigate('/admin/products')}>Go to catalogue</button></section></main>

  return <div className="admin-app"><header className="admin-topbar"><button className="admin-menu-button" onClick={() => navigate(auth.staff?.role === 'manager' ? '/admin/products' : '/admin/dashboard')}>☰ Admin</button><a className="admin-wordmark" href="/admin/dashboard" onClick={e => { e.preventDefault(); navigate(auth.staff?.role === 'manager' ? '/admin/products' : '/admin/dashboard') }}>HEINRICH FASHION · STAFF</a><div className="admin-top-actions"><span>{auth.staff?.email} · {auth.staff?.role}</span><select aria-label="Language" value={language} onChange={e => setLanguage(e.target.value as Language)}><option value="en">English</option><option value="fr">Français</option></select><button className="admin-outline" onClick={() => void signOut()}>Sign out</button></div></header><div className="admin-layout"><aside className="admin-sidebar open" aria-label="Admin navigation">{routes.filter(item => can(item.permission)).map(item => <a key={item.path} className={path === item.path ? 'active' : ''} href={item.path} onClick={e => { e.preventDefault(); navigate(item.path) }}>{item.label}</a>)}</aside><main className="admin-main"><h1>{pageTitle}</h1>
    {path === '/admin/dashboard' && <section className="admin-card"><h2>Live dashboard metrics</h2><p>Owner TOTP: {auth.staff?.totp_enabled ? 'verified' : 'not enrolled'}.</p><pre>{JSON.stringify(modulePayload, null, 2)}</pre></section>}
    {path === '/admin/products' && <><section className="admin-card"><h2>Live product catalogue</h2><p>Product records and publication state are read from PostgreSQL. Only Owner can create or publish products.</p><div className="admin-table-wrap"><table><thead><tr><th>Product</th><th>Slug</th><th>State</th><th>Variants</th></tr></thead><tbody>{products.map(product => <tr key={product.id}><td>{product.name}</td><td>{product.slug}</td><td>{product.status}</td><td>{product.variants.map(v => `${v.sku} · ${v.price} ${v.currency}`).join(', ')}</td></tr>)}</tbody></table></div></section>{can('catalogue.write') && <section className="admin-card"><h2>Create product</h2><form className="admin-form" onSubmit={createProduct}><label>Name<input name="name" required minLength={2}/></label><label>Slug<input name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*"/></label><label>Description<textarea name="description"/></label><label>Condition<select name="condition"><option value="new">New</option><option value="second_hand">Second-hand</option></select></label><label>Category slug<input name="category_slug" defaultValue="clothing"/></label><label>Variant SKU<input name="sku" required/></label><label>Colour<input name="colour" defaultValue="Black"/></label><label>Size<input name="size" defaultValue="M"/></label><label>Price XAF<input name="price" type="number" min="0" step="1" defaultValue="10000"/></label><label>Initial stock<input name="quantity" type="number" min="0" defaultValue="1"/></label><label><input name="publish" type="checkbox" value="yes"/> Publish after create</label><button className="admin-primary" disabled={busy}>Save product</button></form></section>}</>}
    {path === '/admin/inventory' && <><section className="admin-card"><h2>Live stock balances</h2><div className="admin-table-wrap"><table><thead><tr><th>Product</th><th>SKU</th><th>Options</th><th>On hand</th><th>Reserved</th><th>Available</th><th/></tr></thead><tbody>{stock.map(row => <tr key={row.variant_id}><td>{row.product_name}</td><td>{row.sku}</td><td>{Object.values(row.options).join(' / ')}</td><td>{row.quantity_on_hand ?? 'Unknown'}</td><td>{row.quantity_reserved ?? 'Unknown'}</td><td>{row.available ?? 'Unknown'}</td><td><button className="admin-outline" onClick={() => setSelectedVariant(row.variant_id)}>Adjust</button></td></tr>)}</tbody></table></div></section>{selectedVariant && <section className="admin-card"><h2>Record stock adjustment</h2><form className="admin-form" onSubmit={adjustStock}><label>Quantity change<input name="quantity_delta" type="number" step="1" required/></label><label>Reason<input name="reason" minLength={3} maxLength={500} required/></label><button className="admin-primary" disabled={busy || !can('inventory.adjust')}>Save adjustment</button></form></section>}</>}
    {!['/admin/dashboard', '/admin/products', '/admin/inventory'].includes(path) && <section className="admin-card"><h2>{pageTitle}</h2><p>{routes.find(item => item.path === path)?.coverage || 'This screen is not connected to a backend route yet.'}</p>{modulePayload && <pre>{JSON.stringify(modulePayload, null, 2)}</pre>}{['/admin/categories', '/admin/brands', '/admin/collections'].includes(path) && can('catalogue.write') && <form className="admin-form" onSubmit={createTaxonomy}><label>Name<input name="name" required minLength={2}/></label><label>Slug<input name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*"/></label>{path === '/admin/collections' && <label>Product IDs (comma separated)<input name="product_ids"/></label>}<button className="admin-primary" disabled={busy}>Create {pageTitle.toLowerCase().slice(0, -1)}</button></form>}{path === '/admin/reviews' && moduleItems.map(row => <article className="admin-card" key={String(row.id)}><h3>{String(row.title || 'Review')} · {String(row.rating)}/5</h3><p>{String(row.body)}</p><p>Status: {String(row.status)}</p><button className="admin-primary" disabled={busy} onClick={() => void moderateReview(String(row.id), 'published')}>Publish</button><button className="admin-outline" disabled={busy} onClick={() => void moderateReview(String(row.id), 'rejected')}>Reject</button></article>)}{path === '/admin/requests' && moduleItems.map(row => <article className="admin-card" key={String(row.id)}><h3>{String(row.subject)}</h3><p>{String(row.email)} · {String(row.status)}</p><p>{String(row.message)}</p><button className="admin-primary" disabled={busy} onClick={() => void replyProductRequest(String(row.id))}>Reply</button><button className="admin-outline" disabled={busy} onClick={() => void markRequestSpam(String(row.id))}>Mark spam</button></article>)}{path === '/admin/marketing/banners' && <form className="admin-form" onSubmit={createBanner}><label>Title<input name="title" required/></label><label>Body<textarea name="body"/></label><label>Locale<select name="locale"><option value="en">English</option><option value="fr">French</option></select></label><label>Target path<input name="target_url" defaultValue="/shop"/></label><label><input type="checkbox" name="active" value="yes"/> Publish now</label><button className="admin-primary" disabled={busy}>Save banner</button></form>}{path === '/admin/marketing/promotions' && <form className="admin-form" onSubmit={createPromotion}><label>Code<input name="code" required/></label><label>Discount type<select name="discount_type"><option value="percentage">Percentage</option><option value="fixed">Fixed XAF</option></select></label><label>Value<input name="discount_value" type="number" min="0.01" step="0.01" required/></label><label>Minimum subtotal<input name="minimum_subtotal" type="number" min="0" step="1" defaultValue="0"/></label><label><input type="checkbox" name="active" value="yes" defaultChecked/> Active</label><button className="admin-primary" disabled={busy}>Save promotion</button></form>}{path === '/admin/finance' && <form className="admin-form" onSubmit={createExpense}><h3>Record expense</h3><label>Category<input name="category" required/></label><label>Description<input name="description" required minLength={2}/></label><label>Amount XAF<input name="amount" type="number" min="0.01" step="0.01" required/></label><button className="admin-primary" disabled={busy}>Record expense</button></form>}{path === '/admin/reports' && <form className="admin-form" onSubmit={requestExport}><label>Report category<select name="category">{['financial_activity','purchase_costs','expenses','inventory','stock_adjustments','products','reviews','marketing','newsletter_consents'].map(item => <option key={item}>{item}</option>)}</select></label><label>Format<select name="file_format"><option value="csv">CSV</option><option value="pdf">PDF</option></select></label><button className="admin-primary" disabled={busy}>Request export</button></form>}{path === '/admin/settings' && <form className="admin-form" onSubmit={updateSetting}><label>Setting key<input name="key" required placeholder="store_name, support_email, low_stock_threshold"/></label><label>Value<input name="value" required placeholder="JSON or plain text"/></label><button className="admin-primary" disabled={busy}>Save setting version</button></form>}<p>No demo data is shown on this live admin page.</p></section>}{actionResult && <p className="admin-alert" role="status">{actionResult}</p>}{notice}</main></div></div>
}
