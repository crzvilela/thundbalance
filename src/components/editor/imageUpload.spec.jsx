import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import axe from 'axe-core'
import ImageUploadStatus from './ImageUploadStatus.jsx'

afterEach(cleanup)

const MB = 1024 * 1024
const base = { stage: 'idle', percent: 0, preview: '', from: 8.2 * MB, to: 640 * 1024, code: '', busy: false, cancel: () => {} }
const show = (patch) => render(<ImageUploadStatus upload={{ ...base, ...patch }} />)

describe('ImageUploadStatus', () => {
  it('shows the sizes, a progress bar and a Cancel button while it sends, with no accessibility violations', async () => {
    const cancel = vi.fn()
    const { container } = show({ stage: 'sending', percent: 40, busy: true, preview: 'blob:x', cancel })
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('40')
    expect(container.textContent).toMatch(/8[.,]2 MB → 640 KB/)
    fireEvent.click(screen.getByRole('button'))
    expect(cancel).toHaveBeenCalledOnce()
    expect((await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })).violations).toEqual([])
  })

  it('says how much it was compressed when it ends, and why it failed when it does', () => {
    expect(show({ stage: 'done' }).container.textContent).toMatch(/8[.,]2 MB.*640 KB/)
    cleanup()
    show({ stage: 'error', code: 'shrink' })
    expect(screen.getByRole('alert').textContent.length).toBeGreaterThan(20)
    cleanup()
    expect(show({}).container.innerHTML).toBe('')
  })
})
