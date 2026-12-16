"""Run with the wizard interpreter in a disposable copy only."""
import os,sys,tempfile,time,uuid,shutil
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    source = Path(__file__).resolve().parents[1] / 'src' / 'surface_cdms'
    target = base / 'surface_cdms'
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(
        'artifacts', 'productionfiles', 'db.sqlite3', '__pycache__', 'env'))
    os.chdir(target / 'wx_config')
    os.environ['PYTHONPATH'] = tmp + os.pathsep + os.environ.get('PYTHONPATH', '')
    sys.path.insert(0, tmp)
    os.environ['HOME']=tmp
    os.environ['DJANGO_SETTINGS_MODULE']='wx_config.settings'
    sys.path.insert(0,os.getcwd())
    import django
    django.setup()
    from django.core.management import call_command
    from django.test import Client
    from surface_app import tasks
    from surface_app.models import AnsibleRun
    from surface_cdms.runtime import installation_lock
    from django.conf import settings
    if settings.BASE_DIR != target / 'wx_config': raise RuntimeError('Expected isolated test wizard')
    call_command('migrate',interactive=False,verbosity=0)
    call_command('collectstatic',interactive=False,verbosity=0)
    c=Client(HTTP_HOST='localhost')
    assert c.get('/').status_code==200
    for sub in ('project','env','inventory'):
        (base/sub).mkdir()
    (base/'inventory/hosts').write_text('localhost ansible_connection=local\n')
    for expected,action in [('SUCCESS','debug: msg=ready'),('FAILURE','fail: msg=expected'),('CANCELLED','pause: seconds=20'),('TIMEOUT','pause: seconds=20')]:
        (base/'project/test.yml').write_text('- hosts: localhost\n  gather_facts: false\n  tasks:\n    - name: Demo\n      '+action+'\n')
        (base/'env/settings').write_text('pexpect_timeout: 1\njob_timeout: '+('2' if expected=='TIMEOUT' else '30')+'\n')
        with patch.object(tasks,'process_form',return_value=(tmp,'test.yml')):
            r=tasks.submit_installation(SimpleNamespace(cleaned_data={'surface_port':8484}),None)
            try:
                with installation_lock(): raise AssertionError('lock not held')
            except BlockingIOError: pass
        path='/install-surface/task-status/'+r.task_id+'/'
        assert c.get('/install-surface/config-complete/'+r.task_id+'/').status_code==200
        cancelled=False
        for _ in range(120):
            data=c.get(path).json()
            if expected=='CANCELLED' and not cancelled and data['current_task']:
                url='/terminate-task/'+r.task_id+'/'
                assert c.get(url).status_code==405 and c.post(url).status_code==302
                cancelled=True
            if data['status'] not in tasks.ACTIVE: break
            time.sleep(.15)
        print(expected,data['status'],len(data['events']),flush=True)
        assert data['status']==expected and data['events'] and data['port']==8484,data
        assert c.get(path).json()==data
        time.sleep(.4)
    r=AnsibleRun.objects.create(task_id=str(uuid.uuid4()),status='RUNNING')
    assert tasks.get_ansible_task_status(r.task_id)['status']=='INTERRUPTED'
    print('Interrupted run detected. History retained.',AnsibleRun.objects.count())
