import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render } from '@testing-library/react'
import ImageCarousel from './ImageCarousel.jsx'

// The photos of the carousel use the smaller copies of an upload (srcset, size, colour while loading); old photos are drawn as before.
const UUID = '0123456789abcdef0123456789abcdef'
const META = { w: 1200, h: 800, v: [[640, `/uploads/${UUID}-640.webp`], [1024, `/uploads/${UUID}-1024.webp`]], c: '#445566', q: 'data:image/webp;base64,AAAA' }
vi.mock('../content/LandingContentContext', () => ({ useLandingContent: () => ({ content: { imageMeta: { [UUID]: META } }, isEditMode: false }) }))
vi.mock('../i18n/I18nContext', () => ({ useI18n: () => ({ language: 'es', t: (key) => key }) }))

afterEach(cleanup)

describe('ImageCarousel', () => {
  it('an upload with copies gets srcset, sizes, width and height, and its colour while it loads', () => {
    const { container } = render(<ImageCarousel items={[{ image: `/uploads/${UUID}.webp`, caption: 'Sala' }]} />)
    const img = container.querySelector('img')
    expect(img.getAttribute('srcset')).toContain(`${UUID}-640.webp 640w`)
    expect(img.getAttribute('srcset')).toContain(`${UUID}.webp 1200w`)
    expect(img.getAttribute('sizes')).toBe('(min-width: 768px) 50vw, 100vw')
    expect([img.getAttribute('width'), img.getAttribute('height')]).toEqual(['1200', '800'])
    expect(img.style.backgroundColor).toBe('rgb(68, 85, 102)')
    expect(img.getAttribute('loading')).toBe('lazy')
  })

  it('an old photo without copies is drawn as before (no srcset, no size)', () => {
    const { container } = render(<ImageCarousel items={[{ image: '/uploads/old-photo.jpg', caption: 'Sala' }]} />)
    const img = container.querySelector('img')
    expect(img.getAttribute('srcset')).toBeNull()
    expect(img.getAttribute('width')).toBeNull()
    expect(img.getAttribute('src')).toContain('/uploads/old-photo.jpg')
  })
})
