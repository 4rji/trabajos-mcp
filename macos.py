"""Install per-user launch agents for the macOS job desk."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
DOMAIN = f'gui/{os.getuid()}'
PREFIX = 'org.job-agent.'


def kickstart(service):
    subprocess.run(['/bin/launchctl','kickstart',f'{DOMAIN}/{PREFIX}{service}'],check=True,timeout=15)


def agents():
    logs = Path.home() / 'Library/Logs/job-agent'
    logs.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Finder and launchd do not inherit the user's shell initialization.
    bins = [str(Path(binary).parent) for name in ('codex','node','pdftotext')
            if (binary := shutil.which(name))]
    path = ':'.join(dict.fromkeys(bins + ['/opt/homebrew/bin','/usr/local/bin','/usr/bin','/bin','/usr/sbin','/sbin']))
    environment = {'PATH':path}
    for key in ('JOB_AGENT_DATA','JOB_AGENT_BROWSER_PROFILE','JOB_AGENT_BROWSER','JOB_AGENT_BIND','JOB_AGENT_PORT','JOB_AGENT_ORIGIN'):
        if key in os.environ:
            environment[key]=os.environ[key]
    for service,command,triggers in (
        ('browser',[str(ROOT/'bin/browser')],{}),
        ('dashboard',[sys.executable,str(ROOT/'dashboard.py')],{'RunAtLoad':True,'KeepAlive':{'SuccessfulExit':False}}),
        ('search',[sys.executable,str(ROOT/'worker.py')],{'StartCalendarInterval':[
            {'Weekday':day,'Hour':9,'Minute':0} for day in range(1,6)]}),
    ):
        yield dict(Label=PREFIX+service,ProgramArguments=command,WorkingDirectory=str(ROOT),
                   EnvironmentVariables=environment,Umask=0o077,StandardOutPath=str(logs/(service+'.log')),
                   StandardErrorPath=str(logs/(service+'.log')),**triggers)


def install():
    directory = Path.home()/'Library/LaunchAgents'
    directory.mkdir(parents=True,exist_ok=True)
    for agent in agents():
        label = agent['Label']
        path = directory/(label+'.plist')
        try:
            with path.open('xb') as f:
                plistlib.dump(agent,f)
        except FileExistsError:
            print(f'Keeping existing configuration at {path}')
        loaded = subprocess.run(['/bin/launchctl','print',f'{DOMAIN}/{label}'],
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if loaded.returncode:
            subprocess.run(['/bin/launchctl','bootstrap',DOMAIN,str(path)],check=True)
    port=os.environ.get('JOB_AGENT_PORT','8740')
    print('Dashboard configured at '+os.environ.get('JOB_AGENT_ORIGIN',f'http://127.0.0.1:{port}'))


if __name__=='__main__':
    install()
