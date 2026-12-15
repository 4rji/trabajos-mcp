from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import csv
import io
import os
import secrets


import html
import json
import re
import sys
import sqlite3
import subprocess
import zipfile
from xml.etree import ElementTree

from store import DEFAULTS, ROOT, STATUSES, availability, db, event, init, now, record, resume, save, setting, validate
from worker import assess, details, exclusive, indeed, matches_search, preferences_id, priority

PORT=int(os.environ.get('JOB_AGENT_PORT','8740'))
ORIGIN=f'http://127.0.0.1:{PORT}'
BIND_ADDRESS=os.environ.get('JOB_AGENT_BIND','127.0.0.1')
PUBLIC_ORIGIN=os.environ.get('JOB_AGENT_ORIGIN',ORIGIN).rstrip('/')
public_url=urlsplit(PUBLIC_ORIGIN)
if (public_url.scheme not in ('http','https') or not public_url.hostname or
        public_url.username is not None or public_url.password is not None or
        public_url.path or public_url.query or public_url.fragment):
    raise ValueError('JOB_AGENT_ORIGIN must be the browser origin, such as http://192.168.1.50:8740')
ALLOWED_ORIGINS={urlsplit(ORIGIN).netloc:ORIGIN,public_url.netloc:PUBLIC_ORIGIN}
TOKEN=secrets.token_urlsafe(32)


def esc(value):
    return html.escape(str(value),quote=True)


def field(name,value='',kind='text'):
    return f'<input type="{kind}" name="{esc(name)}" value="{esc(value)}">'


def area(name,value='',rows=4):
    return f'<textarea name="{esc(name)}" rows="{rows}">{esc(value)}</textarea>'


def form(action,button,inner='',job=None):
    fields=field('csrf',TOKEN,'hidden')+field('action',action,'hidden')
    if job:
        fields+=field('id',job['id'],'hidden')+field('version',job['version'],'hidden')
    return '<form method="post" action="/action">'+fields+inner+'<button>'+esc(button)+'</button></form>'


def layout(title,body):
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · Job desk</title><link rel="stylesheet" href="/style.css"><header><nav><a class="brand" href="/">Job desk</a><a href="/">Recommendations</a><a href="/history">Tracking</a><a href="/preferences">Search preferences</a></nav></header><main><h1>{esc(title)}</h1>{body}</main></html>'''


def pref_screen(p):
    labels={'roles':'Target roles','work_modes':'Work arrangements','languages':'Priority languages','levels':'Preferred experience levels','priority_employers':'Priority employers and sectors'}
    body='<p>Use one entry per line in list fields.</p><div class="grid">'
    for k,label in labels.items():
        body+=f'<label>{label}'+area(k,'\n'.join(p[k]),6 if k=='roles' else 3)+'</label>'
    for k,label in [('location','Search location'),('recent_days','Prioritize postings from the last N days'),('senior_minimum_fit','Minimum fit for senior roles (0–100)'),('salary_minimum_usd','Minimum annual salary in USD (optional)'),('resume_directory','Résumé directory'),('resume_file','Résumé filename (optional if directory contains one)')]:
        body+=f'<label>{label}'+field(k,'' if p[k] is None else p[k])+'</label>'
    body+='<label>Official Greenhouse boards · token = employer'+area('boards','\n'.join(k+' = '+v for k,v in p['boards'].items()))+'</label>'
    body+='<label>Official Workable boards · token = employer'+area('workable_boards','\n'.join(k+' = '+v for k,v in p['workable_boards'].items()))+'</label></div>'
    for k,label in [('relocation','Open to relocation'),('frequent_travel','Open to frequent travel'),('indeed','Search Indeed')]:
        checked=' checked' if p[k] else ''
        body+=f'<label class="check"><input type="checkbox" name="{k}"{checked}> {label}</label>'
    return layout('Search preferences',form('prefs','Save preferences',body))


def parse_prefs(d, previous=None):
    p=dict(DEFAULTS if previous is None else previous)
    for k,default in DEFAULTS.items():
        if k=='application_email':
            continue
        value=d.get(k,'').strip()
        if type(default) is bool:
            p[k]=k in d
        elif isinstance(default,list):
            p[k]=[s.strip() for s in value.splitlines() if s.strip()]
        elif isinstance(default,dict):
            try:
                p[k]=dict(tuple(s.strip() for s in line.split('=',1)) for line in value.splitlines() if line.strip())
            except ValueError:
                raise ValueError('Each board needs a token = employer line.') from None
        elif type(default) is int or default is None:
            p[k]=None if default is None and not value else int(value)
        else:
            p[k]=value
    validate(p)
    return p


def current_digest(p):
    try:
        return resume(p)[1]
    except (ValueError,OSError,subprocess.SubprocessError,zipfile.BadZipFile,ElementTree.ParseError):
        return None


def current_assessment(job,digest,p):
    report=json.loads(job['assessment'] or '{}')
    if digest and job['resume_hash']==digest and report.get('preferences_id')==preferences_id(p):
        return report
    return {}


def ranked_jobs(c,p,digest,tracking=False):
    where="" if tracking else "WHERE expired=0 AND status IN ('New','Interested')"
    items=[]
    for job in c.execute(f'SELECT * FROM jobs {where} ORDER BY id DESC'):
        if not tracking and not matches_search(job,p):
            continue
        report=current_assessment(job,digest,p)
        fit=report.get('score',-1)
        senior=re.search(r'\b(senior|sr|staff|principal|lead)\b',job['title']+' '+report.get('level',''),re.I)
        lower=senior and fit<p['senior_minimum_fit']
        rank=(not lower,fit//10,priority(job,p,report),fit)
        items.append((rank,job,report))
    items.sort(key=lambda item:item[0],reverse=True)
    return items


def explanation(report):
    if not report:
        return 'Awaiting a current résumé comparison.'
    requirements=report['requirements']
    counts=[sum(r['match']==match for r in requirements) for match in ('supported','partial','missing')]
    return (f"{report['score']}/100 · {counts[0]} supported, {counts[1]} partial, {counts[2]} missing. "
            "Required qualifications count twice. Partial matches earn half credit.")


def gaps(report):
    return [r['requirement'] for r in report.get('requirements',[]) if r['match']=='missing']


EXPORT_FIELDS=('id','company','title','location','source','published','status','application_url','score',
               'justification','missing_qualifications','requirements')


def export(c,p,fmt):
    rows=[]
    for _,job,report in ranked_jobs(c,p,current_digest(p)):
        row={k:job[k] for k in EXPORT_FIELDS[:7]}
        row.update(application_url=job['application_url'] or job['url'],score=report.get('score'),
                   justification=explanation(report),missing_qualifications=gaps(report) if report else None,
                   requirements=report.get('requirements'))
        rows.append(row)
    if fmt=='json':
        return json.dumps(rows,ensure_ascii=False,indent=2)+'\n'
    output=io.StringIO(newline='')
    writer=csv.DictWriter(output,fieldnames=EXPORT_FIELDS)
    writer.writeheader()
    for row in rows:
        for k,v in row.items():
            if isinstance(v,list):
                row[k]=json.dumps(v,ensure_ascii=False)
            elif isinstance(v,str) and (v.startswith(('\t','\n','\r')) or v.lstrip().startswith(('=','+','-','@'))):
                row[k]="'"+v
        writer.writerow(row)
    return output.getvalue()


def queue(c,p,archive=False):
    digest=current_digest(p)
    items=ranked_jobs(c,p,digest,archive)
    body='<div class="bar"><a href="/import">Add listing</a>'
    if not archive:
        body+='<a href="/recommendations.json">Export JSON</a><a href="/recommendations.csv">Export CSV</a>'
    body+='</div>'
    if not digest and not archive:
        body+='<aside>Select a readable résumé in Search preferences to enable scoring.</aside>'
    if not archive:
        status=setting(c,'last_search')
        body+=form('search','Run search')
        started=setting(c,'search_started','')
        if started and (not status or started>status['time']):
            body+='<p>Search started '+esc(started)+'. Refresh to see results.</p>'
        if status:
            body+='<details><summary>Search status · '+esc(status['time'])+'</summary>'+''.join(f'<p><b>{esc(k)}</b> {esc(v)}</p>' for k,v in status['sources'].items())+'</details>'
        if setting(c,'indeed_pause'):
            body+=form('resume_search','Resume Indeed')+form('reset_search','Clear closed search tab')
        if setting(c,'detail_pause'):
            jid=int(setting(c,'detail_pause')['id'])
            body+=f'<aside>Indeed is paused on a listing. <a href="/job/{jid}">Review listing</a></aside>'
    if items:
        body+='<div class="table"><table><thead><tr><th>Opportunity</th><th>Compatibility</th><th>Status</th><th>Published</th></tr></thead><tbody>'
        for _,j,report in items:
            url=esc(j['application_url'] or j['url'])
            score=str(report['score'])+' / 100' if report else 'Unscored'
            status=esc(j['status'])+(' · Expired' if j['expired'] else '')
            body+=f'<tr><td><a href="/job/{j["id"]}"><strong>{esc(j["title"])}</strong></a><small>{esc(j["company"])} · {esc(j["location"])}</small><a rel="noreferrer" href="{url}">Application link</a></td><td>{score}</td><td>{status}</td><td>{esc(j["published"][:10]) or "Unknown"}</td></tr>'
        body+='</tbody></table></div>'
    else:
        body+='<p>No tracked jobs yet.</p>' if archive else '<p>No recommended jobs. Run a search or add a listing.</p>'
    return layout('Application tracking' if archive else 'Recommended jobs',body)


def job_screen(c,j,p):
    a=json.loads(j['assessment'] or '{}')
    fresh=current_assessment(j,current_digest(p),p)
    url=esc(j['application_url'] or j['url'])
    b=f'<p>{esc(j["company"])} · {esc(j["location"])} · {esc(j["source"])}</p><p><a rel="noreferrer" href="{url}">Open application link</a></p>'
    options=''.join(f'<option{" selected" if status==j["status"] else ""}>{status}</option>' for status in STATUSES)
    b+=form('status','Save status','<label>Tracking status<select name="status">'+options+'</select></label>',j)
    if j['expired']:
        b+='<aside>This posting is marked expired.</aside>'
    b+=form('availability','Mark available' if j['expired'] else 'Mark expired',field('expired','0' if j['expired'] else '1','hidden'),j)
    b+='<details><summary>Job description</summary><pre>'+esc(j['description'] or 'Full description needed.')+'</pre></details>'
    if j['source']=='Indeed':
        b+=form('capture','Check Indeed listing',job=j)
        if (setting(c,'detail_pause') or {}).get('id')==j['id']:
            b+=form('reset_detail','Clear closed detail tab',job=j)
    b+='<details><summary>Edit job requirements</summary>'+form('description','Save description',area('description',j['description'],10),j)+'</details>'
    if not j['expired']:
        b+=form('assess','Compare résumé',job=j)
    if a:
        heading='Résumé compatibility' if fresh else 'Earlier résumé assessment'
        b+=f'<section><h2>{heading}</h2><p>{esc(explanation(a))}</p><p>{esc(a["resume_name"])} · {esc(a["level"])}</p><h3>Missing qualifications</h3>'
        missing=gaps(a)
        b+='<ul>'+''.join('<li>'+esc(r)+'</li>' for r in missing)+'</ul>' if missing else '<p>None identified.</p>'
        b+='<h3>Qualification evidence</h3><ul>'
        for r in a['requirements']:
            b+='<li><b>'+esc(r['requirement'])+'</b> · '+esc(r['match'])+'<small>Posting · '+esc(r['job_quote'])+'</small><small>Résumé · '+esc(r['resume_quote'] or 'No supporting evidence found')+'</small></li>'
        b+='</ul><h3>Certifications</h3><p>'+esc(' · '.join(a['certifications']) or 'None identified')+'</p><p>'+esc(a['preference_notes'])+'</p></section>'
    b+='<section><h2>History</h2>'
    for row in c.execute('SELECT occurred,event FROM history WHERE job=? ORDER BY id DESC',(j['id'],)):
        b+='<p><time>'+esc(row['occurred'])+'</time> '+esc(row['event'])+'</p>'
    return layout(j['title'],b+'</section>')


def job_action(action,d):
    jid=int(d['id'])
    with exclusive('job-'+str(jid)),db() as c:
        if action in ('status','description','availability'):
            c.execute('BEGIN IMMEDIATE')
        j=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
        if not j or j['version']!=int(d['version']):
            raise ValueError('This listing changed. Reload it before editing.')
        if action=='status' and d.get('status') in STATUSES:
            if d['status']!=j['status']:
                c.execute('UPDATE jobs SET status=?,version=version+1 WHERE id=?',(d['status'],jid))
                event(c,jid,f"Status changed from {j['status']} to {d['status']}")
        elif action=='availability' and d.get('expired') in ('0','1'):
            availability(c,jid,d['expired']=='1')
        elif action=='description' and d.get('description','').strip():
            c.execute('UPDATE jobs SET description=?,assessment=NULL,resume_hash=NULL,version=version+1 WHERE id=?',(d['description'][:50000],jid))
            event(c,jid,'Job requirements edited')
        elif action=='assess':
            assess(jid)
        elif action in ('capture','reset_detail') and j['source']=='Indeed':
            with exclusive('search'):
                if action=='capture':
                    details(jid)
                elif (setting(c,'detail_pause') or {}).get('id')==jid:
                    save(c,'detail_pause',None)
        else:
            raise ValueError('Invalid job action or value.')
    return '/job/'+str(jid)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self,status,content,typ='text/html; charset=utf-8',filename=None):
        raw=content.encode()
        self.send_response(status)
        self.send_header('Content-Type',typ)
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get('Host') not in ALLOWED_ORIGINS:
            return self.send_error(403)
        path=urlsplit(self.path).path
        with db() as c:
            p=setting(c,'preferences')
            if path in ('/','/history'):
                return self.send(200,queue(c,p,path=='/history'))
            if path=='/preferences':
                return self.send(200,pref_screen(p))
            if path in ('/recommendations.csv','/recommendations.json'):
                fmt=path.rsplit('.',1)[1]
                typ='text/csv' if fmt=='csv' else 'application/json'
                return self.send(200,export(c,p,fmt),typ+'; charset=utf-8',path[1:])
            if path=='/style.css':
                return self.send(200,(ROOT/'style.css').read_text(),'text/css')
            if path=='/import':
                fields=''.join('<label>'+label+field(key)+'</label>' for key,label in [('company','Employer'),('title','Job title'),('location','Location'),('url','Listing URL (HTTPS)'),('application_url','Direct application URL (optional, HTTPS)'),('published','Publication date (optional, YYYY-MM-DD)')])
                return self.send(200,layout('Add a listing',form('import','Add listing',fields+'<label>Full job requirements'+area('description',rows=8)+'</label>')))
            if re.fullmatch('/job/[0-9]+',path):
                j=c.execute('SELECT * FROM jobs WHERE id=?',(int(path.split('/')[-1]),)).fetchone()
                if j:
                    return self.send(200,job_screen(c,j,p))
        self.send_error(404)

    def do_POST(self):
        expected_origin=ALLOWED_ORIGINS.get(self.headers.get('Host'))
        if self.path!='/action' or not expected_origin or self.headers.get('Origin')!=expected_origin or self.headers.get_content_type()!='application/x-www-form-urlencoded':
            return self.send_error(403)
        return_path='/'
        try:
            size=int(self.headers['Content-Length'])
            if not 0<size<=512000:
                return self.send_error(413)
            fields=parse_qs(self.rfile.read(size).decode(),keep_blank_values=True,max_num_fields=1000)
            d={k:v[-1] for k,v in fields.items()}
            if not secrets.compare_digest(d.get('csrf',''),TOKEN):
                return self.send_error(403)
            action=d['action']
            dest='/'
            if action=='prefs':
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    save(c,'preferences',parse_prefs(d,setting(c,'preferences')))
                dest='/preferences'
            elif action=='import':
                with db() as c:
                    jid=record(c,application_url=d.get('application_url'),**{k:d[k] for k in ('company','title','location','url','description','published')})
                dest='/job/'+str(jid)
            elif action=='search':
                if sys.platform=='darwin':
                    from macos import kickstart
                    kickstart('search')
                else:
                    subprocess.run(['systemctl','--user','start','--no-block','job-agent-search.service'],check=True,timeout=10)
            elif action in ('resume_search','reset_search'):
                with exclusive('search'):
                    if action=='reset_search':
                        with db() as c:
                            save(c,'indeed_pause',None)
                    else:
                        with db() as c:
                            p=setting(c,'preferences')
                        if p['indeed']:
                            result=indeed(p,True)
                            with db() as c:
                                status=setting(c,'last_search',{'sources':{}})
                                status['time']=now()
                                status['sources']['Indeed']=result
                                save(c,'last_search',status)
            else:
                return_path='/job/'+str(int(d['id']))
                dest=job_action(action,d)
            self.send_response(303)
            self.send_header('Location',dest)
            self.end_headers()
        except (ValueError,KeyError,OSError,sqlite3.Error,subprocess.SubprocessError,zipfile.BadZipFile,ElementTree.ParseError) as e:
            message=str(e) if isinstance(e,ValueError) else 'Operation unavailable. Check the desktop session, résumé file and service status.'
            label='Return to recommendations' if return_path=='/' else 'Return to this listing'
            self.send(409,layout('Review needed','<p>'+esc(message)+'</p><p><a href="'+return_path+'">'+label+'</a></p>'))


if __name__=='__main__':
    init()
    with ThreadingHTTPServer((BIND_ADDRESS,PORT),Handler) as server:
        server.serve_forever()
