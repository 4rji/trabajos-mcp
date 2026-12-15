// Exercise the installed discovery browser with intercepted listings and a disposable profile.
import assert from 'node:assert/strict';
import { spawn, execFile } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { chromium } from 'playwright';
import { endpoint, operate } from '../portal.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));
const profile=await mkdtemp(join(tmpdir(),'job-agent-discovery-'));
process.env.JOB_AGENT_BROWSER_PROFILE=profile;
const server=spawn(join(root,'bin/browser'),[],{stdio:'ignore'});
const stopped=once(server,'exit');
let browser;
try {
  await promisify(execFile)(process.execPath,[join(root,'portal.mjs'),'--check'],{timeout:40000});
  browser=await chromium.connectOverCDP(endpoint());
  const context=browser.contexts()[0];
  const listing='https://www.indeed.com/viewjob?jk=fixture';
  let job='<div id="jobDescriptionText">Python required.</div><div id="applyButtonLinkContainer"><a href="https://example.org/apply">Apply</a></div>';
  let results='<main>Unknown page</main>';
  let status=200;
  await context.route('https://www.indeed.com/**',route=>{
    const search=new URL(route.request().url()).pathname==='/jobs';
    return route.fulfill({status:search ? 200 : status,contentType:'text/html',body:search ? results : job});
  });
  const searchURL='https://www.indeed.com/jobs?q=Security';
  const pause=await operate(browser,{action:'search',url:searchURL});
  assert.ok(pause.paused);
  results='<li><div data-jk="fixture"><h2>Security Researcher</h2><span data-testid="company-name">Fixture</span><span data-testid="text-location">Austin, TX</span></div></li>';
  await context.pages().find(page=>page.url()===searchURL).reload();
  const {cards}=await operate(browser,{action:'search',target:pause.target});
  assert.equal(cards.length,1);
  assert.equal(cards[0].url,listing);
  const read=()=>operate(browser,{action:'description',url:listing});
  const detail=await read();
  assert.equal(detail.description,'Python required.');
  assert.equal(detail.application_url,'https://example.org/apply');
  job+='<script type="application/ld+json">{"@type":"JobPosting","validThrough":"2000-01-01"}</script>';
  assert.equal((await read()).expired,true);
  job='<h2>This job has expired.</h2>';
  assert.equal((await read()).expired,true);
  status=410;
  assert.equal((await read()).expired,true);
  await assert.rejects(operate(browser,{action:'fill',url:listing}),/Unknown discovery action/);
  await assert.rejects(operate(browser,{action:'description',url:'https://example.org/apply'}),/original Indeed/);
  console.log('PASS · browser connection, discovery, pause/resume, details, expiry and action limits');
} finally {
  if (browser) await browser.close();
  if (server.exitCode===null && server.signalCode===null) server.kill('SIGTERM');
  await stopped;
  await rm(profile,{recursive:true,force:true,maxRetries:3});
}
