import { useCallback, useEffect, useRef, useState } from 'react'
import { uploadLandingImage, uploadLandingVideo } from '../../api/landingPage'
import { useLandingContent } from '../../content/LandingContentContext'
import { imageKey } from '../../utils/responsiveImage'

// The state of one image control of the editor while a photo is prepared and sent (shown by ImageUploadStatus).
const IDLE = { stage: 'idle', percent: 0, preview: '', from: 0, to: 0, code: '' }
export const BUSY_STAGES = ['preparing', 'sending', 'waking']

export function useImageUpload(slot) {
  const [state, setState] = useState(IDLE)
  const { updateField } = useLandingContent()
  const controller = useRef(null)
  const preview = useRef('')

  const release = () => {
    if (preview.current) URL.revokeObjectURL(preview.current)
    preview.current = ''
  }
  useEffect(() => () => { controller.current?.abort(); release() }, [])

  /** Resolves with the address of the stored image, or null when it failed or was cancelled (the status line says why). */
  const run = useCallback(async (file) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    release()
    const update = (patch) => { if (controller.current === mine) setState(current => ({ ...current, ...patch })) }
    setState({ ...IDLE, stage: 'preparing', from: file.size })
    try {
      const result = await uploadLandingImage(file, {
        slot,
        signal: mine.signal,
        onPrepared: (prepared) => {
          preview.current = URL.createObjectURL(prepared.blob)
          update({ stage: 'sending', preview: preview.current, to: prepared.bytes })
        },
        onProgress: (percent) => update({ stage: 'sending', percent }),
        onWaking: () => update({ stage: 'waking', percent: 0 })
      })
      update({ stage: 'done', to: result.bytes })
      // the copies for phones, the size, colour and preview go into the content with the image (the landing uses them)
      const key = imageKey(result.url)
      if (key && result.meta) updateField(`imageMeta.${key}`, result.meta)
      return result.url
    } catch (error) {
      const code = mine.signal.aborted ? 'cancelled' : (error?.code || 'network')
      update(code === 'cancelled' ? IDLE : { stage: 'error', code, preview: '' })
      return null
    }
  }, [slot, updateField])

  const cancel = useCallback(() => {
    controller.current?.abort()
    setState(IDLE)
  }, [])

  return { ...state, busy: BUSY_STAGES.includes(state.stage), run, cancel }
}

// The same for a video (no compression: the server stores it as it is). Resolves with the address, or null (the status box says why).
export function useVideoUpload() {
  const [state, setState] = useState(IDLE)
  const controller = useRef(null)
  useEffect(() => () => controller.current?.abort(), [])

  const run = useCallback(async (file) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    const update = (patch) => { if (controller.current === mine) setState(current => ({ ...current, ...patch })) }
    setState({ ...IDLE, stage: 'sending' })
    try {
      const url = await uploadLandingVideo(file, {
        signal: mine.signal,
        onProgress: (percent) => update({ stage: 'sending', percent }),
        onWaking: () => update({ stage: 'waking', percent: 0 })
      })
      update({ stage: 'done', video: true })
      return url
    } catch (error) {
      const code = mine.signal.aborted ? 'cancelled' : (error?.code || 'network')
      update(code === 'cancelled' ? IDLE : { stage: 'error', code })
      return null
    }
  }, [])

  const cancel = useCallback(() => {
    controller.current?.abort()
    setState(IDLE)
  }, [])

  return { ...state, busy: BUSY_STAGES.includes(state.stage), run, cancel }
}
