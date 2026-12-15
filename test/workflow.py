import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

tmp=tempfile.TemporaryDirectory()
os.environ['JOB_AGENT_DATA']=tmp.name
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
import dashboard as ui
import worker
from store import *


class Workflow(unittest.TestCase):
    def setUp(self):
        init()
        with db() as c:
            for t in ('aliases','history','jobs'):
                c.execute('DELETE FROM '+t)
            self.p=dict(DEFAULTS,resume_directory=tmp.name,resume_file='resume.txt')
            save(c,'preferences',self.p)
            self.j=record(c,company='Fixture Co',title='Product Security Engineer',location='Austin, TX',url='https://example.org/jobs/42',description='Python required. Spanish preferred.')
        (Path(tmp.name)/'resume.txt').write_text('I write Python.')
    def row(self):
        with db() as c:
            return c.execute('SELECT * FROM jobs WHERE id=?',(self.j,)).fetchone()
    def act(self,action,**d):
        return ui.job_action(action,dict(id=self.j,version=self.row()['version'],**d))
    def assess(self):
        result=dict(requirements=[
            dict(requirement='Python',weight=2,match='supported',job_quote='Python required.',resume_quote='I write Python.'),
            dict(requirement='Spanish',weight=1,match='supported',job_quote='Spanish preferred.',resume_quote='I speak Spanish.')],
            certifications=[],level='Intermediate',preference_notes='Spanish is unverified.')
        with patch.object(worker,'ai',return_value=result):
            self.act('assess')
    def test_approval(self):
        with self.assertRaises(ValueError):
            self.act('confirm')
        self.assess()
        report=json.loads(self.row()['assessment'])
        self.assertEqual(report['score'],67)
        self.assertEqual(report['requirements'][1]['match'],'missing')
        self.assertNotIn('Spanish',report['draft'])
        with patch.object(ui,'portal',return_value={'target':'test-tab'}):
            self.act('open')
        with patch.object(ui,'portal',return_value={'paused':True}):
            self.act('inspect')
        self.assertEqual(self.row()['stage'],'Paused')
        with self.assertRaises(ValueError):
            self.act('approve',verified='on')
        inspected=dict(target='test-tab',fields=[dict(label='Skill',type='text')],origin='https://example.org',signature='fixture')
        with patch.object(ui,'portal',return_value=inspected):
            self.act('inspect')
        with patch.object(ui,'portal',return_value={'filled':True}) as portal:
            self.act('fill',answer_0='Python')
            self.assertEqual(portal.call_args.kwargs['answers'],{'0':'Python'})
        self.assertEqual(self.row()['stage'],'Preparing')
        with self.assertRaises(ValueError):
            self.act('confirm')
        with patch.object(ui,'portal',return_value=inspected):
            self.act('approve',verified='on')
        self.act('confirm')
        self.assertEqual(self.row()['stage'],'Submitted')
        with self.assertRaises(ValueError):
            self.act('open')
        with db() as c:
            jid=record(c,company='Fixture Co',title='Product Security Engineer',location='Austin, TX 78701',url='https://www.indeed.com/viewjob?jk=abc&utm_source=x',source='Indeed',description='')
            self.assertEqual(jid,self.j)
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
            self.assertNotIn('Product Security Engineer',ui.queue(c,self.p))
    def test_resume_changed(self):
        self.assess()
        (Path(tmp.name)/'resume.txt').write_text('Different document.')
        with self.assertRaises(ValueError):
            self.act('open')
    def test_portals(self):
        board={'jobs':[dict(id=42,title='Security Researcher',location={'name':'Austin, TX'},absolute_url='https://example.org/42'),dict(id=23,title='Security Researcher',location={'name':'London, UK'},absolute_url='https://example.org/23')]}
        with patch.object(worker,'fetch',side_effect=[board,dict(content='&lt;p&gt;Research experience required.&lt;/p&gt;',first_published='2026-12-06')]):
            worker.board('fixture','Fixture Co',self.p)
        w={'jobs':[dict(title='Security Engineer II, Application Security',city='Austin',state='Texas',country='United States',url='https://example.org/77',description='<p>Research</p>',shortcode='77')]}
        with patch.object(worker,'fetch',return_value=w):
            worker.workable('demo','Demo Co',self.p)
        with db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],3)
            self.assertEqual(c.execute("SELECT published FROM jobs WHERE source='Greenhouse / fixture'").fetchone()[0],'2026-12-06')
        p=dict(self.p,roles=['Security Researcher'])
        with patch.object(worker,'portal',return_value={'paused':True,'target':'search-tab'}):
            worker.indeed(p)
        with patch.object(worker,'portal',side_effect=AssertionError('Retried a paused search')):
            self.assertIn('Paused',worker.indeed(p))
        with patch.object(worker,'portal',return_value={'cards':[]}) as browser:
            self.assertEqual(worker.indeed(p,True),'Completed')
            browser.assert_called_once_with(action='search',target='search-tab')
    def test_http(self):
        # Real HTTP request parsing and route handling using in-memory sockets.
        class Connection:
            def __init__(self,raw):
                self.input=io.BytesIO(raw)
                self.response=io.BytesIO()
            def makefile(self,*args): return self.input
            def sendall(self,data): self.response.write(data)
        def request(method,path,body='',origin=ui.ORIGIN,host='127.0.0.1:8740'):
            raw=(f'{method} {path} HTTP/1.0\r\nHost: {host}\r\nOrigin: {origin}\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(body)}\r\n\r\n'+body).encode()
            conn=Connection(raw)
            ui.Handler(conn,('127.0.0.1',1234),object())
            return conn.response.getvalue().decode()
        self.assertIn('200 OK',request('GET','/'))
        self.assertIn('Trail of Bits',request('GET','/preferences'))
        self.assertIn('Job description',request('GET',f'/job/{self.j}'))
        self.assertIn('403 Forbidden',request('POST','/action','csrf=bogus'))
        form=urlencode(dict(action='prior',csrf=ui.TOKEN,id=self.j,version=self.row()['version']))
        self.assertIn('403 Forbidden',request('POST','/action',form,'https://example.org'))
        host='192.168.1.50:8740'
        remote='http://'+host
        with patch.dict(ui.ALLOWED_ORIGINS,{host:remote}):
            self.assertIn('200 OK',request('GET','/',host=host))
            self.assertIn('403 Forbidden',request('GET','/',host='unknown.example'))
            self.assertIn('403 Forbidden',request('POST','/action',form,ui.ORIGIN,host))
            self.assertIn('303 See Other',request('POST','/action',form,remote,host))
        self.assertIn('Submitted',request('GET','/history'))
        self.assertIn('409 Conflict',request('POST','/action',form))
    def test_no_resume(self):
        (Path(tmp.name)/'resume.txt').unlink()
        with self.assertRaises(ValueError):
            self.act('assess')
        self.assertIsNone(self.row()['assessment'])
    def test_settings_round_trip(self):
        fields={}
        for k,v in self.p.items():
            if v is True: fields[k]='on'
            elif isinstance(v,dict): fields[k]='\n'.join(k+' = '+v for k,v in v.items())
            elif isinstance(v,list): fields[k]='\n'.join(v)
            elif v is not False: fields[k]='' if v is None else str(v)
        self.assertEqual(ui.parse_prefs(fields),self.p)


if __name__=='__main__':
    unittest.main(verbosity=2)
