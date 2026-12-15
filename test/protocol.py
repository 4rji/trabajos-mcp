"""MCP transport test. The endpoint is intentionally unused by discovery."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as temp:
    (Path(temp)/'DevToolsActivePort').write_text('1\n/devtools/browser/test-only\n')
    env=dict(os.environ,JOB_AGENT_BROWSER_PROFILE=temp,XDG_RUNTIME_DIR=temp)
    with subprocess.Popen([root/'bin/mcp-readonly'],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as p:
        def rpc(i,method,params):
            req=dict(jsonrpc='2.0',method=method,params=params)
            if i:
                req['id']=i
            p.stdin.write(json.dumps(req)+'\n')
            p.stdin.flush()
            if i:
                while line:=p.stdout.readline():
                    message=json.loads(line)
                    if message.get('id')==i:
                        return message
                raise AssertionError('MCP stopped early')
        result=rpc(1,'initialize',dict(protocolVersion='2025-03-26',capabilities={},clientInfo=dict(name='offline-test',version='1')))
        assert result['result']['serverInfo']
        rpc(None,'notifications/initialized',{})
        assert [t['name'] for t in rpc(2,'tools/list',{})['result']['tools']]==['browser_snapshot']
        assert 'error' in rpc(3,'tools/call',{'name':'browser_click','arguments':{}})
        assert 'error' in rpc(4,'tools/call',{'name':'browser_snapshot','arguments':{}})
        p.stdin.close()
        assert p.wait(10)==0
print('PASS · MCP initialization, official tool discovery, action rejection, unavailable browser pause')
