import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { setTimeout as delay } from 'node:timers/promises';

// Only fixed recovery instructions are safe to pass through to the dashboard.
class ReviewError extends Error {}

export function endpoint() {
  const [port, path] = readFileSync((process.env.JOB_AGENT_BROWSER_PROFILE || homedir() + '/.local/share/job-agent/chromium') + '/DevToolsActivePort','utf8').trim().split('\n');
  if (!/^\d+$/.test(port) || Number(port)<1 || Number(port)>65535 || !/^\/devtools\/browser\/[a-zA-Z0-9-]+$/.test(path)) throw new ReviewError('The discovery browser is still starting.');
  return 'ws://127.0.0.1:' + port + path;
}

async function connectBrowser() {
  const options={timeout:20000,noDefaults:true,maxPageAttachTime:5000};
  for (let attempt=1; ; attempt++) {
    try {
      return await chromium.connectOverCDP(endpoint(),options);
    } catch (err) {
      const starting=err.code==='ENOENT' || err instanceof ReviewError || /ECONNREFUSED/.test(err.message);
      if (starting && attempt<15) {
        await delay(600);
        continue;
      }
      if (err instanceof ReviewError) throw err;
      if (starting) throw new ReviewError('Start the discovery browser in the desktop session.');
      if (/EPERM|EACCES/.test(err.message)) throw new ReviewError('The system denied access to the discovery browser.');
      if (err.name==='TimeoutError' || /timeout.*exceeded|timed out/i.test(err.message)) throw new ReviewError('The discovery browser timed out. Check its window and retry.');
      throw new ReviewError('Could not connect to the discovery browser. Check its service log.');
    }
  }
}

async function idOf(context,page) {
  const session = await context.newCDPSession(page);
  try { return (await session.send('Target.getTargetInfo')).targetInfo.targetId; }
  finally { await session.detach(); }
}

function discoveryURL(value,action) {
  const url=new URL(value);
  if (url.origin!=='https://www.indeed.com' || url.username || url.password ||
      url.pathname!==(action==='search' ? '/jobs' : '/viewjob'))
    throw new ReviewError('Open the original Indeed search or listing before resuming.');
  return url;
}

export async function operate(browser,req) {
  if (!['search','description'].includes(req.action)) throw new ReviewError('Unknown discovery action.');
  const context=browser.contexts()[0];
  let page, target;
  if (req.target) {
    for (const candidate of context.pages()) {
      try {
        if (await idOf(context,candidate) === req.target) { page=candidate; break; }
      } catch (err) {
        if (!candidate.isClosed()) throw err;
      }
    }
    if (!page) throw new ReviewError('The linked tab is unavailable. Clear the closed search or detail tab in the dashboard.');
    target=req.target;
  } else {
    discoveryURL(req.url,req.action);
    page=await context.newPage();
    target=await idOf(context,page);
    try {
      const response=await page.goto(req.url,{waitUntil:'domcontentloaded',timeout:45000});
      if (req.action==='description' && [404,410].includes(response?.status()) && page.url()===req.url) {
        await page.close();
        return {expired:true};
      }
    }
    catch { await page.close(); throw new ReviewError('Chromium could not load the listing. Check that the employer site opens in the remote desktop, then reopen the opportunity.'); }
  }
  let current;
  try { current=discoveryURL(page.url(),req.action); }
  catch { return {paused:true,target}; }
  if (req.action==='description' && req.url &&
      current.searchParams.get('jk')!==discoveryURL(req.url,req.action).searchParams.get('jk'))
    return {paused:true,target};
  if (req.action==='search') {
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
    if (await page.getByText(/^this job (?:has expired|is no longer available)[.!]?$/i).count()) {
      await page.close();
      return {expired:true};
    }
    const content=await page.locator('#jobDescriptionText,[data-testid="jobDescriptionText"],[itemprop=description]').first().innerText({timeout:8000}).catch(()=>'');
    if (!content.trim()) return {paused:true,target};
    const dates=await page.locator('script[type="application/ld+json"]').evaluateAll(nodes=>{
      for(const node of nodes) {
        try {
          const data=JSON.parse(node.textContent);
          const posts=Array.isArray(data)?data:(data['@graph'] || [data]);
          const job=posts.find(p=>p?.['@type']==='JobPosting');
          if(job) return {published:job.datePosted || '',validThrough:job.validThrough || ''};
        } catch { continue; }
      }
      return {};
    });
    const apply=await page.locator('a#applyButtonLinkContainer[href],#applyButtonLinkContainer a[href],a[data-testid="indeedApplyButton"][href]').first().getAttribute('href',{timeout:300}).catch(()=>null);
    let application_url;
    if (apply) {
      try {
        const link=new URL(apply,current);
        if (link.protocol==='https:' && !link.username && !link.password) application_url=link.href;
      } catch { /* Keep the canonical posting link. */ }
    }
    await page.close();
    const deadline=/^\d{4}-\d{2}-\d{2}$/.test(dates.validThrough) ? dates.validThrough+'T23:59:59Z' : dates.validThrough;
    if (Date.parse(deadline)<Date.now()) return {expired:true};
    return {description:content.slice(0,50000),published:dates.published || '',application_url};
  }

}

if (process.argv[1] && import.meta.url === (await import('node:url')).pathToFileURL(process.argv[1]).href) {
  let browser;
  try {
    const check=process.argv[2]==='--check';
    const req=check ? {action:'check'} : JSON.parse(readFileSync(0,'utf8'));
    browser=await connectBrowser();
    if (check) console.log('Discovery browser connected.');
    else process.stdout.write(JSON.stringify(await operate(browser,req)));
  } catch (err) {
    // Browser errors can contain page contents or authentication URLs.
    let message='Discovery browser unavailable. Check the Indeed browser service.';
    if (err instanceof ReviewError) message=err.message;
    else if (browser && !browser.isConnected()) message='Lost connection to the discovery browser.';
    process.stderr.write(message+'\n');
    process.exitCode=1;
  } finally { if(browser) await browser.close(); }
}
