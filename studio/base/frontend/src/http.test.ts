import { afterEach, expect, it, vi } from 'vitest'
import { api, authorize } from './http'

afterEach(() => { vi.unstubAllGlobals(); authorize('') })
it('sends JSON writes to the same project and clears temporary identity', async () => {
  const request = vi.fn(async (_url: string, _init: RequestInit) => Response.json({ok:true}))
  vi.stubGlobal('fetch',request)
  authorize('test')
  expect(await api('records',{count:2})).toEqual({ok:true})
  const [url, opts] = request.mock.calls[0]
  expect(url).toBe('/api/records')
  expect(opts.method).toBe('POST')
  expect(opts.body).toBe('{"count":2}')
  expect(opts.headers).toHaveProperty('Authorization','Bearer test')
  authorize('')
  await api('records')
  expect(request.mock.calls[1][1].headers).not.toHaveProperty('Authorization')
})
it('refuses unconfirmed writes',async () => {
  vi.stubGlobal('fetch',async () => Response.json({detail:'unavailable'},{status:503}))
  await expect(api('records',{count:1})).rejects.toThrow('unavailable')
})
