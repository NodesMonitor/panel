// Only on an empty nmchecks project. Never enable the test bot or send a message.
const { chromium } = require('playwright-core')
const { readFileSync } = require('node:fs')
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')

async function test(page) {
  page.setDefaultTimeout(12000)
  const click = name => page.getByRole('button', {name, exact:true}).click()
  const errors = []
  page.on('pageerror', err => errors.push(err.message))
  await page.goto('http://127.0.0.1:8080/')
  await page.getByLabel('Логин').fill('admin')
  await page.locator('[name=password]').fill(readFileSync('/run/admin','utf8').trim())
  await click('Войти')
  await page.locator('.rail').getByText('Уведомления').click()
  await page.locator('.telegram').waitFor()
  const check = await page.evaluate(async () => {
    const get = async path => (await fetch('/api/'+path)).json()
    return (await get('nodes')).length === 0 && !(await get('notifications')).chat_id &&
      !(await get('rules')).cpu.enabled
  })
  assert.ok(check, 'requires empty nmchecks project')
  const cpu = page.getByRole('form',{name:'CPU'})
  const toggle = cpu.getByRole('switch')
  const threshold = cpu.getByLabel('Выше, %')
  const initial = await threshold.inputValue()
  await toggle.check()
  await threshold.fill('89')
  await cpu.getByText('Сохранить').click()
  await cpu.getByText('Сохранено').waitFor()
  await page.reload()
  await cpu.waitFor()
  assert.equal(await threshold.inputValue(),'89')
  assert.ok(await toggle.isChecked())
  await toggle.uncheck()
  await threshold.fill(initial)
  await cpu.getByText('Сохранить').click()
  await cpu.getByText('Сохранено').waitFor()

  const tg=page.locator('.telegram')
  assert.ok(!await tg.getByRole('switch').isChecked())
  await tg.getByLabel('ID чата').fill('-1001234567890')
  const topic=tg.getByLabel('ID топика')
  await topic.fill('42')
  await tg.getByLabel('Токен бота').fill('123456:'+randomUUID())
  await tg.getByText('Сохранить',{exact:true}).click()
  await tg.getByText('Настройки сохранены').waitFor()
  assert.equal(await tg.getByLabel('Токен бота').inputValue(),'')
  assert.ok(await tg.getByText('Отправить тест').isDisabled())
  await page.reload()
  await topic.waitFor()
  assert.equal(await topic.inputValue(),'42')
  await topic.fill('0')
  await tg.getByText('Сохранить',{exact:true}).click()
  await tg.getByRole('alert').filter({hasText:'ID топика'}).waitFor()
  await topic.fill('')
  await tg.getByText('Сохранить',{exact:true}).click()
  await tg.getByText('Настройки сохранены').waitFor()
  await page.reload()
  await topic.waitFor()
  assert.equal(await topic.inputValue(),'')
  await click('Удалить канал')
  await click('Удалить токен и канал')
  await tg.getByText('Канал удалён').waitFor()
  for (const width of [1366,1024,390,320]) {
    await page.setViewportSize({width,height:840})
    if(width===390){
      await page.locator('.bottom').getByText('Обзор').click()
      await click('Ещё')
      await page.locator('dialog').getByText('Уведомления').click()
      await cpu.waitFor()
    }
    for(const theme of ['light','dark']){
      await page.evaluate(()=>window.scrollTo(0,0))
      await page.evaluate(()=>document.fonts.ready)
      await page.evaluate(()=>Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{}))))
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.screenshot({path:'/tmp/notifications-'+theme+width+'.png',fullPage:true})
      await page.getByLabel(theme==='light'?'Тёмная тема':'Светлая тема').click()
    }
  }
  await page.locator('header .avatar').click()
  await click('Выйти')
  await page.getByLabel('Логин').waitFor()
  for (const path of ['rules','notifications','notifications/history']){
    assert.equal(await page.evaluate(async path=>(await fetch('/api/'+path)).status,path),401)
  }
  assert.deepEqual(errors,[])
  console.log('Rules, Telegram settings, responsive layouts and logout passed')
}

async function main(){
  const browser=await chromium.launch({executablePath:'/usr/bin/chromium'})
  try {await test(await browser.newPage({viewport:{width:1366,height:840}}))}
  finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
