import test from 'node:test'
import assert from 'node:assert/strict'
import { passwordStrength } from './passwordStrength.js'
import { IDLE_LIMIT_MS, isIdle } from './idleLogout.js'

// Every password here is made up.
test('the strength of the panel password', () => {
  assert.equal(passwordStrength('').key, 'pw_too_short')
  assert.equal(passwordStrength('Short-Fake-1').key, 'pw_too_short')
  assert.equal(passwordStrength('aaaaaaaaaaaaaaaaaaaa').key, 'pw_weak')
  assert.equal(passwordStrength('MyPassword-2025-fake').key, 'pw_weak')
  assert.ok(passwordStrength('fakefakefake-entry').score >= 2)
  assert.equal(passwordStrength('Fq7!rT2#vL9@xW4$zK').key, 'pw_strong')
})

test('the panel signs out after 60 minutes without activity (password entry only)', () => {
  assert.equal(IDLE_LIMIT_MS, 60 * 60 * 1000)
  assert.equal(isIdle(0, IDLE_LIMIT_MS - 1), false)
  assert.equal(isIdle(0, IDLE_LIMIT_MS), true)
})
