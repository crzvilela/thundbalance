import { test } from 'node:test'
import assert from 'node:assert/strict'
import { uploadProfilePhoto } from './profilePhoto.js'

const options = { apiUrl: 'https://api.example.test', userId: 42, token: 'test-token', file: new File(['photo'], 'photo.png', { type: 'image/png' }), wait: async () => {} }

test('uploads a multipart photo with the authenticated token', async () => {
  const url = await uploadProfilePhoto({ ...options, fetchImpl: async (url, request) => {
    assert.equal(url, 'https://api.example.test/profile/42/photo')
    assert.equal(request.method, 'POST')
    assert.equal(request.headers.Authorization, 'Bearer test-token')
    assert.equal(request.body.get('file').name, 'photo.png')
    assert.equal(request.headers['Content-Type'], undefined)
    return Response.json({ url: '/uploads/photo.png' })
  } })
  assert.equal(url, '/uploads/photo.png')
})

test('explains when the deployed backend does not have the upload route', async () => {
  for (const status of [404, 405]) {
    await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => new Response('Not Found', { status }) }), { message: "pf_up_unavailable" })
  }
})

test('handles expired authentication and malformed server responses', async () => {
  await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => new Response('', { status: 401 }) }), { message: "pf_err_signin" })
  await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => new Response('<html>Bad Gateway</html>', { status: 502 }) }), { message: "pf_up_server" })      // still asleep after one more try
  await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => Response.json({ message: 'ok' }) }), { message: "pf_up_unconfirmed" })
})

test('shows connection failures without claiming the photo was saved', async () => {
  await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => { throw new TypeError('fetch failed') } }), { message: "pf_up_connection" })
})

test('a sleeping server is tried once more, and the answers of the server become clear messages', async () => {
  let calls = 0
  let woke = 0
  const url = await uploadProfilePhoto({ ...options, onWaking: () => { woke += 1 }, fetchImpl: async () => { calls += 1; return calls === 1 ? new Response('', { status: 503 }) : Response.json({ url: '/uploads/a.webp' }) } })
  assert.deepEqual([url, calls, woke], ['/uploads/a.webp', 2, 1])
  const answers = [[413, {}, 'pf_err_shrink'], [415, { detail: { code: 'unsupported_format' } }, 'pf_err_format'], [400, { detail: { code: 'too_many_pixels' } }, 'pf_err_shrink']]
  for (const [status, body, key] of answers) {
    await assert.rejects(uploadProfilePhoto({ ...options, fetchImpl: async () => Response.json(body, { status }) }), { message: key })
  }
})
