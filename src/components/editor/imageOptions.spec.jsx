import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import axe from 'axe-core'
import ImageOptionsFields from './ImageOptionsFields.jsx'

afterEach(cleanup)
const IMAGE = 'https://api.example.test/uploads/0123456789abcdef0123456789abcdef.webp'

describe('ImageOptionsFields', () => {
  it('a click on the picture or the arrow keys set the focal point, and both previews follow it', () => {
    const onChange = vi.fn()
    const { container, rerender } = render(<ImageOptionsFields imageUrl={IMAGE} options={{}} onChange={onChange} />)
    const picker = screen.getByRole('slider')
    picker.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100 })
    fireEvent.click(picker, { clientX: 50, clientY: 80 })
    expect(onChange).toHaveBeenLastCalledWith('focal', { x: 25, y: 80 })
    fireEvent.keyDown(picker, { key: 'ArrowRight' })
    expect(onChange).toHaveBeenLastCalledWith('focal', { x: 55, y: 50 })
    rerender(<ImageOptionsFields imageUrl={IMAGE} options={{ focal: { x: 10, y: 90 }, grayscale: true }} onChange={onChange} />)
    const previews = [...container.querySelectorAll('figure img')]
    expect(previews).toHaveLength(2)
    for (const img of previews) {
      expect(img.style.objectPosition).toBe('10% 90%')
      expect(img.style.filter).toBe('grayscale(1)')
    }
  })

  it('warns when white text would be hard to read over a light background, and not once it is darkened enough', () => {
    const light = { w: 10, h: 10, v: [], c: '#eeeeee' }
    render(<ImageOptionsFields background imageUrl={IMAGE} meta={light} options={{ overlayOpacity: 0 }} onChange={() => {}} />)
    expect(screen.getByRole('status').textContent).toMatch(/4[.,]5:1/)
    cleanup()
    render(<ImageOptionsFields background imageUrl={IMAGE} meta={light} options={{ overlayOpacity: 0.8 }} onChange={() => {}} />)
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('a background is decorative by default; any other image asks for its text alternative', async () => {
    render(<ImageOptionsFields background imageUrl={IMAGE} options={{}} onChange={() => {}} />)
    expect(screen.queryByRole('textbox')).toBeNull()
    cleanup()
    const onChange = vi.fn()
    const { container } = render(<ImageOptionsFields imageUrl={IMAGE} options={{}} onChange={onChange} />)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Entrenamiento en pareja' } })
    expect(onChange).toHaveBeenLastCalledWith('alt', 'Entrenamiento en pareja')
    expect((await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })).violations.map(v => v.id)).toEqual([])
  })

  it('draws nothing without an image', () => {
    expect(render(<ImageOptionsFields imageUrl={null} onChange={() => {}} />).container.innerHTML).toBe('')
  })
})
