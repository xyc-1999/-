import test from 'node:test'
import assert from 'node:assert/strict'
import {chromium} from '@playwright/test'

test('失败历史可重试，保留人工入口且不自动请求教师', async () => {
  const browser = await chromium.launch({channel:process.env.QA_BROWSER||'msedge'})
  try {
    const page = await browser.newPage()
    page.setDefaultTimeout(8000)
    const writes = []
    const session = {id:'demo', title:'示例问题', revision:1, subjects:['math']}
    await page.addInitScript(() => { sessionStorage['last:student']='demo' })
    await page.route('**/api/v1/**', async route => {
      const req = route.request()
      const path = new URL(req.url()).pathname.slice('/api/v1'.length)
      if (req.method() === 'POST') writes.push(path)
      const data = {
        '/me':{id:'student',role:'student',display_name:'测试',csrf_token:'test'},
        '/subjects':{items:[{id:'math',name:'数学'}]},
        '/sessions':{items:[session]},
        '/sessions/demo/messages':{items:[{id:'m',generation_id:'generation1',seq:2,role:'assistant',
          status:'failed',content:'答疑服务暂时不可用，请重新尝试或主动转接教师。',created_at:'2026-12-16T00:00:00Z'}]},
        '/generations/generation1/retry':{generation_id:'generation2',assistant_message_id:'m2',status:'completed'}
      }
      if (path === '/events') return route.abort()
      return route.fulfill({json:data[path] || {}})
    })
    await page.goto('http://127.0.0.1:5173/')
    await page.getByText('答疑服务暂时不可用', {exact:false}).waitFor()
    assert.equal(await page.getByRole('button',{name:'转接教师'}).isEnabled(),true)
    assert.deepEqual(writes,[])
    await page.getByRole('button',{name:'重新尝试'}).click()
    await page.waitForFunction(()=>!document.querySelector('.toolbar button').disabled)
    assert.deepEqual(writes,['/generations/generation1/retry'])
  } finally { await browser.close() }
})
