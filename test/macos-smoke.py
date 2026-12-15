"""Exercise launchd, HTTP, SQLite, and the worker with synthetic discovery and scoring."""
from contextlib import ExitStack
import csv
import io
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import macos


def agent_process(service):
    macos.PREFIX=os.environ['JOB_AGENT_TEST_LABEL']
    if service=='dashboard':
        runpy.run_path(str(ROOT/'dashboard.py'),run_name='__main__')
        return
    import worker
    listing=dict(title='Security Researcher',id=71,location={'name':'Austin, TX'},absolute_url='https://example.org/jobs/71')
    def fixture_feed(url):
        return {'jobs':[listing]} if url.endswith('/jobs') else {'content':'Python required.'}
    analysis=dict(requirements=[dict(requirement='Python',job_quote='Python required.',resume_quote='Python',weight=2,match='supported')],
                  certifications=[],preference_notes='',level='Intermediate')
    with patch.object(worker,'fetch',side_effect=fixture_feed),patch.object(worker,'ai',return_value=analysis):
        worker.init()
        with worker.exclusive('search'):
            worker.search()


def wait_for(read):
    until=time.monotonic()+20
    while time.monotonic()<until:
        try:
            value=read()
            if value:
                return value
        except OSError:
            pass
        time.sleep(.1)
    raise RuntimeError('Timed out waiting for the local launchd fixture')


def smoke(directory):
    macos.PREFIX='org.job-agent.test.'+uuid.uuid4().hex+'.'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    os.environ.update(JOB_AGENT_PORT=str(port),JOB_AGENT_DATA=str(directory),JOB_AGENT_ORIGIN=origin,JOB_AGENT_BIND='127.0.0.1')
    import store
    store.init()
    (directory/'resume.txt').write_text('Python')
    with store.db() as c:
        store.save(c,'preferences',dict(store.DEFAULTS,resume_directory=str(directory),resume_file='resume.txt',
                                        boards={'fixture':'Fixture'},workable_boards={},indeed=False))
    def get(path):
        with urlopen(origin+path,timeout=2) as r:
            return r.read().decode()
    def post(**fields):
        req=Request(origin+'/action',data=urlencode(dict(csrf=token,**fields)).encode(),headers={'Origin':origin})
        with urlopen(req,timeout=5) as response:
            return response.read().decode()
    with patch.object(Path,'home',return_value=directory):
        agents=list(macos.agents())
    with ExitStack() as cleanup:
        for agent in agents:
            label=agent['Label']
            service=label.removeprefix(macos.PREFIX)
            if service=='browser':
                continue
            agent['ProgramArguments']=[sys.executable,str(Path(__file__).resolve()),service]
            agent['EnvironmentVariables']['JOB_AGENT_TEST_LABEL']=macos.PREFIX
            path=directory/(label+'.plist')
            path.write_bytes(plistlib.dumps(agent))
            subprocess.run(['/usr/bin/plutil','-lint',str(path)],check=True)
            subprocess.run(['/bin/launchctl','bootstrap',macos.DOMAIN,str(path)],check=True)
            cleanup.callback(subprocess.run,['/bin/launchctl','bootout',f'{macos.DOMAIN}/{label}'],check=True)
        page=wait_for(lambda:get('/'))
        token=re.search(r'name="csrf" value="([^"]+)"',page)[1]
        post(action='search')
        def scored():
            items=json.loads(get('/recommendations.json'))
            return items if items and items[0]['score'] is not None else None
        items=wait_for(scored)
        assert items[0]['score']==100 and items[0]['application_url']=='https://example.org/jobs/71'
        assert list(csv.DictReader(io.StringIO(get('/recommendations.csv'))))[0]['score']=='100'
        job=items[0]['id']
        detail=get(f'/job/{job}')
        version=re.search(r'name="version" value="(\d+)"',detail)[1]
        post(action='status',id=job,version=version,status='Applied')
        assert json.loads(get('/recommendations.json'))==[]
        assert 'Applied' in get('/history')
    print('PASS · isolated launchd agents, dashboard-triggered search, scoring, downloads and manual tracking')


if __name__=='__main__':
    if len(sys.argv)>1:
        agent_process(sys.argv[1])
    else:
        with tempfile.TemporaryDirectory(prefix='job-agent-mac-') as tmp:
            smoke(Path(tmp))
