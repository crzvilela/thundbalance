import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import axe from 'axe-core'

// "Limpiar cuentas de prueba": the three steps on the screen (docs/SITE_MODE.md). The server is a fake that records every call. Every value is made up.
vi.setConfig({ testTimeout: 20000 })
const calls = vi.hoisted(() => ({ list: [], saved: [] }))
vi.mock('../utils/downloadFile', async (original) => ({ ...(await original()), saveBlob: (blob, name) => { calls.saved.push(name) } }))
vi.mock('../api/admin', () => ({
  adminFetch: vi.fn(async (url) => {
    calls.list.push(['GET', String(url).replace(/^https?:\/\/[^/]+/, '')])
    return { ok: true, status: 200, blob: async () => new Blob(['zip']), headers: { get: () => 'attachment; filename="copia-prueba.zip"' } }
  }),
}))

const state = { run: null, executeAnswer: { run: 1, excluded: 0 }, executeError: null }
vi.mock('./api', () => ({
  adminRequest: vi.fn(async (method, path, body) => {
    calls.list.push([method, path, body])
    if (path === '/admin/account-cleanup/status') return { backup_made: false, backup_confirmed: false, run: state.run }
    if (path === '/admin/account-cleanup/confirm-backup') return { backup_confirmed: true }
    if (path === '/admin/account-cleanup/preview') {
      return {
        accounts: [
          { id: 11, name: 'Ana P.', email: 'a***@test.example', packs: 1, sessions: 3, calendar_events: 2, first_date: '2026-11-01', last_date: '2026-12-01' },
          { id: 12, name: 'Ben P.', email: 'b***@test.example', packs: 0, sessions: 0, calendar_events: 0, first_date: null, last_date: null },
        ],
        kept: { administrators: 1, contact_messages: 4, contact_messages_deleted_with_accounts: 1 },
      }
    }
    if (path === '/admin/account-cleanup/execute') {
      if (state.executeError) throw Object.assign(new Error('x'), { code: state.executeError })
      state.run = { id: 1, status: 'done', total: body.ids.length, done: body.ids.length, failed: 0, pending: 0, resumable: false, failures: [] }
      return state.executeAnswer
    }
    throw new Error(`unexpected ${path}`)
  }),
}))

import AccountCleanup from './AccountCleanup'
import { ToastContext } from './toastContext'

beforeEach(() => { calls.list = []; calls.saved = []; state.run = null; state.executeError = null; localStorage.setItem('tb_admin_language', 'es') })
afterEach(() => { cleanup(); localStorage.clear() })

const show = () => render(<ToastContext.Provider value={{ push: () => {} }}><AccountCleanup /></ToastContext.Provider>)
const executed = () => calls.list.filter(call => call[1] === '/admin/account-cleanup/execute')

async function toStepTwo(user) {
  await user.click(screen.getByRole('button', { name: /empezar la limpieza/i }))
  await user.click(screen.getByRole('button', { name: /descargar la copia/i }))
  await waitFor(() => expect(calls.saved).toEqual(['copia-prueba.zip']))
  await user.click(screen.getByRole('checkbox', { name: /he descargado la copia/i }))
  await user.click(screen.getByRole('button', { name: /continuar/i }))
  await screen.findByText(/estas cuentas se van a borrar/i)
}

describe('Limpiar cuentas de prueba', () => {
  it('step 1: the next step is closed until the copy is downloaded and confirmed', async () => {
    const user = userEvent.setup()
    show()
    await user.click(screen.getByRole('button', { name: /empezar la limpieza/i }))
    expect(screen.getByRole('checkbox', { name: /he descargado la copia/i }).disabled).toBe(true)
    expect(screen.getByRole('button', { name: /continuar/i }).disabled).toBe(true)
    await user.click(screen.getByRole('button', { name: /descargar la copia/i }))
    await waitFor(() => expect(screen.getByRole('checkbox', { name: /he descargado la copia/i }).disabled).toBe(false))
    expect(screen.getByRole('button', { name: /continuar/i }).disabled).toBe(true)
    await user.click(screen.getByRole('checkbox', { name: /he descargado la copia/i }))
    expect(screen.getByRole('button', { name: /continuar/i }).disabled).toBe(false)
  })

  it('step 2: lists the accounts (shortened) with what stays, and lets some be unticked', async () => {
    const user = userEvent.setup()
    show()
    await toStepTwo(user)
    expect(calls.list.some(call => call[1] === '/admin/account-cleanup/confirm-backup' && call[2]?.confirm === true)).toBe(true)
    expect(screen.getByText('Ana P.')).toBeTruthy()
    expect(screen.getByText('a***@test.example')).toBeTruthy()
    expect(screen.getByText(/nunca aparece como borrable/i)).toBeTruthy()
    expect(screen.getByText(/4 mensaje\(s\) de contacto/i)).toBeTruthy()
    expect(screen.getByText(/2 de 2 cuentas seleccionadas/i)).toBeTruthy()
    await user.click(screen.getByRole('checkbox', { name: /Ben P\./ }))
    expect(screen.getByText(/1 de 2 cuentas seleccionadas/i)).toBeTruthy()
  })

  it('step 3: nothing is sent without writing BORRAR; then only the ticked accounts go, with the copy confirmed', async () => {
    const user = userEvent.setup()
    show()
    await toStepTwo(user)
    await user.click(screen.getByRole('checkbox', { name: /Ben P\./ }))
    await user.click(screen.getByRole('button', { name: /continuar/i }))
    const button = screen.getByRole('button', { name: /borrar las cuentas/i })
    expect(button.disabled).toBe(true)
    await user.type(screen.getByLabelText(/palabra de confirmación/i), 'borrar')
    expect(button.disabled).toBe(true)
    await user.clear(screen.getByLabelText(/palabra de confirmación/i))
    await user.type(screen.getByLabelText(/palabra de confirmación/i), 'BORRAR')
    expect(button.disabled).toBe(false)
    await user.click(button)
    await waitFor(() => expect(executed()).toHaveLength(1))
    expect(executed()[0][2]).toEqual({ ids: [11], confirm_word: 'BORRAR', confirm_backup: true })
    expect((await screen.findByTestId('cleanup-report')).textContent).toMatch(/Borradas: 1/)
  })

  it('a refusal of the server is shown in words', async () => {
    const user = userEvent.setup()
    show()
    await toStepTwo(user)
    await user.click(screen.getByRole('button', { name: /continuar/i }))
    state.executeError = 'admin_unresolved'
    await user.type(screen.getByLabelText(/palabra de confirmación/i), 'BORRAR')
    await user.click(screen.getByRole('button', { name: /borrar las cuentas/i }))
    expect((await screen.findByRole('alert')).textContent).toMatch(/cuenta del administrador/i)
  })

  it('a run that stopped half way is offered again with the failures listed, and repeating sends no ids', async () => {
    state.run = { id: 3, status: 'partial', total: 2, done: 1, failed: 1, pending: 0, resumable: true, failures: [{ id: 12, reason: 'firebase' }] }
    const user = userEvent.setup()
    show()
    await user.click(screen.getByRole('button', { name: /empezar la limpieza/i }))
    const report = await screen.findByTestId('cleanup-report')
    expect(report.textContent).toMatch(/Cuenta 12: El servicio de acceso no respondió/)
    await user.type(screen.getByLabelText(/palabra de confirmación/i), 'BORRAR')
    await user.click(screen.getByRole('button', { name: /reintentar las fallidas/i }))
    await waitFor(() => expect(executed()).toHaveLength(1))
    expect(executed()[0][2].ids).toEqual([])
  })

  it('has no serious accessibility problems', async () => {
    const user = userEvent.setup()
    const { container } = show()
    await toStepTwo(user)
    const result = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
    expect(result.violations.filter(v => v.impact === 'serious' || v.impact === 'critical').map(v => v.id)).toEqual([])
  })
})
