import blouseImage from './assets/storefront/blouse.jpg'
import blazerImage from './assets/storefront/blazer.jpg'
import dressImage from './assets/storefront/dress.jpg'
import loafersImage from './assets/storefront/loafers.jpg'
import bagImage from './assets/storefront/bag.jpg'
import denimImage from './assets/storefront/denim.jpg'


export type Product = {
  id: string; slug: string; name: string; french: string; category: string; department: string
  condition: 'New' | 'Second-hand' | 'Not specified'; price: number; image: string; alt: string; colors: { name: string; hex: string }[]; availability?: boolean | null; conditionNotes?: string; apiVariants?: { id: string; options: Record<string, string>; available: boolean | null }[]
  collections: string[]; sizes?: string[]; currency?: string; source?: 'fixture' | 'api'; description?: string
}

// Isolated catalogue fixture: there is no product API adapter in this starter repository.
export const fixtureProducts: Product[] = [
  { id: 'blouse', slug: 'satin-wrap-blouse', name: 'Satin Wrap Blouse', french: 'Blouse cache-cÅ“ur en satin', category: 'Clothing', department: 'Women', condition: 'New', price: 28000, image: blouseImage, alt: 'Woman wearing an ivory satin wrap blouse', colors: [{ name: 'Ivory', hex: '#f4eadb' }, { name: 'Burgundy', hex: '#781e38' }], collections: ['modern-essentials'], sizes: ['S', 'M', 'L', 'XL'] },
  { id: 'blazer', slug: 'classic-tailored-blazer', name: 'Classic Tailored Blazer', french: 'Blazer classique ajustÃ©', category: 'Clothing', department: 'Men', condition: 'New', price: 68000, image: blazerImage, alt: 'Man wearing a navy tailored blazer', colors: [{ name: 'Navy', hex: '#1453ad' }, { name: 'Black', hex: '#171719' }], collections: ['modern-essentials', 'weekend-layers'], sizes: ['S', 'M', 'L', 'XL'] },
  { id: 'dress', slug: 'draped-evening-dress', name: 'Draped Evening Dress', french: 'Robe de soirÃ©e drapÃ©e', category: 'Clothing', department: 'Women', condition: 'New', price: 55000, image: dressImage, alt: 'Woman wearing a burgundy draped evening dress', colors: [{ name: 'Burgundy', hex: '#781e38' }, { name: 'Ivory', hex: '#f4eadb' }], collections: ['holiday-collection', 'evening-edit'], sizes: ['S', 'M', 'L', 'XL'] },
  { id: 'loafers', slug: 'leather-loafers', name: 'Leather Loafers', french: 'Mocassins en cuir', category: 'Shoes', department: 'Men', condition: 'New', price: 45000, image: loafersImage, alt: 'Pair of polished brown leather loafers', colors: [{ name: 'Brown', hex: '#8b4a24' }, { name: 'Black', hex: '#171719' }], collections: ['modern-essentials'] },
  { id: 'bag', slug: 'structured-leather-bag', name: 'Structured Leather Bag', french: 'Sac structurÃ© en cuir', category: 'Bags', department: 'Women', condition: 'New', price: 38000, image: bagImage, alt: 'Structured burgundy leather handbag with gold clasp', colors: [{ name: 'Burgundy', hex: '#781e38' }], collections: ['holiday-collection'] },
  { id: 'denim', slug: 'vintage-denim-jacket', name: 'Vintage Denim Jacket', french: 'Veste vintage en denim', category: 'Clothing', department: 'Men', condition: 'Second-hand', price: 22000, image: denimImage, alt: 'Man wearing a vintage blue denim jacket', colors: [{ name: 'Blue', hex: '#55789d' }], collections: ['weekend-layers'], sizes: ['S', 'M', 'L'] },
]

let activeProducts = fixtureProducts
export function setActiveProducts(next: Product[]) { activeProducts = next }
export function getActiveProducts() { return activeProducts }

export function formatProductPrice(product: Product, locale: 'en' | 'fr') {
  if (product.source !== 'api') return `${Math.round(product.price).toLocaleString(locale === 'fr' ? 'fr-FR' : 'en-CA')} FCFA`
  return new Intl.NumberFormat(locale === 'fr' ? 'fr-CM' : 'en-CM', {
    style: 'currency', currency: product.currency || 'XAF', maximumFractionDigits: 0,
  }).format(product.price)
}


// Admin demo modules intentionally remain on their isolated fixture dataset.
export const products = fixtureProducts
