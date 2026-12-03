import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { detailCode, detailMessage } from './apiError.js'
import { serverFieldError } from '../i18n/formText.js'

test('a known code is shown in the language of the visitor, in the three languages', () => {
  const detail = { code: 'rate_limited', message: 'Too many requests.' }
  assert.match(detailMessage(detail, 'es'), /Demasiados intentos/)
  assert.match(detailMessage(detail, 'en'), /Too many attempts/)
  assert.match(detailMessage(detail, 'ca'), /Massa intents/)
  assert.match(detailMessage({ code: 'validation_error', message: 'x', fields: [] }, 'ca'), /no és vàlida/)
  assert.match(detailMessage({ code: 'payload_too_large', message: 'x' }, 'es'), /demasiado grande/)
})

test('an unknown code shows the server message, and an old plain text still works', () => {
  assert.equal(detailMessage({ code: 'invalid', message: 'Please select at least one training goal.' }, 'es'), 'Please select at least one training goal.')
  assert.equal(detailMessage('tax_id_invalid', 'es'), 'tax_id_invalid')
  assert.equal(detailMessage(null, 'es'), '')
  assert.equal(detailMessage([{ msg: 'x' }], 'es'), '')
  assert.equal(detailCode({ code: 'slot_taken' }), 'slot_taken')
  assert.equal(detailCode('text'), '')
})

test('the field errors of the forms keep working with the common shape', () => {
  assert.deepEqual(serverFieldError({ code: 'invalid_email', field: 'email', message: 'x' }, 'en').field, 'email')
  assert.match(serverFieldError({ code: 'validation_error', message: 'Datos no válidos. / Invalid data.', fields: [] }, 'es').message, /no es válido/)
})

test('the pages that used to read the error as text now read it with detailMessage', () => {
  for (const file of ['../components/Contact.jsx', '../pages/Trialsession.jsx', '../pages/TrainingRequest.jsx', '../pages/Profile.jsx']) {
    const source = readFileSync(new URL(file, import.meta.url), 'utf8')
    assert.match(source, /detailMessage\(/, file)
    assert.doesNotMatch(source, /typeof (data|body|result)\.detail === 'string'/, file)
  }
})

test('no administrator address is written in the code: the server says who the administrator is', () => {
  assert.match(readFileSync(new URL('../config.js', import.meta.url), 'utf8'), /VITE_ADMIN_EMAIL \|\| ""\)/)
  assert.doesNotMatch(readFileSync(new URL('../config.js', import.meta.url), 'utf8'), /@admin\.es/)
  assert.match(readFileSync(new URL('../legal/useIsAdmin.js', import.meta.url), 'utf8'), /roles\?\.is_admin === true/)
  assert.match(readFileSync(new URL('../components/Navbar.jsx', import.meta.url), 'utf8'), /roles\?\.is_admin === true/)
})
