import { describe, expect, it } from 'vitest'
import { fileSha256 } from '@/utils/image'

describe('fileSha256', () => {
  it('computes SHA-256 without loading whole file', async () => {
    const file = new File([new Uint8Array([104, 101, 108, 108, 111])], 'hello.txt')
    await expect(fileSha256(file)).resolves.toBe(
      '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824'
    )
  })
})
