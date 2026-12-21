/* eslint-disable react-hooks/static-components -- these display-only fragments use state owned by CheckoutFlow. */
import { useRef, useState, type FormEvent } from 'react'
import type { Language } from './App'
import type { Product } from './catalogueData'
import './CheckoutFlow.css'

type BagLine = { productId: string; colour?: string; size?: string; quantity: number }
type Fulfilment = 'delivery' | 'pickup'
type DeliveryChoice = 'standard' | 'quote'
type Contact = { name: string; phone: string; email: string; fulfilment: Fulfilment; deliveryChoice: DeliveryChoice; city: string; neighbourhood: string; address: string; landmark: string; instructions: string; pickupPoint: string }
type DemoOrder = { reference: string; contact: Contact; lines: BagLine[]; subtotal: number; discount: number; deliveryFee: number; total: number; paymentMethod: 'mtn' | 'orange' | 'cod'; paymentStatus: string; orderStatus: string; fulfilmentStatus?: string; transactionReference?: string; evidenceName?: string; submittedAmount?: number; createdAt: string }
type Props = { path: string; products: Product[]; language: Language; navigate: (path: string) => void }

const BAG_KEY = 'heinrich-demo-bag'
const ORDERS_KEY = 'heinrich-demo-orders'
const DRAFT_KEY = 'heinrich-demo-checkout-draft'
const PROMO_KEY = 'heinrich-demo-promo'
const ADMIN_SETTINGS_KEY = 'heinrich-demo-admin-settings-v1'

function readSession<T>(key: string, fallback: T): T {
  try { const value = sessionStorage.getItem(key); return value ? JSON.parse(value) as T : fallback } catch { return fallback }
}
function availablePaymentMethods() { const all = [['mtn', 'MTN Mobile Money'], ['orange', 'Orange Money'], ['cod', 'Cash on Delivery']] as const; try { const settings = JSON.parse(sessionStorage.getItem(ADMIN_SETTINGS_KEY) || 'null') as { checkout?: { mtn?: boolean; orange?: boolean; cod?: boolean } } | null; return all.filter(([key]) => settings?.checkout?.[key] !== false) } catch { return all } }
function money(amount: number, language: Language) { return `${Math.round(amount).toLocaleString(language === 'fr' ? 'fr-FR' : 'en-CA')} FCFA` }
function available(line: BagLine) { return !(line.productId === 'blazer' && line.colour === 'Navy' && line.size === 'L') }
function localizedName(product: Product, language: Language) { return language === 'fr' ? product.french : product.name }
function createDemoReference() { return `HF-DEMO-${crypto.randomUUID().slice(0, 8).toUpperCase()}` }

export default function CheckoutFlow({ path, products, language, navigate }: Props) {
  const tx = (english: string, french: string) => language === 'fr' ? french : english
  const [bag, setBag] = useState<BagLine[]>(() => readSession(BAG_KEY, []))
  const [orders, setOrders] = useState<DemoOrder[]>(() => readSession(ORDERS_KEY, []))
  const [draft, setDraft] = useState<Contact>(() => readSession(DRAFT_KEY, { name: '', phone: '', email: '', fulfilment: 'delivery', deliveryChoice: 'standard', city: 'Buea (demo)', neighbourhood: '', address: '', landmark: '', instructions: '', pickupPoint: 'Sample pickup point (demo)' }))
  const [promoText, setPromoText] = useState('')
  const [promo, setPromo] = useState<{ code: string; state: 'accepted' | 'rejected'; kind?: 'percentage' | 'fixed'; value?: number } | null>(() => readSession(PROMO_KEY, null))
  const [quoteRequested, setQuoteRequested] = useState(false)
  const [paymentMethod, setPaymentMethod] = useState<'mtn' | 'orange' | 'cod'>(() => availablePaymentMethods()[0]?.[0] || 'cod')
  const [transactionReference, setTransactionReference] = useState('')
  const [submittedAmount, setSubmittedAmount] = useState('')
  const [evidence, setEvidence] = useState<File | null>(null)
  const [lookupReference, setLookupReference] = useState('')
  const [lookupContact, setLookupContact] = useState('')
  const [lookupOrder, setLookupOrder] = useState<DemoOrder | null>(null)
  const [lookupError, setLookupError] = useState('')
  const [message, setMessage] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const submitLock = useRef(false)

  const byId = (id: string) => products.find((product) => product.id === id)
  const bagLines = bag.map((line) => ({ line, product: byId(line.productId) })).filter((entry): entry is { line: BagLine; product: Product } => Boolean(entry.product))
  const availableLines = bagLines.filter(({ line }) => available(line))
  const hasUnavailable = availableLines.length !== bagLines.length
  const subtotal = availableLines.reduce((sum, { line, product }) => sum + product.price * line.quantity, 0)
  const promoRules = readSession<{ code: string; kind: 'percentage' | 'fixed'; value: number; starts: string; ends: string; active: boolean }[]>('heinrich-demo-promotions-v1', [{ code: 'DEMO10', kind: 'percentage', value: 10, starts: '', ends: '', active: true }])
  const today = new Date().toISOString().slice(0, 10)
  const automaticRule = promoRules.find(rule => rule.active && !rule.code && (!rule.starts || rule.starts <= today) && (!rule.ends || rule.ends >= today))
  const discountRule = promo?.state === 'accepted' ? promo : automaticRule
  const discountValue = discountRule?.value ?? (discountRule?.code === 'DEMO10' ? 10 : 0)
  const discount = discountRule ? Math.min(subtotal, discountRule.kind === 'percentage' ? Math.round(subtotal * discountValue / 100) : discountValue) : 0
  const merchandiseTotal = subtotal - discount
  const deliveryFee = draft.fulfilment === 'delivery' && draft.deliveryChoice === 'standard' ? 2500 : 0
  const quotePending = draft.fulfilment === 'delivery' && draft.deliveryChoice === 'quote'
  const total = merchandiseTotal + deliveryFee

  const persistBag = (next: BagLine[]) => { setBag(next); sessionStorage.setItem(BAG_KEY, JSON.stringify(next)) }
  const changeQuantity = (key: BagLine, delta: number) => persistBag(bag.map((line) => line.productId === key.productId && line.colour === key.colour && line.size === key.size ? { ...line, quantity: Math.max(1, line.quantity + delta) } : line))
  const removeLine = (key: BagLine) => persistBag(bag.filter((line) => !(line.productId === key.productId && line.colour === key.colour && line.size === key.size)))
  const updateDraft = (key: keyof Contact, value: string) => {
    const next = { ...draft, [key]: value }
    setDraft(next); sessionStorage.setItem(DRAFT_KEY, JSON.stringify(next))
    if (key === 'deliveryChoice') setQuoteRequested(false)
  }
  const applyPromo = (event: FormEvent) => {
    event.preventDefault()
    const code = promoText.trim().toUpperCase()
    const today = new Date().toISOString().slice(0, 10)
    const rules = readSession<{ code: string; kind: 'percentage' | 'fixed'; value: number; starts: string; ends: string; active: boolean }[]>('heinrich-demo-promotions-v1', [{ code: 'DEMO10', kind: 'percentage', value: 10, starts: '', ends: '', active: true }])
    const rule = rules.find(item => item.code.toUpperCase() === code && item.active && (!item.starts || item.starts <= today) && (!item.ends || item.ends >= today))
    const result = rule ? { code, state: 'accepted' as const, kind: rule.kind, value: rule.value } : { code, state: 'rejected' as const }
    setPromo(result); sessionStorage.setItem(PROMO_KEY, JSON.stringify(result))
  }
  const loadSampleBag = (unavailableSample = false) => {
    const sample: BagLine[] = unavailableSample
      ? [{ productId: 'blazer', colour: 'Navy', size: 'L', quantity: 1 }]
      : [{ productId: 'blazer', colour: 'Navy', size: 'M', quantity: 1 }, { productId: 'bag', quantity: 1 }]
    persistBag(sample); setPromo(null); sessionStorage.removeItem(PROMO_KEY)
  }
  const proceedToPayment = (event: FormEvent) => {
    event.preventDefault()
    if (hasUnavailable || !availableLines.length) { setMessage('Review item availability in your bag before continuing.'); return }
    if (!draft.name.trim() || !draft.phone.trim()) { setMessage('Enter your name and phone number to continue.'); return }
    if (draft.fulfilment === 'delivery' && (!draft.neighbourhood.trim() || !draft.address.trim())) { setMessage('Enter a neighbourhood and delivery address to continue.'); return }
    if (quotePending) { setMessage('Payment is unavailable while your delivery quote is pending.'); return }
    setMessage(''); navigate('/checkout/payment')
  }
  const submitOrder = async (event: FormEvent) => {
    event.preventDefault()
    if (submitLock.current || submitting) return
    if (hasUnavailable || quotePending || !availableLines.length) { setMessage('Resolve stock and delivery before placing an order.'); return }
    if (!draft.name.trim() || !draft.phone.trim() || (draft.fulfilment === 'delivery' && (!draft.neighbourhood.trim() || !draft.address.trim()))) { setMessage('Complete the required checkout contact and delivery fields first.'); navigate('/checkout'); return }
    if (paymentMethod !== 'cod' && (!transactionReference.trim() || !evidence)) { setMessage('Enter the transaction reference and attach the payment screenshot.'); return }
    submitLock.current = true; setSubmitting(true); setMessage('')
    try {
      await new Promise((resolve) => window.setTimeout(resolve, 350))
      // Simulated development response. This never calls a payment provider or sends the evidence file.
      const reference = createDemoReference()
      const order: DemoOrder = {
        reference, contact: draft, lines: availableLines.map(({ line }) => line), subtotal, discount, deliveryFee, total, paymentMethod,
        paymentStatus: paymentMethod === 'cod' ? 'Payment Due on Delivery' : 'Awaiting Payment Verification',
        orderStatus: paymentMethod === 'cod' ? 'Awaiting Order Acceptance' : 'Order Received',
        transactionReference: paymentMethod === 'cod' ? undefined : transactionReference.trim(),
        submittedAmount: paymentMethod === 'cod' ? undefined : Number(submittedAmount || total),
        evidenceName: paymentMethod === 'cod' ? undefined : evidence?.name,
        createdAt: new Date().toISOString(),
      }
      const next = [order, ...orders]
      sessionStorage.setItem(ORDERS_KEY, JSON.stringify(next)); sessionStorage.removeItem(BAG_KEY); sessionStorage.removeItem(PROMO_KEY); sessionStorage.removeItem(DRAFT_KEY)
      setOrders(next); setBag([]); setPromo(null); navigate(`/order-confirmation/${encodeURIComponent(reference)}`)
    } catch {
      setMessage('The demo order could not be saved. No order reference was created; you can retry safely.')
    } finally { setSubmitting(false); submitLock.current = false }
  }
  const lookup = (event: FormEvent) => {
    event.preventDefault()
    const currentOrders = readSession<DemoOrder[]>(ORDERS_KEY, [])
    setOrders(currentOrders)
    const normalizedReference = lookupReference.trim().toUpperCase()
    const contact = lookupContact.trim().toLowerCase()
    const found = currentOrders.find((order) => order.reference.toUpperCase() === normalizedReference && (order.contact.email.trim().toLowerCase() === contact || order.contact.phone.replace(/\D/g, '') === lookupContact.replace(/\D/g, '')))
    setLookupOrder(found || null); setLookupError(found ? '' : 'We couldn’t find an order with those details. Check your reference and checkout contact, then try again.')
  }
  const fmtStatus = (order: DemoOrder) => ({ payment: order.paymentStatus, order: order.orderStatus })
  const OrderLines = ({ lines }: { lines: BagLine[] }) => <div className="flow-lines">{lines.map((line, index) => { const product = byId(line.productId); if (!product) return null; const stock = available(line); return <div className="flow-line" key={`${line.productId}-${line.colour}-${line.size}-${index}`}><img src={product.image} alt={product.alt}/><div className="flow-line-info"><strong>{localizedName(product, language)}</strong><span>{line.colour && `${line.colour}${line.size ? ` / ${line.size}` : ''}`}</span><span className={`flow-condition ${product.condition === 'Second-hand' ? 'used' : ''}`}>{product.condition}</span>{!stock && <span className="flow-stock unavailable">Out of stock — excluded from merchandise total</span>}</div><span className="flow-line-qty">Qty: {line.quantity}</span><strong className="flow-line-total">{money(product.price * line.quantity, language)}</strong></div> })}</div>
  const Totals = ({ order }: { order?: DemoOrder }) => {
    const valueSubtotal = order?.subtotal ?? subtotal; const valueDiscount = order?.discount ?? discount; const valueDelivery = order?.deliveryFee ?? deliveryFee; const valueTotal = order?.total ?? total
    return <div className="flow-totals"><div><span>{tx('Merchandise subtotal', 'Sous-total des articles')}</span><strong>{money(valueSubtotal, language)}</strong></div>{valueDiscount > 0 && <div className="discount-line"><span>{tx('Promo discount', 'Réduction promotionnelle')}</span><strong>− {money(valueDiscount, language)}</strong></div>}<div><span>{tx('Delivery fee', 'Frais de livraison')}</span><strong>{quotePending && !order ? tx('Quote required', 'Devis requis') : valueDelivery ? money(valueDelivery, language) : '—'}</strong></div><div className="grand-total"><span>{quotePending && !order ? tx('Total pending quote', 'Total en attente du devis') : tx('Order total', 'Total de la commande')}</span><strong>{quotePending && !order ? 'Pending' : money(valueTotal, language)}</strong></div></div>
  }
  const FlowMessage = () => message ? <p className="flow-message" role="status">{message}</p> : null
  if (path === '/bag') return <main className="content-page flow-page"><div className="flow-heading"><div><p className="eyebrow">SIMULATED CHECKOUT</p><h1>{tx('Your Bag', 'Votre panier')}</h1><p>{bagLines.length} {bagLines.length === 1 ? 'item' : 'items'}</p></div><FlowSteps active="bag"/></div>{bagLines.length === 0 ? <section className="flow-empty"><span aria-hidden="true">♧</span><h2>{tx('Your bag is empty', 'Votre panier est vide')}</h2><p>{tx('Add a product to start a simulated checkout. Nothing here is a real order.', 'Ajoutez un article pour démarrer le paiement de démonstration. Aucun achat réel ne sera effectué.')}</p><button className="primary-button" onClick={() => navigate('/shop')}>{tx('Continue Shopping', 'Continuer les achats')}</button><div className="demo-fixture-tools"><strong>{tx('Development fixtures', 'Données de démonstration')}</strong><button className="outline-button" onClick={() => loadSampleBag()}>{tx('Load sample bag', 'Charger un panier exemple')}</button><button className="outline-button" onClick={() => loadSampleBag(true)}>{tx('Load unavailable stock example', 'Charger un exemple indisponible')}</button></div></section> : <><div className="bag-layout"><section className="bag-list">{bagLines.map(({ line, product }) => <article className={`bag-card ${!available(line) ? 'bag-card-unavailable' : ''}`} key={`${line.productId}-${line.colour}-${line.size}`}><img src={product.image} alt={product.alt}/><div className="bag-product"><a href={`/products/${product.slug}`} onClick={(e) => { e.preventDefault(); navigate(`/products/${product.slug}`) }}>{localizedName(product, language)}</a><span>{line.colour && `Colour: ${line.colour}`}{line.size && `  ·  Size: ${line.size}`}</span><span className={`flow-condition ${product.condition === 'Second-hand' ? 'used' : ''}`}>{product.condition}</span>{!available(line) && <p className="stock-warning">This variation is unavailable in the demo stock fixture and is excluded from the subtotal.</p>}<div className="bag-controls"><div className="quantity-control" aria-label={`Quantity for ${localizedName(product, language)}`}><button aria-label="Decrease quantity" onClick={() => changeQuantity(line, -1)}>−</button><output>{line.quantity}</output><button aria-label="Increase quantity" onClick={() => changeQuantity(line, 1)}>+</button></div><button className="remove-line" onClick={() => removeLine(line)}>{tx('Remove', 'Retirer')}</button></div></div><div className="bag-prices"><span>{tx('Unit price', 'Prix unitaire')}</span><strong>{money(product.price, language)}</strong><span>{tx('Line total', 'Total de la ligne')}</span><strong>{money(product.price * line.quantity, language)}</strong></div></article>)}<button className="outline-button continue-link" onClick={() => navigate('/shop')}>← Continue Shopping</button></section><aside className="summary-card"><h2>{tx('Order Summary', 'Récapitulatif de commande')}</h2><form className="promo-form" onSubmit={applyPromo}><label htmlFor="promo-code">{tx('Promo code', 'Code promotionnel')} <small>({tx('development fixture', 'démonstration')})</small></label><div><input id="promo-code" value={promoText} onChange={(e) => setPromoText(e.target.value)} placeholder="Enter demo code"/><button className="outline-button">Apply</button></div></form>{promo && <p className={`promo-state ${promo.state}`}>{promo.state === 'accepted' ? `${promo.code} accepted — ${money(discount, language)} discount.` : `${promo.code || 'Promo code'} rejected or expired in the demo fixture.`}</p>}<Totals/><p className="summary-note">Delivery will be determined during checkout. Demo figures only.</p><button className="primary-button full-button" disabled={!availableLines.length || hasUnavailable} onClick={(e) => { e.preventDefault(); if (hasUnavailable) setMessage('Remove unavailable items before checkout.'); else if (availableLines.length) navigate('/checkout') }}>{tx('Proceed to Checkout', 'Passer à la caisse')}</button>{hasUnavailable && <p className="stock-warning">Remove unavailable items to continue.</p>}<FlowMessage/></aside></div></>}</main>

  if (path === '/checkout') return <main className="content-page flow-page"><div className="flow-heading"><div><p className="eyebrow">GUEST CHECKOUT · SIMULATED</p><h1>{tx('Checkout', 'Commande')}</h1></div><FlowSteps active="checkout"/></div><form className="checkout-layout" onSubmit={proceedToPayment}><section className="checkout-forms"><fieldset className="flow-panel"><legend>{tx('Contact Information', 'Coordonnées')}</legend><div className="field-grid"><label>{tx('Full name', 'Nom complet')} <b>*</b><input autoComplete="name" required value={draft.name} onChange={(e) => updateDraft('name', e.target.value)}/></label><label>{tx('Phone number', 'Téléphone')} <b>*</b><input type="tel" autoComplete="tel" required value={draft.phone} onChange={(e) => updateDraft('phone', e.target.value)}/></label><label>{tx('Email address', 'Adresse e-mail')} <small>({tx('optional', 'facultatif')})</small><input type="email" autoComplete="email" value={draft.email} onChange={(e) => updateDraft('email', e.target.value)}/></label></div></fieldset><fieldset className="flow-panel fulfilment-panel"><legend>{tx('Fulfilment Method', 'Mode de livraison')}</legend><div className="fulfilment-options"><label className={draft.fulfilment === 'delivery' ? 'chosen' : ''}><input type="radio" name="fulfilment" checked={draft.fulfilment === 'delivery'} onChange={() => updateDraft('fulfilment', 'delivery')}/><span><strong>{tx('Home Delivery', 'À domicile')}</strong><small>Deliver to an address in Cameroon. Demo only.</small></span></label><label className={draft.fulfilment === 'pickup' ? 'chosen' : ''}><input type="radio" name="fulfilment" checked={draft.fulfilment === 'pickup'} onChange={() => updateDraft('fulfilment', 'pickup')}/><span><strong>{tx('Pickup', 'Retrait')}</strong><small>Choose a configured location when service data is available.</small></span></label></div>{draft.fulfilment === 'delivery' ? <div className="field-grid delivery-fields"><label>{tx('Service area', 'Zone de livraison')} <b>*</b><select value={draft.deliveryChoice} onChange={(e) => updateDraft('deliveryChoice', e.target.value)}><option value="standard">Standard demo area (sample fee)</option><option value="quote">Manual quote area (quote required)</option></select></label><label>{tx('City / locality', 'Ville / localité')} <b>*</b><input value={draft.city} onChange={(e) => updateDraft('city', e.target.value)}/></label><label>{tx('Neighbourhood', 'Quartier')} <b>*</b><input required value={draft.neighbourhood} onChange={(e) => updateDraft('neighbourhood', e.target.value)}/></label><label className="span-two">{tx('Delivery address', 'Adresse de livraison')} <b>*</b><input required value={draft.address} onChange={(e) => updateDraft('address', e.target.value)}/></label><label>{tx('Landmark', 'Point de repère')} <small>({tx('optional', 'facultatif')})</small><input value={draft.landmark} onChange={(e) => updateDraft('landmark', e.target.value)}/></label><label>{tx('Delivery instructions', 'Instructions de livraison')} <small>({tx('optional', 'facultatif')})</small><input value={draft.instructions} onChange={(e) => updateDraft('instructions', e.target.value)}/></label>{quotePending && <div className="quote-panel" role="status"><strong>Delivery quote required</strong><p>Payment stays locked until the delivery fee is returned, accepted, and the total is confirmed.</p><button type="button" className="outline-button" onClick={() => setQuoteRequested(true)}>Request demo quote</button>{quoteRequested && <span className="pending-label">Quote request pending — no fee or total has been confirmed.</span>}</div>}</div> : <div className="pickup-note"><label>Pickup location <select value={draft.pickupPoint} onChange={(e) => updateDraft('pickupPoint', e.target.value)}><option>Sample pickup point (demo only)</option></select></label><p>Pickup point availability and address require the store service; no real location is configured.</p></div>}</fieldset></section><aside className="summary-card checkout-summary"><div className="summary-title"><h2>{tx('Order Summary', 'Récapitulatif de commande')}</h2><button type="button" className="text-button" onClick={() => navigate('/bag')}>Edit Bag</button></div><OrderLines lines={availableLines.map(({ line }) => line)}/><Totals/><p className="summary-note">Prices and delivery figures are simulated development data.</p><button className="primary-button full-button" type="submit" disabled={hasUnavailable || !availableLines.length || quotePending}>Continue to Payment →</button>{quotePending && <p className="stock-warning">Payment is unavailable until the quote is accepted and the total is confirmed.</p>}<FlowMessage/></aside></form></main>

  if (path === '/checkout/payment') return <main className="content-page flow-page"><div className="flow-heading"><div><p className="eyebrow">GUEST CHECKOUT · SIMULATED</p><h1>{tx('Payment', 'Paiement')}</h1></div><FlowSteps active="payment"/></div>{quotePending ? <section className="quote-blocked" role="alert"><h2>{tx('Delivery quote required', 'Devis de livraison requis')}</h2><p>Payment is blocked until a quote is accepted and the order total is confirmed.</p><button className="outline-button" onClick={() => navigate('/checkout')}>Return to Checkout</button></section> : <form className="payment-layout" onSubmit={submitOrder}><section className="payment-methods"><fieldset className="flow-panel"><legend>{tx('Payment Method', 'Mode de paiement')}</legend><div className="payment-options">{availablePaymentMethods().map(([value, label]) => <label className={paymentMethod === value ? 'chosen' : ''} key={value}><input type="radio" name="payment" checked={paymentMethod === value} onChange={() => setPaymentMethod(value)}/><span>{label}</span></label>)}</div></fieldset>{paymentMethod === 'cod' ? <section className="flow-panel instruction-panel"><h2>{tx('Cash on Delivery', 'À la livraison')}</h2><p>Payment is due on delivery after the store accepts the order. This is a simulated state; no real order will be sent.</p></section> : <section className="flow-panel instruction-panel"><h2>{tx('Payment Instructions', 'Instructions de paiement')}</h2><p>Use the configured provider instructions to transfer only when they are available. No recipient name, phone number, or real payment instruction is configured in this demo.</p><div className="demo-amount"><span>Demo amount to transfer</span><strong>{money(total, language)}</strong></div><h3>{tx('Payment Evidence', 'Justificatif de paiement')}</h3><label>{tx('Submitted amount (FCFA)', 'Montant d?clar? (FCFA)')} <b>*</b><input required type="number" min="0" value={submittedAmount || String(total)} onChange={(e) => setSubmittedAmount(e.target.value)}/></label><label>{tx('Transaction reference', 'Référence de transaction')} <b>*</b><input required value={transactionReference} onChange={(e) => setTransactionReference(e.target.value)} placeholder="Enter the provider reference"/></label><label>{tx('Payment screenshot', 'Capture du paiement')} <b>*</b><input required type="file" accept="image/*" onChange={(e) => setEvidence(e.target.files?.[0] || null)}/></label><small className="local-file-note">The file stays in this browser session. The demo does not upload it or initiate a transfer.</small></section>}</section><aside className="summary-card payment-summary"><h2>{tx('Order Review', 'Vérification de la commande')}</h2><div className="contact-review"><strong>{draft.name}</strong><span>{draft.phone}</span>{draft.email && <span>{draft.email}</span>}<strong>{draft.fulfilment === 'delivery' ? 'Home Delivery' : 'Pickup'} · {draft.fulfilment === 'delivery' ? draft.city : draft.pickupPoint}</strong>{draft.fulfilment === 'delivery' && <span>{draft.neighbourhood}, {draft.address}</span>}</div><OrderLines lines={availableLines.map(({ line }) => line)}/><Totals/><p className="summary-note">{paymentMethod === 'cod' ? 'Cash is due only after order acceptance and on delivery.' : 'Order status remains pending manual payment verification.'}</p><button className="primary-button full-button" disabled={submitting || hasUnavailable || (paymentMethod !== 'cod' && (!transactionReference.trim() || !evidence))}>{submitting ? 'Submitting demo order…' : paymentMethod === 'cod' ? 'Place Demo Order →' : 'Submit Demo Order for Verification →'}</button><FlowMessage/></aside></form>}</main>

  if (path.startsWith('/order-confirmation/')) {
    const reference = decodeURIComponent(path.split('/').pop() || '')
    const order = orders.find((entry) => entry.reference === reference)
    return <main className="content-page flow-page confirmation-page">{!order ? <section className="flow-empty"><h1>Order confirmation unavailable</h1><p>This demo order is only visible in the browser session where it was created.</p><button className="primary-button" onClick={() => navigate('/shop')}>{tx('Continue Shopping', 'Continuer les achats')}</button></section> : <><h1>{tx('Order Received', 'Commande reçue')}</h1><div className="confirmation-layout"><section><div className="received-panel"><span>✓</span><div><h2>{tx('Order received', 'Commande reçue')}</h2><p>Demo response received. No real order was submitted.</p></div></div><div className="status-card"><div><strong>{tx('Order reference', 'Référence de commande')}</strong><b>{order.reference}</b></div><div><strong>{tx('Payment status', 'Statut du paiement')}</strong><span className="status-pill pending">{order.paymentStatus}</span></div><div><strong>{tx('Order status', 'Statut de la commande')}</strong><span className="status-pill">{order.orderStatus}</span></div>{order.fulfilmentStatus && <div><strong>Fulfilment status</strong><span className="status-pill">{order.fulfilmentStatus}</span></div>}</div><section className="next-steps"><h2>What Happens Next</h2><p>{order.paymentMethod === 'cod' ? 'The demo order awaits store acceptance. Payment is due only on delivery after acceptance.' : 'The demo payment evidence is awaiting manual verification. The order is not marked paid.'}</p><button className="primary-button" onClick={() => navigate('/track-order')}>Track Order →</button><button className="outline-button" onClick={() => navigate('/shop')}>{tx('Continue Shopping', 'Continuer les achats')}</button></section></section><aside className="summary-card"><h2>{tx('Order Summary', 'Récapitulatif de commande')}</h2><OrderLines lines={order.lines}/><Totals order={order}/><h3>Fulfilment</h3><p>{order.contact.fulfilment === 'delivery' ? `${order.contact.city} · ${order.contact.neighbourhood}` : order.contact.pickupPoint}</p></aside></div></>}</main>
  }

  if (path === '/track-order') return <main className="content-page flow-page track-page"><p className="eyebrow">GUEST ORDER LOOKUP · SIMULATED</p><h1>{tx('Find My Order', 'Retrouver ma commande')}</h1><p className="track-intro">Enter your order reference and the checkout email or phone number. This demo only looks up orders created in this browser session.</p><form className="track-form" onSubmit={lookup}><label>{tx('Order reference', 'Référence de commande')}<input required autoComplete="off" value={lookupReference} onChange={(e) => setLookupReference(e.target.value)}/></label><label>{tx('Email address or phone number', 'Adresse e-mail ou téléphone')}<input required autoComplete="off" value={lookupContact} onChange={(e) => setLookupContact(e.target.value)}/></label><button className="primary-button">{tx('Continue', 'Continuer')}</button></form>{lookupError && <p className="lookup-error" role="alert">{lookupError}</p>}{lookupOrder && <section className="lookup-result"><h2>Order {lookupOrder.reference}</h2><div className="status-card"><div><strong>{tx('Order status', 'Statut de la commande')}</strong><span className="status-pill">{fmtStatus(lookupOrder).order}</span></div><div><strong>{tx('Payment status', 'Statut du paiement')}</strong><span className="status-pill pending">{fmtStatus(lookupOrder).payment}</span></div><div><strong>Fulfilment status</strong><span>{lookupOrder.fulfilmentStatus || 'Preparing'}</span></div><div><strong>{tx('Payment method', 'Mode de paiement')}</strong><span>{lookupOrder.paymentMethod === 'mtn' ? 'MTN Mobile Money' : lookupOrder.paymentMethod === 'orange' ? 'Orange Money' : 'Cash on Delivery'}</span></div></div><h3>Order Progress</h3><ol className="order-progress"><li className="current"><b>{lookupOrder.orderStatus}</b><span>Order status</span></li><li className="current"><b>{lookupOrder.fulfilmentStatus || 'Preparing'}</b><span>Fulfilment status</span></li><li><b>{lookupOrder.paymentStatus}</b><span>Payment status</span></li></ol><OrderLines lines={lookupOrder.lines}/><Totals order={lookupOrder}/></section>}</main>

  return <main className="content-page flow-page"><h1>Checkout flow not found</h1><button className="primary-button" onClick={() => navigate('/bag')}>Open Bag</button></main>
}

function FlowSteps({ active }: { active: 'bag' | 'checkout' | 'payment' }) {
  const steps = ['bag', 'checkout', 'payment'] as const
  return <ol className="flow-steps" aria-label="Checkout progress">{steps.map((step, index) => <li className={steps.indexOf(active) >= index ? 'active' : ''} key={step}><span>{index + 1}</span>{step === 'bag' ? 'Bag' : step === 'checkout' ? 'Checkout' : 'Payment'}</li>)}</ol>
}
