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
        'artifacts', 'productionfiles', 'db.sqlite3', '__pycache__'))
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
    from surface_cdms import runtime as rt
    from surface_app.models import InstallType
    from surface_app.utils import REGIONAL
    from surface_app.forms import SurfaceConfigurationForm
    import yaml
    mode = InstallType.objects.create(install_type='local')
    fields = dict.fromkeys(REGIONAL, '1')
    fields.update(surface_repo_path=tmp, surface_port=8484, selected_country='BLZ',
                  admin='test',admin_email='test@example.org',admin_password='private-test-password',
                  confirm_admin_password='private-test-password', surface_secret_key='private-test-password',
                  surface_database_password='private-test-password',surface_encryption_key='A'*43+'=',
                  with_data='no',timezone_name='America/Belize',timezone_offset='-360')
    form = SurfaceConfigurationForm(fields)
    assert form.is_valid(), form.errors
    for expected,action in [('SUCCESS','debug: msg=private-test-password'),('FAILURE','fail: msg=private-test-password'),('CANCELLED','pause: seconds=20'),('TIMEOUT','pause: seconds=20')]:
        root = rt.new_session('private-test-password')
        assert (root/'sudo').stat().st_mode & 0o777 == 0o600
        assert c.get('/install-surface/').status_code == 200
        job = root/'deployment'
        (job/'project/install_surface.yml').write_text('- hosts: localhost\n  gather_facts: false\n  tasks:\n    - name: Demo\n      '+action+'\n')
        (job/'project/ansible.cfg').write_text('[defaults]\n')
        (job/'env/envvars').write_text('{}')
        (job/'env/extravars').write_text('{}')
        (job/'env/settings').write_text('pexpect_timeout: 1\njob_timeout: '+('2' if expected=='TIMEOUT' else '30')+'\n')
        # Test worker lifecycle independently of this host's OS and Docker.
        with patch.object(tasks, "approved", return_value={"state":["fresh"], "docker":False}):
            r=tasks.submit_installation(form,mode)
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
        assert data["elapsed"] >= 0 and data["total"] > 0 and not data["can_retry"]
        assert data["heartbeat_age"] is None
        assert c.get(path).json()==data
        assert not root.exists()
        assert not rt.authorized()
        assert b'private-test-password' not in rt.DATABASE.read_bytes()
        assert rt.read(rt.META)['install_status']=='installed'
        for path in rt.ROOT.rglob('*'):
            if path.is_file() and 'static' not in path.parts:
                assert b'private-test-password' not in path.read_bytes(), path
        if expected != 'SUCCESS':
            assert rt.read(rt.DRAFT)['surface_port'] == 8484
        # Terminal status is written shortly before the worker exits.
        # Wait for the actual unlock, including on busy test hosts.
        deadline = time.monotonic() + 8
        while True:
            try:
                with installation_lock():
                    break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise AssertionError("Worker failed to release the installation lock")
                time.sleep(.05)
    r=AnsibleRun.objects.create(task_id=str(uuid.uuid4()),status='RUNNING')
    assert tasks.get_ansible_task_status(r.task_id)['status']=='INTERRUPTED'
    print('Interrupted run detected. History retained.',AnsibleRun.objects.count())

    # Use a sentinel instead of a real backup. Never run the deployment playbook.
    original = base / "external backup.tar.gz"
    original.write_bytes(b"leave-original-intact")
    for ftp in (False, True):
        root = rt.new_session('test-only')
        rt.write(root/'run', str(uuid.uuid4()))
        rt.write(root/'deployment/env/extravars', '{}')
        restore = dict(fields, with_data='yes', data_path='' if ftp else str(original),
                       surface_encryption_key='A'*43+'=')
        if ftp:
            restore.update(dump_ftp_host='127.0.0.1', dump_ftp_port=21, dump_ftp_dump_path='/demo.tar.gz',
                           dump_ftp_username='demo', dump_ftp_password='private-test-password')
        form = SurfaceConfigurationForm(restore)
        assert form.is_valid(), form.errors
        form.approval = {"state":["fresh"], "docker":False}
        directory, _ = tasks.process_form(form, mode)
        vars_file = Path(directory) / 'env/extravars'
        params = yaml.safe_load(vars_file.read_text())
        assert not params['create_admin'] and not params['admin_payload']
        assert params['restore_file'] == str(root/'restore.tar.gz' if ftp else original)
        assert 'private-test-password' not in rt.DRAFT.read_text()
        assert all((root/name).stat().st_mode & 0o777 == 0o600 for name in (
            'sudo','deployment/env/extravars','deployment/env/.env','deployment/env/production.env'))
        before = rt.read(rt.META)
        if ftp:
            (root/'restore.tar.gz').write_bytes(b"temporary copy")
            (root/'replacement-started').touch()
        with installation_lock():
            rt.sweep()
        assert original.read_bytes() == b"leave-original-intact" and not root.exists()
        if ftp:
            assert rt.read(rt.META)['install_status'] == 'unavailable'
        else:
            assert rt.read(rt.META) == before
    print("Local source preserved, FTP staging cleaned, replacement failure recorded.")

    from surface_cdms import manage
    repo = base / 'surface'
    (repo / 'api').mkdir(parents=True)
    (repo / 'docker-compose.yml').touch()
    rt.save(rt.META, before)
    with patch.object(manage.click, 'prompt', return_value='DELETE SURFACE'), \
            patch.object(manage.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
            patch.object(manage, 'sudo_remove_directory'):
        assert manage.uninstall_surface("test-only") == 0
    assert not rt.META.exists() and not rt.DRAFT.exists()
    assert AnsibleRun.objects.count() == 5 and list(rt.DETAILS.glob("*.log"))
    print('Mock uninstall preserved history and logs.')
