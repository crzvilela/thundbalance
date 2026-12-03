import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { sendImage } from './imageUpload.js'
import { adminText } from '../admin/adminText.js'

// a fake XMLHttpRequest that answers with the next item of the list
function fake(answers, log) {
  return () => {
    const request = {
      upload: {}, headers: {},
      open() {}, setRequestHeader(name, value) { this.headers[name] = value },
      abort() { this.onabort?.() },
      send(body) {
        log.push({ headers: this.headers, slot: body.get('slot'), name: body.get('file').name })
        const answer = answers.shift()
        if (answer === 'hang') return
        queueMicrotask(() => {
          this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 })
          if (answer === 'offline') { this.onerror(); return }
          this.status = answer[0]
          this.responseText = JSON.stringify(answer[1] || {})
          this.onload()
        })
      }
    }
    return request
  }
}
const blob = new Blob(['x'], { type: 'image/webp' })
const options = (answers, log = [], extra = {}) => ({ slot: 'background', getToken: async (renew) => (renew ? 'new' : 'old'), wait: async () => {}, createRequest: fake(answers, log), ...extra })
const OK = [200, { url: '/uploads/a.webp', bytes: 100 }]

test('progress is reported, the slot is sent and the file name says nothing about the photo', async () => {
  const log = []
  const seen = []
  const data = await sendImage('u', blob, options([OK], log, { onProgress: (p) => seen.push(p) }))
  assert.equal(data.url, '/uploads/a.webp')
  assert.deepEqual(seen, [50])
  assert.deepEqual([log[0].slot, log[0].name, log[0].headers.Authorization], ['background', 'image.webp', 'Bearer old'])
})

test('a sleeping or busy server is tried once more and the panel is told', async () => {
  for (const first of ['offline', [503, { detail: { code: 'busy' } }], [502]]) {
    let woke = 0
    const data = await sendImage('u', blob, options([first, OK], [], { onWaking: () => { woke += 1 } }))
    assert.equal(data.bytes, 100)
    assert.equal(woke, 1)
  }
  await assert.rejects(sendImage('u', blob, options(['offline', 'offline', OK])), { code: 'network' })
})

test('the answers of the server become codes the panel can translate; an expired login is renewed once', async () => {
  const cases = [[[415, { detail: { code: 'unsupported_format' } }], 'format'], [[413, { detail: { code: 'too_large' } }], 'shrink'], [[413], 'shrink'],
    [[400, { detail: { code: 'too_many_pixels' } }], 'shrink'], [[400, { detail: { code: 'animated_gif' } }], 'gif'], [[500], 'network']]
  for (const [answer, code] of cases) await assert.rejects(sendImage('u', blob, options([answer])), { code }, JSON.stringify(answer))
  const log = []
  await sendImage('u', blob, options([[404, { detail: { code: 'not_found' } }], OK], log))
  assert.equal(log[1].headers.Authorization, 'Bearer new')
  await assert.rejects(sendImage('u', blob, options([[401], [401]])), { code: 'session' })
})

test('an upload can be cancelled', async () => {
  const controller = new AbortController()
  const sending = sendImage('u', blob, options(['hang'], [], { signal: controller.signal }))
  setTimeout(() => controller.abort(), 5)
  await assert.rejects(sending, { code: 'cancelled' })
})

test('every message exists in Spanish and English and no image control keeps the old "try a smaller file" alert', () => {
  for (const key of ['up_err_format', 'up_err_gif', 'up_err_shrink', 'up_err_network', 'up_err_session', 'up_preparing', 'up_sending', 'up_optimizing', 'up_done', 'up_done_same', 'up_waking', 'up_cancel', 'up_progress']) {
    for (const lang of ['es', 'en']) assert.ok(adminText[lang][key], `${lang} ${key}`)
  }
  const panel = readFileSync(new URL('../components/editor/PropertiesPanel.jsx', import.meta.url), 'utf8')
  assert.doesNotMatch(panel, /uploadLandingImage|uploadLandingVideo|Could not upload/)
  assert.equal((panel.match(/<ImageUploadStatus upload=\{upload\} \/>/g) || []).length, 6)
  assert.equal((panel.match(/<ImageUploadStatus upload=\{videoUpload\} \/>/g) || []).length, 3)
  for (const key of ['up_video_done', 'up_err_video_format', 'up_err_video_large']) for (const lang of ['es', 'en']) assert.ok(adminText[lang][key], key)
  assert.doesNotMatch(readFileSync(new URL('../admin/pages/Videos.jsx', import.meta.url), 'utf8'), /uploadLandingVideo/)
  assert.match(panel, /useImageUpload\('background'\)/)
  assert.match(panel, /'logo' : 'card'/)
})

test('a video goes with progress and its own clear errors (wrong type, too large)', async () => {
  const video = Object.assign(new Blob(['v'], { type: 'video/mp4' }), { name: 'clip.MOV' })
  const log = []
  await sendImage('u', video, { ...options([OK], log), slot: undefined, video: true })
  assert.deepEqual([log[0].name, log[0].slot], ['video.mov', null])
  await assert.rejects(sendImage('u', video, { ...options([[415]]), video: true }), { code: 'video_format' })
  await assert.rejects(sendImage('u', video, { ...options([[413]]), video: true }), { code: 'video_large' })
})
