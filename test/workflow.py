import csv
import io
import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
scratch=tempfile.TemporaryDirectory()
os.environ['JOB_AGENT_DATA']=scratch.name
import dashboard as ui
import macos
import store
import worker


class Connection:
    def __init__(self,raw):
        self.input=io.BytesIO(raw)
        self.response=io.BytesIO()

    def makefile(self,*args):
        return self.input

    def sendall(self,data):
        self.response.write(data)


def request(method,path,data=None,origin=ui.ORIGIN,host='127.0.0.1:8740'):
    payload=urlencode(data or {}).encode()
    headers=(f'{method} {path} HTTP/1.0\r\nHost: {host}\r\nOrigin: {origin}\r\n'
             f'Content-Type: application/x-www-form-urlencoded\r\nContent-Length: {len(payload)}\r\n\r\n')
    conn=Connection(headers.encode()+payload)
    ui.Handler(conn,('127.0.0.1',1234),object())
    return conn.response.getvalue().decode().split('\r\n\r\n',1)


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=scratch.name)
        self.addCleanup(tmp.cleanup)
        self.directory=Path(tmp.name)
        for module in (worker,store):
            replacement=patch.object(module,'DATA',self.directory)
            replacement.start()
            self.addCleanup(replacement.stop)
        store.init()
        self.p=dict(store.DEFAULTS,roles=['Security Researcher'],indeed=False,
                    boards={'fixture':'Fixture'},workable_boards={},resume_directory=tmp.name,resume_file='resume.txt')
        self.resume=self.directory/'resume.txt'
        self.resume.write_text('I write Python.')
        with store.db() as c:
            store.save(c,'preferences',self.p)
        self.report=dict(requirements=[
            dict(requirement='Python',weight=2,match='supported',job_quote='Python required.',resume_quote='I write Python.'),
            dict(requirement='Spanish',weight=1,match='supported',job_quote='Spanish preferred.',resume_quote='I speak Spanish.')],
            certifications=[],level='Intermediate',preference_notes='Spanish is unverified.')

    def job(self,jid):
        with store.db() as c:
            return c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()

    def act(self,jid,action,**fields):
        return request('POST','/action',dict(csrf=ui.TOKEN,id=jid,version=self.job(jid)['version'],action=action,**fields))

    def search(self,rows):
        def feed(url):
            if url.endswith('/jobs'):
                return {'jobs':rows}
            return {'content':'Python required. Spanish preferred.','first_published':'2026-12-01'}
        with patch.object(worker,'fetch',side_effect=feed),patch.object(worker,'ai',return_value=self.report):
            worker.search()

    def test_search_track_export(self):
        def posting(i,title,loc):
            return dict(id=i,title=title,location={'name':loc},absolute_url=f'https://example.org/jobs/{i}#apply')
        rows=[posting(1,'Security Researcher','Austin, TX'),posting(2,'Senior Security Researcher','Austin, TX'),
              posting(3,'Chef','Austin, TX'),posting(4,'Security Researcher','London, UK')]
        self.search(rows)
        self.search(rows)
        self.assertEqual(self.job(1)['status'],'New')
        with store.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],2)
            duplicate=store.record(c,company='Fixture',title=rows[0]['title'],location='Austin, TX 78701',
                                   url='https://www.indeed.com/viewjob?jk=1',source='Indeed',description='')
            self.assertEqual(duplicate,1)
        headers,page=request('GET','/')
        self.assertIn('200 OK',headers)
        self.assertLess(page.index('href="/job/1"'),page.index('href="/job/2"'))
        for fmt in ('json','csv'):
            headers,body=request('GET','/recommendations.'+fmt)
            self.assertIn('attachment;',headers)
            items=json.loads(body) if fmt=='json' else list(csv.DictReader(io.StringIO(body)))
            self.assertEqual([int(r['id']) for r in items],[1,2])
            self.assertEqual(int(items[0]['score']),67)
            self.assertIn('Spanish',items[0]['missing_qualifications'])
            self.assertIn('Python',str(items[0]['requirements']))
            self.assertIn('1 supported',items[0]['justification'])
            self.assertEqual(items[0]['application_url'],rows[0]['absolute_url'])
        detail=request('GET','/job/1')[1]
        self.assertIn('No supporting evidence found',detail)
        self.assertNotIn('Application draft',detail)
        old=self.job(1)['version']
        for status in store.STATUSES[1:]:
            self.assertIn('303 See Other',self.act(1,'status',status=status)[0])
            queued=json.loads(request('GET','/recommendations.json')[1])
            self.assertEqual(any(r['id']==1 for r in queued),status=='Interested')
            self.assertIn(status,request('GET','/history')[1])
        self.assertIn('409 Conflict',request('POST','/action',dict(action='status',csrf=ui.TOKEN,id=1,version=old,status='New'))[0])
        self.assertIn('409 Conflict',self.act(1,'status',status='Submitted')[0])
        self.assertIn('303 See Other',self.act(1,'status',status='New')[0])
        self.resume.write_text('Changed résumé.')
        items=json.loads(request('GET','/recommendations.json')[1])
        self.assertIsNone(items[0]['score'])
        self.assertIsNone(items[0]['missing_qualifications'])
        self.assertIn('Earlier résumé assessment',request('GET','/job/1')[1])
        with store.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM history WHERE job=1 AND event LIKE 'Status changed%'").fetchone()[0],6)

    def test_board_validation(self):
        row=dict(shortcode='x',title='Security Researcher',city='Austin',state='Texas',
                 url='https://example.org/work',application_url='https://example.org/apply?role=x',requirements='Python required.')
        with patch.object(worker,'fetch',return_value={'jobs':[row]}):
            worker.workable('board','Fixture',self.p)
        self.act(1,'status',status='Interested')
        for feed in ({'jobs':[],'paging':{'next':'cursor'}},{}):
            with patch.object(worker,'fetch',return_value=feed):
                try:
                    worker.workable('board','Fixture',self.p)
                except KeyError:
                    pass
            self.assertFalse(self.job(1)['expired'])
        with patch.object(worker,'fetch',return_value={'jobs':[]}):
            worker.workable('board','Fixture',self.p)
        self.assertTrue(self.job(1)['expired'])
        self.assertEqual(json.loads(request('GET','/recommendations.json')[1]),[])
        self.assertIn('Expired',request('GET','/history')[1])
        with patch.object(worker,'fetch',return_value={'jobs':[row]}):
            worker.workable('board','Fixture',self.p)
        self.assertFalse(self.job(1)['expired'])
        self.assertEqual(self.job(1)['status'],'Interested')

    def test_manual_and_routes(self):
        fields=dict(action='import',csrf=ui.TOKEN,title='=unsafe, "role"',company='André',location='TX',description='',
                    url='https://example.org/job',application_url='https://example.org/apply#start',published='')
        self.assertIn('403',request('POST','/action',fields,origin='null')[0])
        self.assertIn('403',request('GET','/',host='unknown.example')[0])
        self.assertIn('403',request('POST','/action',dict(fields,csrf='bad'))[0])
        self.assertIn('303',request('POST','/action',fields)[0])
        title=list(csv.DictReader(io.StringIO(request('GET','/recommendations.csv')[1])))[0]['title']
        self.assertEqual(title,"'"+fields['title'])
        self.assertEqual(json.loads(request('GET','/recommendations.json')[1])[0]['title'],fields['title'])
        self.assertIn('409',self.act(1,'assess')[0])
        self.assertIn('303',self.act(1,'availability',expired='1')[0])
        self.assertIn('303',self.act(1,'availability',expired='0')[0])
        for action in ('open','fill','approve','confirm','inspect','suggest','prepare_selected','prepare_form'):
            self.assertIn('409',self.act(1,action)[0])
        with patch('macos.kickstart') as kick,patch.object(ui.sys,'platform','darwin'):
            self.assertIn('303',request('POST','/action',dict(csrf=ui.TOKEN,action='search'))[0])
            kick.assert_called_once_with('search')

    def test_indeed(self):
        card=dict(title='Security Researcher',company='Fixture',location='TX',url='https://www.indeed.com/viewjob?jk=z')
        with patch.object(worker,'portal',return_value={'paused':True,'target':'search-tab'}):
            worker.indeed(self.p)
        with patch.object(worker,'portal',side_effect=AssertionError('retried paused search')):
            self.assertIn('Paused',worker.indeed(self.p))
        with patch.object(worker,'portal',return_value={'cards':[card]}) as browser:
            self.assertEqual(worker.indeed(self.p,True),'Completed')
            browser.assert_called_once_with(action='search',target='search-tab')
        with patch.object(worker,'portal',return_value={'paused':True,'target':'detail'}):
            worker.refresh_indeed()
        self.assertFalse(self.job(1)['expired'])
        with patch.object(worker,'portal',return_value={'expired':True}):
            worker.details(1)
        self.assertTrue(self.job(1)['expired'])

    def test_legacy_migration(self):
        # Reconstruct the original schema and records independently of the new initializer.
        path=self.directory/'legacy'
        path.mkdir()
        with patch.object(store,'DATA',path):
            with store.db() as c:
                c.executescript("""
                CREATE TABLE jobs(id INTEGER PRIMARY KEY,company TEXT,title TEXT,location TEXT,url TEXT UNIQUE,
                description TEXT,published TEXT,source TEXT,found TEXT,stage TEXT DEFAULT 'Listed',assessment TEXT,
                resume_hash TEXT,version INTEGER DEFAULT 1,target TEXT,form TEXT,answers TEXT,priority INTEGER DEFAULT 0);
                CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE selected_jobs(batch TEXT,job INTEGER,result TEXT,PRIMARY KEY(batch,job));
                """)
                for i,stage in enumerate(('Listed','Reviewed','Preparing','Paused','Form review','Fill attempted','Approved for submission','Submitted'),1):
                    c.execute('INSERT INTO jobs(id,stage,answers) VALUES (?,?,?)',(i,stage,'legacy payload'))
                c.execute("INSERT INTO selected_jobs VALUES ('old',2,NULL)")
                prefs=dict(self.p,application_email='kept@example.org')
                store.save(c,'preferences',prefs)
                store.save(c,'last_search',{'time':'previous'})
            store.init()
            with store.db() as c:
                store.event(c,8,'Existing submission receipt')
                before=[tuple(r) for r in c.execute('SELECT * FROM jobs')]
                statuses=[r['status'] for r in c.execute('SELECT status FROM jobs ORDER BY id')]
                self.assertEqual(statuses,['New']+['Interested']*6+['Applied'])
                self.assertEqual(c.execute('SELECT COUNT(*) FROM jobs WHERE answers=?',('legacy payload',)).fetchone()[0],8)
            store.init()
            with store.db() as c:
                self.assertEqual(before,[tuple(r) for r in c.execute('SELECT * FROM jobs')])
                self.assertEqual(store.setting(c,'preferences'),prefs)
                self.assertEqual(store.setting(c,'last_search'),{'time':'previous'})
                self.assertEqual(c.execute('SELECT event FROM history').fetchone()[0],'Existing submission receipt')
                self.assertEqual(c.execute('SELECT COUNT(*) FROM selected_jobs').fetchone()[0],1)
            fields={}
            for key,value in prefs.items():
                if isinstance(value,bool):
                    if value: fields[key]='on'
                elif isinstance(value,dict): fields[key]='\n'.join(k+' = '+v for k,v in value.items())
                elif isinstance(value,list): fields[key]='\n'.join(value)
                else: fields[key]='' if value is None else str(value)
            fields.pop('application_email')
            self.assertEqual(ui.parse_prefs(fields,prefs),prefs)

    def test_filters_after_preference_change(self):
        board=[dict(id=8,title='Security Researcher',location={'name':'Austin, TX'},absolute_url='https://example.org/8')]
        self.search(board)
        with store.db() as c:
            store.save(c,'preferences',dict(self.p,location='Canada'))
        self.assertEqual(json.loads(request('GET','/recommendations.json')[1]),[])
        self.assertIn('Security Researcher',request('GET','/history')[1])
        self.assertFalse(self.job(1)['expired'])

    @unittest.skipUnless(sys.platform=='darwin','PDFKit is a macOS framework')
    def test_pdfkit_resume(self):
        # Build a one-page fixture with a standard font and proper PDF cross-references.
        stream=b'BT /F1 12 Tf 20 150 Td (Synthetic resume) Tj ET'
        objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                 b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
                 b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
                 b'<< /Length %d >>\nstream\n'%len(stream)+stream+b'\nendstream']
        data=bytearray(b'%PDF-1.4\n')
        offsets=[]
        for i,value in enumerate(objects,1):
            offsets.append(len(data))
            data.extend(b'%d 0 obj\n'%i+value+b'\nendobj\n')
        xref=len(data)
        data.extend(b'xref\n0 6\n0000000000 65535 f \n')
        for offset in offsets:
            data.extend(b'%010d 00000 n \n'%offset)
        data.extend(b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%xref)
        (self.directory/'cv.pdf').write_bytes(data)
        with patch.object(store.shutil,'which',return_value=None):
            self.assertIn('Synthetic resume',store.resume(dict(self.p,resume_file='cv.pdf'))[2])

    def test_macos_agents(self):
        with patch.object(Path,'home',return_value=self.directory):
            agents=list(macos.agents())
        for agent in agents:
            self.assertEqual(plistlib.loads(plistlib.dumps(agent)),agent)
            self.assertTrue(Path(agent['ProgramArguments'][0]).exists())
        self.assertEqual(agents[2]['StartCalendarInterval'],[dict(Weekday=i,Hour=9,Minute=0) for i in range(1,6)])


if __name__=='__main__':
    unittest.main(verbosity=2)
