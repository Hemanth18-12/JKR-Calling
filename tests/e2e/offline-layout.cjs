const {chromium}=require('@playwright/test')
const http=require('node:http'),fs=require('node:fs')
const web='http://127.0.0.1:18981', api='http://127.0.0.1:18980'
const id='00000000-0000-4000-a000-000000000001'
const session={user:{id,full_name:'Local Owner',email:'local@example.test',is_platform_super_admin:true},active_workspace_id:id}
const server=http.createServer((req,res)=>{
  const path=req.url.split('?')[0]
  const wallet={available_seconds:120,reserved_seconds:0,trial_seconds_remaining:120,balance_coins:0,total_recharged_coins:0,total_spent_coins:0}
  const usage={total_calls:0,total_call_seconds:0,usage_by_type:[],campaign_budgets:[]}
  const agent={id,name:'Local test agent',status:'draft',primary_language:'te-en-IN',business_identity:'Example store',versions:[{id,status:"draft",version_number:1}]}
  const call={call_id:id,direction:'inbound',status:'completed',language:'te-en-IN',is_mock:true,turns:[],latency_metrics:[],audio_input_diagnostics:[]}
  const snapshot = {
    probe_executed:false, runtime:{voice_transport:'media_stream',configured_tts_provider:'sarvam',
      webhook_base:{scheme:'https'},event_loop_lag_ms:0,event_loop_max_lag_ms:0},
    credentials_present:{},tts_circuits:{},free_tier_tts_alternatives:[],
    routing:{stt_order:['sarvam'],llm_order:['groq'],tts_order:['sarvam']},
    providers:{sarvam_stt:{name:'Sarvam STT',status:'configured',configured:true,category:'STT',verified:false}},
    voice_readiness:{'te-IN':{ready:false,speech_blockers:[],call_blockers:['Disabled for offline testing'],warnings:[],stt_routes:['sarvam'],tts_routes:['sarvam']}},
    whatsapp:{enabled:false,blockers:[]},
  }
  const body=path.endsWith('/agents')?[agent]:
    path.endsWith('/live-call/incoming/'+id)?{enabled:false,mode:'shared',name:'Fixture store',aliases:[],hours:{},max_seconds:120,outside_hours:'reject',callback_allowed:false,timezone:'Asia/Kolkata',problems:[]}:
    path.endsWith('/admin/coins/overview')?{users:[],revenue_by_tier:[]}:
    path.endsWith('/provider-diagnostics')?snapshot:
    path.endsWith('/campaigns/'+id)?{id,status:'draft',objective:'book_appointment',name:'Sample campaign',contact_counts:[],is_dry_run:true}:
    path.endsWith('/compliance/overview')?{calling_window_start:'09:00',calling_window_end:'18:00',consent_purpose_breakdown:[]}:
    path.endsWith('/analytics/overview')?{revenue_paise:0,connect_rate:0,total_calls:0}:
    path.endsWith('/analytics/calls')?{funnel:[],outcome_breakdown:[],avg_duration_seconds:null}:
    path.endsWith('/analytics/conversation-quality')?{calls_evaluated:0,disclosure_present_rate:null,needs_human_review_rate:null}:
    path.endsWith('/analytics/providers')?{latency_by_stage:[],account_health:[]}:
    path.endsWith('/appointments')?[{id,status:'scheduled',contact_name:'Example only',scheduled_for:'2099-06-01T14:00:00Z',duration_minutes:30,whatsapp_status:'queued'}]:path.endsWith("/versions/"+id)?{id,status:"draft",escalation_policy:{},version_number:1,primary_objective:"book_appointment",greeting_text:"Example only"}:path.endsWith('/agents/'+id)?agent:path.endsWith('/calls/'+id)?call:path.endsWith('/coins/wallet')?wallet:path.endsWith('/billing/usage')?usage:path.endsWith('/auth/me')?session:path.endsWith('/workspaces')?[{id,name:'Local workspace',timezone:'Asia/Kolkata',role_key:'workspace_owner',slug:'local'}]:[]
  res.writeHead(200,{'Access-Control-Allow-Origin':web,'Access-Control-Allow-Credentials':'true','Access-Control-Allow-Headers':'*','Content-Type':'application/json'})
  res.end(JSON.stringify(body))
})
async function run(){
  const dir=process.env.JKR_SCREEN_DIR||process.cwd()+'/../JKR-v3-screens'
  fs.mkdirSync(dir,{recursive:true})
  const browser=await chromium.launch({executablePath:process.env.CHROME_BIN,headless:true})
  try {
    for(const width of [360,390,412,768,1024,1440]){
      const ctx=await browser.newContext({viewport:{width,height:900},serviceWorkers:'block'})
      await ctx.route('**/*',r=>[web,api].includes(new URL(r.request().url()).origin)?r.continue():r.abort())
      await ctx.addCookies([{name:'session',value:'mock',url:web}])
      const page=await ctx.newPage()
      let items=[]
      await page.route(web+'/api/v1/live-call/destinations**', async route=>{
        const request=route.request()
        const result={id,masked:'+12•••••0123',state:'pending',expires_at:new Date(Date.now()+300000).toISOString()}
        if(request.method()==='DELETE') items=[]
        if(request.method()==='POST'){
          if(request.url().includes('/verify')){
            if(request.postDataJSON().code!=='654321') return route.fulfill({status:400,json:{detail:'Incorrect code.'}})
            result.state='verified'
            result.expires_at=null
          } else if(!request.postDataJSON().consent) throw new Error('Missing consent')
          items=[result]
        }
        await route.fulfill({json:request.method()==='GET'?{items,enabled:true,can_send:true}:result})
      })
      let errors=[]
      page.on('pageerror',e=>errors.push(e.message))
      const paths = ['/','/signup','/login','/app/agents/'+id+'/incoming','/app/dashboard','/app/agents','/app/agents/new','/app/agents/'+id+'/test',
        '/app/agents/'+id+'/business','/app/contacts','/app/calls/'+id,'/app/knowledge/documents','/app/appointments',
        '/app/billing','/app/calls','/app/integrations','/account-deletion']
      if(width===360 || width===1440){
        paths.push('/security','/features','/admin','/industries','/pricing','/app/settings','/app/widget',
          '/app/usage','/app/compliance','/app/team','/app/knowledge','/app/follow-ups','/app/campaigns','/app/handoffs',
          '/app/analytics','/app/calls/live','/app/admin/coins','/app/agents/'+id,
          ...['tools','versions','voice','knowledge','persona'].map(p=>'/app/agents/'+id+'/'+p),
          '/app/campaigns/'+id,'/app/campaigns/new','/app/billing/pay','/admin/diagnostics','/admin/login','/invite/accept')
      }
      for(const path of paths){
        errors=[]
        const result=await page.goto(web+path)
        await page.waitForTimeout(350)
        const summary=await page.evaluate(()=>[document.documentElement.scrollWidth,document.body.innerText.slice(0,50)])
        console.log(width,path,result.status(),page.url().slice(web.length),summary,errors)
        const expected = path === '/app/knowledge' ? '/app/knowledge/documents' : path === '/admin/login' ? '/admin' : path
        if(result.status()!==200 || summary[0]>width || errors.length || page.url()!==web+expected) throw new Error(path)
        if(path.endsWith('/incoming')){
          await page.getByText('Answering hours',{exact:true}).waitFor({timeout:3000})
        }
        if(path.endsWith('/business')){
          await page.getByText('1. Business details').waitFor({timeout:3000})
          await page.keyboard.press('Tab')
          await page.getByRole('textbox').first().fill('Sample store')
        }
        if(path.endsWith('/test')){
          await page.getByRole('heading',{name:'Test Lab'}).waitFor({timeout:3000})
          const lab=page.locator('#live-phone-test')
          const button=name=>lab.getByRole('button',{name,exact:true})
          await button('Add Test Number').click({timeout:5000})
          await lab.locator('#lab-new-number').fill('+1 (202) 555-0123')
          if(await button('Send verification code').isEnabled()) throw new Error('Expected consent gate')
          await lab.getByLabel(/permission to receive/).check()
          await button('Send verification code').click()
          await lab.locator('#lab-code').fill('111111')
          await button('Verify number').click()
          await lab.getByText('Incorrect code.').waitFor({timeout:3000})
          await lab.locator('#lab-code').fill('654321')
          await button('Verify number').click()
          await lab.getByText('Verified',{exact:true}).waitFor({timeout:3000})
          if(!await lab.getByRole('radio').isChecked()) throw new Error('Selection missing')
          if(await button('Place test call').isEnabled()) throw new Error('Call consent bypass')
          if(await page.evaluate(()=>document.documentElement.scrollWidth)>width) throw new Error('Test number overflow')
          await lab.screenshot({path:dir+'/verified-'+width+'.png'})
          // Intercept the same-origin SDK before the action. No call or provider request leaves this page.
          if(width===360 || width===1440){
            let ended=false, dials=0, stops=0
            await page.route(web+'/api/v1/live-call?*', async r=>{
              dials++
              await r.fulfill({json:{call_id:id,call_sid:'fixture',status:'dialing'}})
            })
            await page.route(web+'/api/v1/calls/'+id+'?*', r=>r.fulfill({json:{
              call_id:id,status:ended?'completed':'in_progress',turns:[],audio_input_diagnostics:[],
            }}))
            await page.route(web+'/api/v1/calls/'+id+'/terminate**', async r=>{
              stops++
              ended=true
              await r.fulfill({json:{call_id:id,action:'terminate',status:'terminated',detail:{}}})
            })
            await lab.getByLabel(/permission to place this test call/).check()
            await button('Place test call').click({timeout:3000})
            await button('End call').click({timeout:3000})
            await lab.getByText(/Call has ended/).waitFor({timeout:6500})
            if(stops!==1 || dials!==1 || await button('Place test call').isEnabled()) throw new Error('Call lifecycle failed')
          }
          await lab.getByRole('button',{name:/Remove /}).click()
          await button('Remove number').click()
          await lab.getByText('Number removed.').waitFor({timeout:3000})
          if(errors.length) throw new Error(errors.join(','))
        }
        if(path.endsWith('/calls/'+id)) {
          await page.getByText('No conversation recorded.').waitFor({timeout:3000})
          if(await page.locator('audio').count()) throw new Error('Unexpected audio')
        }
        if(path.endsWith('/appointments')){
          await page.getByText('WhatsApp · queued',{exact:true}).first().waitFor({timeout:3000})
          await page.getByRole('button',{name:'Reschedule'}).first().click({timeout:3000})
          await page.locator('#apt-time').fill('16:00')
          await page.getByRole('button',{name:'Cancel',exact:true}).last().click()
        }
        if(path.endsWith('billing')) await page.getByText('120 / 120 sec').waitFor({timeout:3000})
        await page.screenshot({path:dir+'/'+(path.slice(1).replaceAll('/','-')||'landing')+'-'+width+'.png',fullPage:true})
      }
      await page.goto(web+'/')
      await page.getByRole('link',{name:'Get started',exact:true}).first().click()
      await page.waitForURL('**/signup')
      await ctx.close()
    }
  }finally{await browser.close();server.close()}
}
server.listen(18980,'127.0.0.1',()=>run().catch(e=>{console.error(e);process.exit(1)}))
