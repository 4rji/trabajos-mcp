import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';
import { basename, extname } from 'node:path';
import { homedir } from 'node:os';
import { createHash } from 'node:crypto';

export function endpoint() {
  const [port, path] = readFileSync((process.env.JOB_AGENT_BROWSER_PROFILE || homedir() + '/.local/share/job-agent/chromium') + '/DevToolsActivePort','utf8').trim().split('\n');
  if (!/^\d+$/.test(port) || !/^\/devtools\/browser\/[a-zA-Z0-9-]+$/.test(path)) throw Error('Browser endpoint unavailable.');
  return 'ws://127.0.0.1:' + port + path;
}

async function idOf(context,page) {
  const session = await context.newCDPSession(page);
  try { return (await session.send('Target.getTargetInfo')).targetInfo.targetId; }
  finally { await session.detach(); }
}

export async function challenged(page) {
  const visible = await page.locator('input[type=password]:visible,input[autocomplete=one-time-code]:visible,input[name*=otp i]:visible,iframe[src*="challenge"]:visible,iframe[src*="captcha"]:visible,iframe[title*="captcha" i]:visible').count();
  if (visible) return true;
  const heading = await page.locator('h1,h2,[role=heading],title').allTextContents();
  const body = await page.locator('body').innerText({timeout:1000}).catch(()=>'');
  return visible > 0 || /captcha|verify (?:that )?you are human|security verification|just a moment|two.factor authentication|multi.factor authentication|enter (?:the |your |a )?(?:verification|security|authentication) code|check your browser|verify your identity/i.test(heading.join(' ')+' '+body.slice(0,6000))
    || /^(sign in|log in|login)( to|$)/im.test(heading.join('\n')) || /\/(login|signin|mfa|challenge)(?:[/?#]|$)/i.test(page.url());
}

// Return field labels and constraints only. Never collect existing values.
function textFields() {
  return [...document.querySelectorAll('input,textarea')].filter(e => {
    const kind = e.type.toLowerCase();
    const label = [e.name,e.id,e.autocomplete,e.placeholder,e.getAttribute('aria-label'),...(e.labels || [])].map(v=>v?.innerText ?? v).join(' ');
    if(kind==='file') return !e.disabled && /résumé|resume|curriculum.vitae|\bcv\b/i.test(label);
    return ['textarea','text','email','tel','url'].includes(kind) && !e.disabled && !e.readOnly && e.getClientRects().length &&
      !/password|passcode|one.time|captcha|verification.code|security.code|social.security|\bssn\b|credit.card|otp|authentication|username/i.test(label);
  }).map(e => {
    const label = [...(e.labels || [])].map(l=>l.innerText.trim()).join(' ') || e.getAttribute('aria-label') || e.placeholder || e.name;
    return {element:e, label, name:e.name, type:e.type, required:e.required, accept:e.accept || ''};
  }).filter(f=>f.label);
}

async function fields(page) {
  const handle = await page.evaluateHandle(textFields);
  const metadata = await handle.evaluate(items => items.map(({element,...rest})=>rest));
  const url = new URL(page.url());
  const signature = createHash('sha256').update(JSON.stringify([url.href,metadata])).digest('hex');
  return {handle, metadata, signature};
}

export async function operate(browser,req) {
  const context = browser.contexts()[0];
  if (req.action==='safe-snapshot') {
    for(const page of context.pages()) {
      if(page.url()==='about:blank') continue;
      if(!page.url().startsWith('https://')) return {clear:false};
      for(const frame of page.frames()) {
        if(await challenged(frame)) return {clear:false};
      }
    }
    return {clear:true};
  }
  if (req.action==='tabs') {
    const tabs=[];
    for (const candidate of context.pages()) {
      if (!candidate.url().startsWith('https://')) continue;
      const target=await idOf(context,candidate);
      tabs.push({target,origin:new URL(candidate.url()).origin,title:await candidate.title()});
    }
    return {tabs};
  }
  let page, target;
  if (req.target) {
    for (const candidate of context.pages()) {
      if (await idOf(context,candidate) === req.target) { page=candidate; break; }
    }
    if (!page) throw Error('The application tab was closed. Open it again from the dashboard.');
    target=req.target;
  } else {
    const url=new URL(req.url);
    if (url.protocol!=='https:' || url.username || url.password) throw Error('Public HTTPS required.');
    page=await context.newPage();
    target=await idOf(context,page);
    try { await page.goto(req.url,{waitUntil:'domcontentloaded',timeout:45000}); }
    catch { await page.close(); throw Error('Page navigation failed.'); }
  }
  if (req.action==='open') { await page.bringToFront(); return {target}; }
  if ((await Promise.all(page.frames().map(frame=>challenged(frame).catch(()=>true)))).some(Boolean)) return {paused:true,target};
  if (new URL(page.url()).protocol!=='https:') throw Error('Review the page in the browser.');
  if (req.action==='search') {
    if (!/(^|\.)indeed\.com$/.test(new URL(page.url()).hostname)) throw Error('Review the Indeed redirect in the browser.');
    const cards=await page.locator('[data-jk]').evaluateAll(nodes => {
      const results = new Map();
      for (const n of nodes) {
        const card=n.closest('.job_seen_beacon,[data-testid="slider_item"],li') || n;
        const title=card.querySelector('h2')?.innerText?.trim();
        const company=card.querySelector('[data-testid="company-name"],.companyName')?.innerText?.trim();
        const jk=n.dataset.jk;
        if (jk && title && company) results.set(jk,{title,company,location:card.querySelector('[data-testid="text-location"],.companyLocation')?.innerText || '',url:'https://www.indeed.com/viewjob?jk='+encodeURIComponent(jk)});
      }
      return [...results.values()];
    });
    const empty=/no jobs found|did not match any jobs|no results found|couldn.t find any jobs/i.test(await page.locator('body').innerText());
    if (!cards.length && !empty) return {paused:true,target};
    await page.close();
    return {cards};
  }
  if (req.action==='description') {
    const content=await page.locator('#jobDescriptionText,[data-testid="jobDescriptionText"],[itemprop=description]').first().innerText({timeout:8000}).catch(()=>'');
    if (!content.trim()) return {paused:true,target};
    const published=await page.locator('script[type="application/ld+json"]').evaluateAll(nodes=>{
      for(const node of nodes) {
        try {
          const data=JSON.parse(node.textContent);
          const posts=Array.isArray(data)?data:(data['@graph'] || [data]);
          const job=posts.find(p=>p?.['@type']==='JobPosting');
          if(typeof job?.datePosted==='string') return job.datePosted;
        } catch { continue; }
      }
      return '';
    });
    await page.close();
    return {description:content.slice(0,50000),published};
  }
  const {handle,metadata,signature}=await fields(page);
  const u=new URL(page.url());
  if (req.action==='inspect') return {target,origin:u.origin,signature,fields:metadata};
  if (req.action!=='fill' || signature!==req.signature) throw Error('The page changed. Inspect and approve its fields again.');
  const inputs=Object.entries(req.answers);
  for(const index of req.uploads || []) inputs.push([String(index),null]);
  for (const [index,value] of inputs) {
    if (!/^\d+$/.test(index) || !metadata[Number(index)] || (value===null ? metadata[Number(index)].type!=='file' : typeof value!=='string' || metadata[Number(index)].type==='file')) throw Error('Invalid reviewed field.');
    if (value!==null && !value.trim()) continue;
    if ((await Promise.all(page.frames().map(frame=>challenged(frame).catch(()=>true)))).some(Boolean)) return {paused:true,target};
    const current=await fields(page);
    if (current.signature!==signature) throw Error('Form changed. Inspect again.');
    const field=(await current.handle.evaluateHandle((items,i)=>items[i].element,Number(index))).asElement();
    if (value===null) {
      const file=readFileSync(req.resumeFile);
      if(createHash('sha256').update(file).digest('hex')!==req.resumeHash) throw Error('Résumé changed.');
      const types={'.pdf':'application/pdf','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.txt':'text/plain','.md':'text/markdown'};
      await field.setInputFiles({name:basename(req.resumeFile),mimeType:types[extname(req.resumeFile).toLowerCase()],buffer:file},{timeout:5000});
      continue;
    }
    if (!await field.isVisible()) throw Error('Field changed.');
    await field.fill(value,{timeout:4000});
  }
  await page.bringToFront();
  return {target,filled:true};
}

if (process.argv[1] && import.meta.url === (await import('node:url')).pathToFileURL(process.argv[1]).href) {
  let browser;
  try {
    const req=JSON.parse(readFileSync(0,'utf8'));
    browser=await chromium.connectOverCDP(endpoint(),{timeout:5000,noDefaults:true});
    process.stdout.write(JSON.stringify(await operate(browser,req)));
  } catch (err) {
    // Browser errors can contain page contents or authentication URLs.
    const safe=['The application tab was closed. Open it again from the dashboard.','The page changed. Inspect and approve its fields again.','Form changed. Inspect again.','Field changed.'];
    process.stderr.write(safe.includes(err.message)?err.message:'Browser action unavailable. Check the visible Job Agent browser and inspect the page again.');
    process.exitCode=1;
  } finally { if(browser) await browser.close(); }
}
