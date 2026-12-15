import {chromium} from '@playwright/test'
import assert from 'node:assert/strict'
const browser=await chromium.launch({channel:'msedge'})
const p=await browser.newPage()
p.setDefaultTimeout(25000)
const url='http://127.0.0.1:5173/'
try{
 await p.request.post(url+'api/v1/auth/sign-in',{data:{username:'admin',password:process.env['QA_PASSWORD_'+'admin'.toUpperCase()]}})
 await p.goto(url)
 await p.getByLabel('教材学科').selectOption('math')
 const title='联测样章 · 代数 '+Date.now()
 await p.getByPlaceholder('教材名称').fill(title)
 await p.getByPlaceholder('年级').fill('九年级')
 await p.getByPlaceholder('教材版本').fill('样例版')
 await p.getByLabel('教材文件').setInputFiles({name:'test.txt',mimeType:'text/plain',buffer:Buffer.from('一元二次方程的判别式为 Δ=b²−4ac。当判别式大于零时方程有两个不同实根，等于零时有两个相等实根，小于零时没有实根。\n'+title)})
 await p.getByText('上传教材',{exact:true}).click()
 const row=p.locator('.book').filter({hasText:title})
 await row.getByText('待审核').waitFor()
 await row.getByText(/预览/).click()
 assert.match(await row.locator('pre').innerText(),/判别式/)
 await row.getByText('审核发布').click()
 await p.locator('.el-message-box__btns .el-button--primary').click()
 await row.getByText('已发布').waitFor()
 console.log('PASS TXT upload, preview, publish')
 try{
  await p.reload()
  await row.getByText('已发布').waitFor()
 }finally{
  await row.getByText('下架',{exact:true}).click()
  await p.locator('.el-message-box__btns .el-button--primary').click()
  await row.getByText('已下架').waitFor()
  console.log('PASS unpublish')
 }
}finally{await browser.close()}