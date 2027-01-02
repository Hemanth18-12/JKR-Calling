// Run against a local Next build/start with API_BASE_URL=http://127.0.0.1:18980.
// Use a fresh browser profile. Test login cookies are scoped to loopback only.
const { chromium } = require('@playwright/test');
const assert = require('node:assert/strict');
const http = require('node:http');
const web = 'http://127.0.0.1:18981';
const id = '00000000-0000-4000-a000-000000000001';
const user = { id, full_name:'Local Owner', email:'fixture@example.test' };
const agent = { id, name:'Fixture agent', status:'active', primary_language:'en-IN',
  published_version_id:id, business_identity:'Fixture store', versions:[{id,status:'published',version_number:1}] };
const topup = {id, user_email:user.email, workspace_name:'Fixture shop', request_code:'TEST-01',
  price_inr:100, total_coins:300, status:'pending', created_at:'2027-01-01T08:00:00Z'};
const contacts = [];
let approvals = 0;

const server = http.createServer(async (req, res) => {
  const path = new URL(req.url, web).pathname.replace(/^\/api\/v1/, '');
  const post = req.method === 'POST';
  const admin = req.headers.cookie?.includes('jkr_session=test-admin');
  const loggedIn = admin || req.headers.cookie?.includes('jkr_session=test-user');
  const account = {...user, is_platform_super_admin:Boolean(admin)};
  res.setHeader('Content-Type','application/json');
  const json = (value, status = 200) => { res.statusCode=status; res.end(JSON.stringify(value)); };
  let raw = '';
  for await (const chunk of req) raw += chunk;
  if (path === '/health') return json({});
  if (post && path === '/auth/logout') {
    res.setHeader('Set-Cookie','jkr_session=; Path=/; HttpOnly; Max-Age=0');
    return json({});
  }
  if (post && ['/auth/login','/auth/admin-login'].includes(path)) {
    if (path === '/auth/admin-login') return json({status:'otp_required',email:user.email});
    res.setHeader('Set-Cookie','jkr_session=test-user; Path=/; HttpOnly; SameSite=Lax');
    return json(user);
  }
  if (post && path === '/auth/verify-otp' && JSON.parse(raw).code === '654321') {
    res.setHeader('Set-Cookie','jkr_session=test-admin; Path=/; HttpOnly; SameSite=Lax');
    return json({...user, is_platform_super_admin:true});
  }
  if (!loggedIn) return json({detail:'Unauthorized'},401);
  if (path.startsWith('/admin/') && !admin) return json({detail:'Forbidden'},403);
  if (path === '/auth/me') return json({user:account, active_workspace_id:id});
  if (path === '/workspaces') return json([{id,name:'Fixture shop',timezone:'Asia/Kolkata',role_key:'workspace_owner'}]);
  if (path === '/agents/persona-templates') return json([{key:'warm_receptionist', label:'Receptionist'}]);
  if (path === '/agents') return json(post ? {...agent, ...JSON.parse(raw)} : [agent]);
  if (path === '/agents/'+id) return json(agent);
  if (path.endsWith('/versions/'+id)) return json({...agent.versions[0], escalation_policy:{}, greeting_text:'Example greeting'});
  if (path === '/knowledge/documents') return json([{id, approval_state:'approved', title:'Local opening hours',
    source_type:'text', scope:'workspace', chunk_count:1,created_at:topup.created_at}]);
  if (path === '/contacts') {
    if (post) contacts.push({id,...JSON.parse(raw),phone_masked:'••••0123',created_at:topup.created_at});
    return json(post ? contacts[0] : contacts);
  }
  if (path === '/calls/'+id) return json({call_id:id, direction:'inbound',status:'completed',is_mock:true,
    turns:[{turn_ref:'t1',sequence_index:1,speaker:'customer',text:'Fixture customer question'}],
    latency_metrics:[],audio_input_diagnostics:[]});
  if (path === '/billing/usage') return json({total_calls:0,total_call_seconds:0,usage_by_type:[],campaign_budgets:[]});
  if (path === '/coins/wallet') return json({available_seconds:120, trial_seconds_remaining:120,
    total_spent_coins:0, total_recharged_coins:0,balance_coins:0,reserved_seconds:0});
  if (path === '/admin/coins/overview') return json({users:[],revenue_by_tier:[]});
  if (path.endsWith('/coins/topup-requests')) return json([topup]);
  if (path === '/coins/screenshots/'+id) {
    res.setHeader('Content-Type','image/png');
    return res.end(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=','base64'));
  }
  if (post && path === '/admin/coins/topup-requests/'+id+'/approve') {
    approvals++;
    topup.status='approved';
    return json(topup);
  }
  if (req.method !== 'GET') return json({detail:'Unexpected operation'},400);
  return json([]);
});

async function run() {
  const browser = await chromium.launch({executablePath:process.env.CHROME_BIN,headless:true});
  try {
    const ctx = await browser.newContext({serviceWorkers:'block',viewport:{width:1440,height:900}});
    await ctx.route('**/*',r=>new URL(r.request().url()).origin===web ? r.continue() : r.abort());
    const page = await ctx.newPage();
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    const visit = path=>page.goto(web+path);
    const text = value=>page.getByText(value,{exact:true}).first().waitFor();
    const click = name=>page.getByRole('button',{name,exact:true}).first().click();
    const fill = (selector,value)=>page.locator(selector).fill(value);
    const login = async prefix=>{
      await fill(prefix+'email',user.email);
      await fill(prefix+'password','Synthetic-password-123!');
      await page.locator('button[type=submit]').first().click();
    };
    // A suspended credential POST used to leave the form disabled indefinitely.
    const stalled = await ctx.newPage();
    await stalled.clock.install();
    let release;
    const delayed = new Promise(resolve => { release = resolve; });
    await stalled.route(web+'/api/v1/auth/login', async route => {
      await delayed;
      await route.abort().catch(() => {});
    });
    await stalled.goto(web+'/login');
    await stalled.locator('#email').fill(user.email);
    await stalled.locator('#password').fill('Synthetic-password-123!');
    const submit = stalled.locator('button[type=submit]').first();
    await Promise.all([stalled.waitForRequest(web+'/api/v1/auth/login'),submit.click()]);
    await stalled.clock.fastForward(61_000);
    await stalled.getByText(/Sign-in timed out/).waitFor({timeout:3000});
    assert(await submit.isEnabled());
    release();
    await stalled.close();
    console.log('PASS stalled login deadline and retry control');
    await visit('/login');
    await login('#');
    await page.waitForURL(web+'/app/dashboard');
    await page.reload();
    await text('Overview');
    assert((await ctx.cookies()).some(c=>c.name==='jkr_session'&&c.httpOnly));
    console.log('PASS login and session restoration');
    await visit('/app/agents/new');
    await fill('#agent-name',agent.name);
    await fill('#business-identity',agent.business_identity);
    await click('Create draft assistant');
    await page.waitForURL(web+'/app/agents/'+id);
    await text('AI disclosure');
    await visit('/app/knowledge/documents');
    await text('Local opening hours');
    console.log('PASS draft submission and approved knowledge display');
    await visit('/app/contacts');
    await fill('#contact-name','Test contact');
    await fill('#contact-phone','+12025550123');
    await click('Add contact');
    await text('Test contact');
    assert.equal(contacts.length,1);
    console.log('PASS contact submission');
    await visit('/app/calls/'+id);
    await text('Fixture customer question');
    await text('Speech recognition');
    console.log('PASS transcript and diagnostics');
    await visit('/app/billing');
    await text('Pending Review');
    await text('(300 coins)');
    await visit('/admin');
    await page.waitForURL(web+'/admin/login?error=forbidden');
    await visit('/app/dashboard');
    await click('Log out');
    await page.waitForURL(web+'/login');
    assert(!(await ctx.cookies()).some(c=>c.name==='jkr_session'));
    console.log('PASS wallet pending history, customer denied admin, logout');
    await visit('/admin/login');
    await login('#admin-');
    await page.locator('#admin-otp').pressSequentially('654321');
    await click('Verify & Enter Admin Dashboard');
    await page.waitForURL(web+'/admin');
    await text('TEST-01');
    await click('Approve');
    await click('Confirm & Credit Coins');
    await text('Top-up Approved! 🪙');
    assert.equal(approvals,1);
    assert.deepEqual(errors,[]);
    console.log('PASS admin login, OTP and one synthetic approval');
  } finally {
    await browser.close();
  }
}

server.listen(18980,'127.0.0.1',()=>run().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>server.close()));
