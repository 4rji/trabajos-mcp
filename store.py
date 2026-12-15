from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
import hashlib
import html
import json
import os
import re
import sqlite3
import subprocess
import zipfile
from xml.etree import ElementTree

os.umask(0o077)
ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('JOB_AGENT_DATA', Path.home() / '.local/share/job-agent'))
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
DEFAULTS = json.loads((ROOT / 'config/preferences.json').read_text())


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def db():
    con = sqlite3.connect(DATA / 'jobs.sqlite3', timeout=20)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
              id INTEGER PRIMARY KEY, company TEXT NOT NULL,title TEXT NOT NULL,
              location TEXT NOT NULL,url TEXT NOT NULL UNIQUE, description TEXT NOT NULL,
              published TEXT NOT NULL, source TEXT NOT NULL, found TEXT NOT NULL,
              stage TEXT NOT NULL DEFAULT 'Listed', assessment TEXT, resume_hash TEXT,
              version INTEGER NOT NULL DEFAULT 1, target TEXT, form TEXT, answers TEXT,
              priority INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS aliases (identity TEXT PRIMARY KEY, job INTEGER REFERENCES jobs);
            CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY,job INTEGER REFERENCES jobs,
              occurred TEXT NOT NULL,event TEXT NOT NULL);
        """)
        c.execute('INSERT OR IGNORE INTO settings VALUES (?,?)', ('preferences',json.dumps(DEFAULTS)))


def setting(c, name, default=None):
    row = c.execute('SELECT value FROM settings WHERE key=?',(name,)).fetchone()
    return json.loads(row[0]) if row else default


def save(c, name, value):
    c.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(name,json.dumps(value)))


def event(c, job, message):
    c.execute('INSERT INTO history(job,occurred,event) VALUES (?,?,?)',(job,now(),message))


def clean_url(url):
    p = urlsplit(url.strip())
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port not in (None,443):
        raise ValueError('A public HTTPS listing URL is required.')
    host = p.hostname.lower()
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', host) or host.endswith(('.local','.localhost','.internal')):
        raise ValueError('Use the public employer or job board URL.')
    q = parse_qs(p.query)
    if (host == 'indeed.com' or host.endswith('.indeed.com')) and (q.get('jk') or q.get('vjk')):
        return 'https://www.indeed.com/viewjob?' + urlencode({'jk':(q.get('jk') or q['vjk'])[0]})
    q = {k:v for k,v in q.items() if k.lower() not in ('source','ref','gh_src','token','code','state','access_token') and not k.startswith('utm_')}
    return urlunsplit(('https',host,p.path.rstrip('/') or '/',urlencode(sorted(q.items()),doseq=True),''))


def norm(value):
    return ' '.join(re.findall(r'[a-z0-9]+',value.lower()))


def record(c, *, company, title, location, url, description, published='', source='Manual', identity=None):
    url = clean_url(url)
    if not c.in_transaction:
        c.execute('BEGIN IMMEDIATE')
    if not company.strip() or not title.strip():
        raise ValueError('Employer and job title are required.')
    keys = [url]
    if identity:
        keys.append(identity)
    # Merge independently sourced copies only on an exact employer, title and location.
    company_key = norm(company).removesuffix(' inc')
    if company_key in ('spacex starlink', 'space exploration technologies corp'):
        company_key = 'spacex'
    locality = re.sub(r'\b\d{5}(?:-\d{4})?\b', '', location)
    if source=='Indeed':
        title = re.sub(r'^new\s*\n','',title,flags=re.I)
    fingerprint = '|'.join(map(norm,(company_key,title,locality)))
    match = None
    for key in keys:
        match = c.execute('SELECT job FROM aliases WHERE identity=?',(key,)).fetchone()
        if match:
            break
    if not match and location:
        match = c.execute('SELECT a.job FROM aliases a JOIN jobs j ON a.job=j.id WHERE a.identity=? AND j.source<>?',(fingerprint,source)).fetchone()
    if match:
        jid = match[0]
        old = c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
        prefer_official=source.startswith(('Greenhouse / ','Workable / ')) and old['source'] in ('Manual','Indeed')
        if old['stage'] in ('Listed','Reviewed') and prefer_official:
            c.execute('UPDATE jobs SET url=?,source=? WHERE id=?',(url,source,jid))
        if old['stage'] in ('Listed','Reviewed') and (old['source']==source or prefer_official) and description and description != old['description']:
            c.execute("UPDATE jobs SET description=?,published=?,assessment=NULL,resume_hash=NULL,stage='Listed',version=version+1 WHERE id=?", (description,published,jid))
    else:
        jid = c.execute('INSERT INTO jobs(company,title,location,url,description,published,source,found) VALUES (?,?,?,?,?,?,?,?)',
                        (company.strip(),title.strip(),location.strip(),url,description[:50000],published,source,now())).lastrowid
        event(c,jid,'Listing imported')
    for key in keys + ([fingerprint] if location else []):
        c.execute('INSERT OR IGNORE INTO aliases VALUES (?,?)',(key,jid))
    return jid


def resume(prefs):
    directory = Path(prefs['resume_directory']).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError('Create the configured résumé directory.')
    files = sorted(f for f in directory.iterdir() if not f.is_symlink() and f.is_file() and f.suffix.lower() in ('.txt','.md','.docx','.pdf'))
    name = prefs['resume_file']
    files = [f for f in files if f.name == name] if name else files
    if len(files) != 1:
        raise ValueError('Add a résumé, or select one filename in Search preferences.')
    path = files[0]
    raw = path.read_bytes()
    if len(raw) > 12_000_000:
        raise ValueError('Résumé exceeds 12 MB.')
    if path.suffix.lower() == '.pdf':
        import shutil
        if not shutil.which('pdftotext'):
            raise ValueError('PDF extraction requires poppler-utils. Plain text also works.')
        text = subprocess.check_output(['pdftotext','-layout',str(path),'-'],timeout=30).decode()
    elif path.suffix.lower() == '.docx':
        with zipfile.ZipFile(path) as z:
            if z.getinfo('word/document.xml').file_size > 4_000_000:
                raise ValueError('DOCX is too large.')
            xml = ElementTree.fromstring(z.read('word/document.xml'))
            text = '\n'.join(''.join(t.text or '' for t in para.findall('.//{*}t')) for para in xml.findall('.//{*}p'))
    else:
        text = raw.decode('utf-8-sig')
    if not text.strip() or len(text)>100000:
        raise ValueError('Use a text-readable résumé of up to 100,000 characters.')
    return path, hashlib.sha256(raw).hexdigest(), text


def validate(p):
    if not isinstance(p,dict) or set(p) != set(DEFAULTS):
        raise ValueError('Keep all preference keys shown in the editor.')
    for key,default in DEFAULTS.items():
        value=p[key]
        if key=='salary_minimum_usd':
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError('Use a positive salary in USD or null.')
        elif type(value) is not type(default):
            raise ValueError('Invalid type for '+key)
        if isinstance(default,list) and not all(isinstance(s,str) and s.strip() for s in value):
            raise ValueError('Enter text values for '+key)
    if not p['roles'] or not p['location'].strip() or not 1<=p['recent_days']<=365 or not 0<=p['senior_minimum_fit']<=100:
        raise ValueError('Check roles, location, freshness window and senior fit threshold.')
    if not p['resume_directory'].strip() or Path(p['resume_file']).name != p['resume_file']:
        raise ValueError('Specify a résumé directory and an optional filename.')
    for slug,name in [*p['boards'].items(),*p['workable_boards'].items()]:
        if not re.fullmatch('[a-z0-9_-]+',slug) or not isinstance(name,str) or not name.strip():
            raise ValueError('Use board tokens and employer names.')
