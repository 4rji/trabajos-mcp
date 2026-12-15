// Uses the user's XFCE display, a disposable profile and an intercepted HTTPS fixture.
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from 'playwright';
import { endpoint, operate } from '../portal.mjs';

const root=new URL('../',import.meta.url);
if (!process.env.DISPLAY) {
  // XFCE imports its display and authority path into the per-user service manager.
  const manager=spawnSync('busctl',['--user','--json=short','get-property','org.freedesktop.systemd1',
    '/org/freedesktop/systemd1','org.freedesktop.systemd1.Manager','Environment'],
    {encoding:'utf8',timeout:5000,stdio:['ignore','pipe','ignore']});
  if (manager.status===0) {
    for (const entry of JSON.parse(manager.stdout).data) {
      const key=entry.split('=',1)[0];
      if (key==='DISPLAY' || key==='XAUTHORITY') process.env[key]=entry.slice(key.length+1);
    }
  }
}
if (!process.env.DISPLAY || spawnSync('xdpyinfo',[],{stdio:'ignore',timeout:5000}).status!==0) {
  console.error('La prueba necesita una pantalla XFCE accesible. Entra por RDP como nala, abre una terminal de XFCE y ejecuta: cd ~/job-agent && bin/node-runtime test/browser-smoke.mjs');
  process.exit(1);
}
const profile=mkdtempSync(join(tmpdir(),'job-agent-smoke-'));
process.env.JOB_AGENT_BROWSER_PROFILE=profile;
const fixture='https://job-agent-fixture.invalid/review';
let server,connection,bridge,page;
const form='<h1>Application smoke test</h1><form onsubmit="document.title=\'submitted\';return false"><label>First name<input></label><button>Submit</button></form>';
async function startBrowser() {
  server=spawn('./bin/browser',[],{cwd:root,stdio:['ignore','ignore','inherit']});
  for(let i=0;i<80;i++){
    if(server.exitCode!==null || server.signalCode!==null) throw Error('Chromium exited during startup. See its diagnostic output above.');
    try {connection=await chromium.connectOverCDP(endpoint(),{timeout:500,noDefaults:true});break;} catch {await delay(150);}
  }
  assert.ok(connection,'Could not attach to the headed browser');
  const context=connection.contexts()[0];
  await context.route(fixture,route=>route.fulfill({contentType:'text/html',body:form}));
  page=context.pages()[0] ?? await context.newPage();
  await page.goto(fixture);
}
async function stopBrowser(){
  if(connection){await connection.close();connection=null;}
  if(server && server.exitCode===null && server.signalCode===null){
    const stopped=once(server,'exit');
    server.kill('SIGTERM');
    await stopped;
  }
}
function startMcp(){
  bridge=spawn('./bin/mcp-readonly',[],{cwd:root,stdio:['pipe','pipe','inherit']});
  const lines=createInterface({input:bridge.stdout})[Symbol.asyncIterator]();
  let next=0;
  return async (method,params)=>{
    const id=++next;
    bridge.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n');
    for (;;) {
      const {value,done}=await lines.next();
      assert.ok(!done,'MCP terminated');
      const response=JSON.parse(value);
      if(response.id===id) return response;
    }
  };
}
const alarm=setTimeout(()=>{console.error('Smoke test timed out');bridge?.kill();server?.kill();process.exit(1);},90000);
try {
  await startBrowser();
  const rpc=startMcp();
  assert.ok((await rpc('initialize',{protocolVersion:'2025-03-26',capabilities:{},clientInfo:{name:'job-agent-smoke',version:'1'}})).result);
  bridge.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  assert.deepEqual((await rpc('tools/list',{})).result.tools.map(t=>t.name),['browser_snapshot']);
  const snap=await rpc('tools/call',{name:'browser_snapshot',arguments:{}});
  assert.match(JSON.stringify(snap.result?.content),/Application smoke test/);
  const target=(await operate(connection,{action:'tabs'})).tabs.find(t=>t.origin===new URL(fixture).origin).target;
  const fields=await operate(connection,{action:'inspect',target});
  await operate(connection,{action:'fill',target,signature:fields.signature,answers:{'0':'Fixture'}});
  assert.equal(await page.locator('input').inputValue(),'Fixture');
  assert.notEqual(await page.title(),'submitted');
  await page.evaluate(()=>localStorage.setItem('smoke-marker','retained'));
  await page.setContent('<h1>Verify your identity</h1><input autocomplete="one-time-code">');
  assert.equal((await operate(connection,{action:'inspect',target})).paused,true);
  assert.ok((await rpc('tools/call',{name:'browser_snapshot',arguments:{}})).error);
  bridge.stdin.end();
  await once(bridge,'exit');
  bridge=null;
  await stopBrowser();
  await startBrowser();
  assert.equal(await page.evaluate(()=>localStorage.getItem('smoke-marker')),'retained');
  console.log('PASS · headed MCP snapshot, field fill without submit, verification pause, profile persistence');
} finally {
  clearTimeout(alarm);
  bridge?.kill();
  await stopBrowser();
  rmSync(profile,{recursive:true,force:true});
}
