// Для отдельного тестового проекта Compose. Запуск из Linux-контейнера в сети панели.
const {chromium} = require('playwright-core')
const {readFileSync,writeFileSync} = require('node:fs')
const {lookup} = require('node:dns/promises')
const {X509Certificate,createHash} = require('node:crypto')
const assert = require('node:assert/strict')
const local = process.env.LOCAL_HTTP === '1'

async function checkAvailability(page,name){
  const nav=(label)=>page.getByRole('button',{name:label,exact:true}).filter({visible:true}).first().click()
  const fits=async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  const missing='/metrics/00000000-0000-0000-0000-000000000001/availability?period=24h'
  assert.equal(await page.evaluate(async path=>(await fetch(path)).status,missing),403)
  for(const width of [390,1366]){
    await page.setViewportSize({width,height:840})
    if(width===390) await nav('Ещё')
    await nav('Доступность')
    for(const period of ['7 дней','30 дней','90 дней','24 ч']){
      await nav(period)
      await page.locator('.availability .recovery').first().waitFor()
    }
    for(const theme of ['light','dark']){
      await page.evaluate(()=>Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{}))))
      await fits()
      await page.screenshot({path:'/tmp/availability-'+theme+width+'.png',fullPage:true})
      await page.getByLabel(theme==='light'?'Тёмная тема':'Светлая тема').click()
    }
    await page.locator('.node-jump').filter({hasText:name}).click()
    await page.locator('.signal-summary .uptime-track').first().waitFor()
    await nav('Инциденты')
    await nav('Активные')
    await page.locator('.incidents p,.event-row').first().waitFor()
    await nav('Все')
    if(process.env.RECOVERED){
      const row=page.locator('.event-row').filter({hasText:name}).first()
      await row.getByText(/Восстановлено/).waitFor()
      await fits()
      await page.screenshot({path:'/tmp/incidents-'+width+'.png',fullPage:true})
      await row.click()
      await page.locator('.details h2').filter({hasText:name}).waitFor()
    }
  }
}

async function checkHistory(page) {
  const missing='/metrics/00000000-0000-0000-0000-000000000001/history?period=1h&group=memory'
  assert.equal(await page.evaluate(async path=>(await fetch(path)).status,missing),403)
  const history=page.locator('.history')
  const chart=history.getByRole('slider')
  const period=history.getByLabel('Период истории')
  const select=label=>history.getByRole('button',{name:label,exact:true}).click()
  await page.locator('.row.active .sparks svg').first().waitFor()
  assert.equal(await page.locator('.row.active .sparks svg').count(),2)
  for(const [key,slots] of Object.entries({'1h':60,'6h':180,'24h':288,'7d':336,'30d':360,'90d':360,'365d':365})){
    await period.selectOption(key)
    await chart.waitFor()
    assert.equal(await chart.getAttribute('aria-valuemax'),String(slots-1))
  }
  await chart.press('Home')
  assert.equal(await chart.getAttribute('aria-valuenow'),'0')
  await chart.press('ArrowRight')
  assert.equal(await chart.getAttribute('aria-valuenow'),'1')
  await chart.hover()
  await history.getByRole('tooltip').waitFor()
  await period.selectOption('1h')
  await chart.waitFor()
  await chart.press('End')
  await chart.press('ArrowLeft')
  assert.match(await history.getByRole('tooltip').innerText(),/Замеров/)
  for(const label of ['RAM','SWAP','Нагрузка','Сеть','Диски','Ввод-вывод','Агент']){
    await select(label)
    if(label==='SWAP') await history.locator('.plot-area,.plot-empty:not([role])').waitFor()
    else await chart.waitFor()
    if(['Сеть','Диски','Ввод-вывод'].includes(label)){
      const resource=history.getByLabel('Ресурс')
      assert.ok(await resource.inputValue())
      if(await resource.locator('option').count()>1) await resource.selectOption({index:1})
    }
  }
  for(const key of ['rss','traffic',...(process.env.QUEUE?['buffer','backlog']:[])]){
    await history.getByLabel('Показатель агента').selectOption(key)
    await chart.waitFor()
  }
  await select('CPU')
  await chart.waitFor()
}

async function test(browser){
  const page = await browser.newPage({viewport:{width:1366,height:840}})
  page.setDefaultTimeout(12000)
  page.on('pageerror',err=>console.error(err.message))
  const sockets = []
  const resources = []
  page.on('request', request => {
    if (/^\/metrics\/[a-f0-9-]{36}(\/(history|availability))?$/.test(new URL(request.url()).pathname)) resources.push(request.url())
  })
  page.on('websocket', socket => sockets.push(new URL(socket.url()).protocol))
  await page.goto(local ? 'http://127.0.0.1:8080/' : 'https://localhost/')
  await page.getByLabel('Логин').fill('admin')
  await page.screenshot({path:'/tmp/login.png'})
  await page.locator('[name=password]').fill(readFileSync('/run/admin','utf8').trim())
  await page.getByText('Войти',{exact:true}).click()
  await page.getByText('Добавить сервер').waitFor()
  await page.getByRole('heading',{name:'Обзор',exact:true}).waitFor()
  const session = (await page.context().cookies()).find(c => c.name === '__Host-nm')
  assert.ok(session?.secure && session.httpOnly && session.sameSite === 'Strict')
  const name=process.env.NODE_NAME || 'Debian-01'
  if(process.env.CREATE_NODE){
    await page.getByText('Добавить сервер').click()
    await page.getByLabel('Название').fill(name)
    await page.getByLabel('Провайдер').fill('QEMU / KVM')
    await page.getByLabel('Группа').fill('Тестовый стенд')
    await page.getByText('Создать сервер').click()
    const token=await page.getByLabel('Токен',{exact:true}).inputValue()
    assert.ok(token.length>60)
    if(process.env.INSTALL){
      await page.context().grantPermissions(['clipboard-write','clipboard-read'])
      await page.getByRole('button',{name:'Скопировать команду'}).click()
      await page.getByText('Команда скопирована').waitFor()
      const command=await page.evaluate(()=>navigator.clipboard.readText())
      assert.ok(command.includes('/install/agent.sh') && command.endsWith('<<<'+token+'); }'))
      assert.ok(!command.split('<<<')[0].includes(token))
      await page.evaluate(()=>navigator.clipboard.writeText(''))
    }else{
      writeFileSync('/tmp/token',token+'\n',{mode:0o600,flag:'wx'})
    }
    await page.getByText('К серверу').click()
    await page.locator('.details').getByText('Ожидание подключения').waitFor()
    console.log('waiting')
    return
  }
  assert.equal(resources.length,0)
  await page.locator('.table-line').filter({hasText:name}).click()
  async function checkStatus(status,timeout){
    await page.locator('.details .badge').filter({hasText:new RegExp('^'+status+'$')}).waitFor({timeout})
    console.log(new Date().toISOString(),status)
  }
  await checkStatus('Online',20000)
  assert.equal(sockets.at(-1),local ? 'ws:' : 'wss:')
  assert.equal(await page.locator('article').count(),4)
  assert.equal(await page.locator('article').getByText('Нет данных').count(),0)
  assert.equal(await page.getByText('Нет связи').count(),0)
  if(process.env.RESOURCES){
    const detail=page.locator('.resources')
    await detail.getByText('Ресурсы агента').waitFor()
    assert.ok(resources.length>0)
    assert.equal(await detail.locator('.load-values strong').count(),3)
    assert.ok(await detail.locator('progress[aria-label^="Занято на"]').count()>0)
    assert.ok(await detail.getByText('Приём',{exact:true}).count()>0)
    assert.ok(await detail.getByText('Чтение',{exact:true}).count()>0)
    assert.ok(await detail.getByText('Память RSS',{exact:true}).count()>0)
    if(process.env.QUEUE){
      await detail.getByText('Пакетов в очереди',{exact:true}).waitFor()
      assert.match(await detail.locator('dl').last().innerText(),/из 20 МиБ/)
      assert.equal(await detail.getByText('Потеряно из буфера',{exact:true}).count(),1)
      assert.equal(await detail.getByRole('alert').count(),0)
    }
    for (const label of ['Приём','Чтение']){
      const speed=detail.locator('.transfer').filter({hasText:label}).first()
      await speed.locator('strong').filter({hasText:/Б\/с/}).first().waitFor({timeout:75000})
    }
  }
  if(process.env.HISTORY) await checkHistory(page)
  for(const [width,height] of [[1366,840],[390,844]]){
    await page.setViewportSize({width,height})
    for(const theme of ['light','dark']){
      await page.evaluate(()=>document.fonts.ready)
      await page.evaluate(()=>Promise.all(document.getAnimations().map(a=>a.finished.catch(()=>{}))))
      if(process.env.RESOURCES) await page.locator('.resources').waitFor()
      if(process.env.HISTORY) await page.locator('.history .plot-area').waitFor()
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await page.screenshot({path:'/tmp/'+theme+width+'.png',fullPage:true})
      await page.getByLabel(theme==='light'?'Тёмная тема':'Светлая тема').click()
    }
  }
  if(process.env.CYCLE){
    console.log('stop agent')
    await checkStatus('Unstable',90000)
    await checkStatus('Offline',65000)
    console.log('start agent')
    await checkStatus('Online',120000)
  }
  await page.getByText('К списку').click()
  await page.locator('.details').waitFor({state:'hidden'})
  if(process.env.RESOURCES || process.env.HISTORY){
    const before=resources.length
    await page.waitForTimeout(5500)
    assert.equal(resources.length,before)
  }
  await page.locator('.row').filter({hasText:name}).click()
  await checkStatus('Online',15000)
  if(process.env.AVAILABILITY) await checkAvailability(page,name)
  await page.locator('header .avatar').click()
  await page.getByRole('button',{name:'Выйти'}).click()
  await page.getByLabel('Логин').waitFor()
  if(process.env.HISTORY){
    const url=resources.find(value=>value.includes('/history?'))
    assert.ok(url)
    // Keep the browser's TLS pin and local host mapping for these requests.
    for (const path of [url,'/metrics/sparks','/metrics/availability?period=24h']){
      assert.equal(await page.evaluate(async value=>(await fetch(value)).status,path),403)
    }
    assert.equal(await page.evaluate(async()=>(await fetch('/api/incidents')).status),401)
  }
}

async function main(){
  const args=[]
  if(!local){
    const cert=new X509Certificate(readFileSync('/tmp/local.crt'))
    const pin=createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')
    const {address}=await lookup('nginx',{family:4})
    args.push('--host-resolver-rules=MAP localhost '+address,'--ignore-certificate-errors-spki-list='+pin)
  }
  const browser=await chromium.launch({executablePath:'/usr/bin/chromium',args})
  try{await test(browser)}finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
