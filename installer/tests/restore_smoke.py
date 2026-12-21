"""Isolated restore checks. No sudo, Docker or live FTP account needed."""
import os
from pathlib import Path
import tempfile
import sys
from unittest.mock import patch
import yaml

with tempfile.TemporaryDirectory() as temp:
    home = Path(temp)
    os.environ.update(HOME=temp, DJANGO_SETTINGS_MODULE="wx_config.settings")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src/surface_cdms/wx_config"))
    os.chdir(sys.path[0])
    import django
    django.setup()
    from django.test import Client
    from django.core.management import call_command
    from surface_cdms import runtime as rt
    from surface_app.models import InstallType
    from surface_app.forms import SurfaceConfigurationForm
    from surface_app.utils import REGIONAL, process_form
    from cryptography.fernet import Fernet
    assert rt.ROOT.parent == home
    rt.initialize()
    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)
    mode = InstallType.objects.create(install_type="local")
    client = Client(HTTP_HOST="localhost")
    local = "/install-surface/backups/local/"
    assert client.post(local).status_code == 403
    session = rt.new_session("test-only")
    source = home / "archive files"
    source.mkdir()
    backup = source / "test backup.tar.gz"
    backup.write_bytes(b"placeholder")
    (source / "ignored.tgz").touch()
    (source / "linked.tar.gz").symlink_to(backup)
    (source / "production.env").touch()
    assert client.get(local).status_code == 405
    assert client.post(local, {"folder":"/etc"}).status_code == 400
    assert client.post(local, {"folder":str(rt.ROOT)}).status_code == 400
    items = client.post(local, {"folder":str(source)}).json()["items"]
    assert [i["path"] for i in items] == [str(backup)]
    login = dict(host="127.0.0.1",port=21,username="testing",password="placeholder")
    with patch("surface_app.backups.FTP") as connector:
        ftp = connector.return_value.__enter__.return_value
        ftp.mlsd.return_value = [("ignored.tgz",{"type":"file"}),("folder", {"type":"dir"}),("test.tar.gz",{"type":"file"})]
        remote = client.post("/install-surface/backups/ftp/", login).json()
        assert len(remote["items"]) == 2
        assert client.post("/install-surface/test-ftp/", login).json()["message"] == "FTP login successful."
        ftp.size.assert_not_called()
        assert remote["items"][1]["path"] == "/test.tar.gz"
        assert client.post("/install-surface/test-ftp/", dict(login,dump_path="/test.tar.gz")).status_code == 200
        ftp.size.assert_called_once_with("test.tar.gz")
        ftp.login.side_effect = OSError("private data")
        assert b"private data" not in client.post("/install-surface/backups/ftp/", login).content
    print("Local file filter, session, FTP navigation and redacted errors passed")
    fields = dict.fromkeys(REGIONAL, "1")
    key = Fernet.generate_key().decode()
    fields.update(surface_repo_path=temp, surface_port=8080, selected_country="BLZ",
                  surface_secret_key="testsecret", surface_database_password="testpass", surface_encryption_key=key,
                  timezone_name="America/Belize", timezone_offset="-360", with_data="yes",data_path=str(backup))
    assert not SurfaceConfigurationForm(dict(fields,with_data="no")).is_valid()
    assert not SurfaceConfigurationForm(dict(fields,new_admin="on")).is_valid()
    assert not SurfaceConfigurationForm(dict(fields,surface_encryption_key="invalid")).is_valid()
    assert not SurfaceConfigurationForm(dict(fields,dump_ftp_host="127.0.0.1")).is_valid()
    settings_url="/install-surface/backups/settings/"
    import_url="/install-surface/backups/import/"
    envfile=source/"production.env"
    def read_env(path):
        return client.post(import_url, {"path":str(path)})
    valid="SURFACE_DB_PASSWORD=secret\nPOSTGRES_PASSWORD=secret\nSURFACE_SECRET_KEY=abc\nSURFACE_SECRET_ENCRYPTION_KEY="+key+"\nMAIL_PASSWORD=never-return\n"
    envfile.write_text(valid)
    assert [item["name"] for item in client.post(settings_url,{"folder":str(source)}).json()["items"]]==["production.env"]
    for name in (".env","belize.env","Backup.ENV","test.env.bak"):
        (source/name).write_text(valid)
    names={item["name"] for item in client.post(settings_url,{"folder":str(source)}).json()["items"]}
    assert names=={".env","production.env","belize.env","Backup.ENV"}
    assert all(read_env(source/name).status_code==200 for name in names)
    assert read_env(source/"test.env.bak").status_code==400
    assert [i["path"] for i in client.post(local,{"folder":str(source)}).json()["items"]]==[str(backup)]
    result=read_env(envfile)
    assert "no-store" in result["Cache-Control"] and result.json()["values"]==["secret","abc",key]
    assert b"never-return" not in result.content
    assert read_env(backup).status_code==400
    linked=home/"production.env"
    linked.symlink_to(envfile)
    assert read_env(linked).status_code==400
    for invalid in [valid+"POSTGRES_PASSWORD=secret",valid.replace("POSTGRES_PASSWORD=secret","POSTGRES_PASSWORD=other"),"x"*131073]:
        envfile.write_text(invalid)
        denied=read_env(envfile)
        assert denied.status_code==400 and b"never-return" not in denied.content
    rt.write(session/"run","test")
    assert read_env(envfile).status_code==403
    print("Server settings import, filtered values, session and unsafe path checks passed")
    rt.write(session/"deployment/env/extravars", "{}")
    for admin in (False, True):
        account = dict(new_admin="on",admin="newadmin",admin_email="test@example.org",
                       admin_password="test",confirm_admin_password="test") if admin else {}
        if admin:
            account.update(django_debug="on",docker_access="on")
        form = SurfaceConfigurationForm(dict(fields,**account))
        assert form.is_valid(), form.errors
        form.approval = {"state":["fresh"],"docker":False}
        job, _ = process_form(form,mode)
        env = Path(job)/"env"
        config = yaml.safe_load((env/"extravars").read_text())
        flags = [line for line in (env/"production.env").read_text().splitlines()
                 if line.startswith("SURFACE_DJANGO_DEBUG=")]
        assert flags == [f"SURFACE_DJANGO_DEBUG={admin}"]
        assert rt.read(session/"pending.json")["docker_access_requested"] is admin
        assert "docker_access" not in rt.read(rt.DRAFT) and "django_debug" not in rt.read(rt.DRAFT)
        assert config["create_admin"] is admin
        assert bool(config["admin_payload"]) is admin
        assert "SURFACE_SECRET_ENCRYPTION_KEY="+key in (env/"production.env").read_text()
        assert key not in rt.DRAFT.read_text()
    print("Restore-only credentials, optional admin, secret retention and retry draft passed")

    from django.contrib.auth import get_user_model
    import io, base64, json
    app = Path(sys.path[0])
    play = yaml.safe_load((app/'ansible/surface_app/project/install_surface.yml').read_text())[0]
    actions = {task['name']:task for group in play["tasks"] for task in group.get("block", [])}
    create = actions["Create Admin User"]
    verify = actions["Verify new administrator login in running SURFACE"]
    def run(task, payload):
        command = task['ansible.builtin.command']
        assert task['no_log'] and task['when']=='create_admin | bool'
        assert not command['stdin_add_newline'] and command['stdin']=='{{ admin_payload }}'
        with patch('sys.stdin',io.TextIOWrapper(io.BytesIO(payload.encode()))), patch.dict(os.environ):
            call_command("shell",command=command['argv'][-1])

    User = get_user_model()
    original = User.objects.create_user("original",password="unchanged")
    for i, password in enumerate([" test password ", "P@$s{{hello}}'\\é🔐", "true", "123456"]):
        account.update(admin_password=password,confirm_admin_password=password,admin="admin"+str(i))
        form=SurfaceConfigurationForm(dict(fields,**account))
        assert form.is_valid(),form.errors
        assert form.cleaned_data['admin_password']==password
        form.approval={"state":["fresh"],"docker":False}
        job,_=process_form(form,mode)
        payload=yaml.safe_load((Path(job)/"env/extravars").read_text())['admin_payload']
        run(create,payload)
        run(verify,payload)
        try:
            run(create,payload)
        except SystemExit as exc:
            assert exc.code == 42
        else:
            raise AssertionError("Existing administrator was overwritten")
        user=User.objects.get(username=account['admin'])
        assert user.check_password(password)
        if not i:
            assert not user.check_password(password.strip())
            wrong=dict(fields,**account)
            wrong['confirm_admin_password']=password.strip()
            assert not SurfaceConfigurationForm(wrong).is_valid()
            bad=json.loads(base64.b64decode(payload))
            bad["password"]=password.strip()
            try:
                run(verify,base64.b64encode(json.dumps(bad).encode()).decode())
            except SystemExit:
                pass
            else:
                raise AssertionError("Wrong password accepted")
    original.refresh_from_db()
    assert original.check_password("unchanged")
    print("Exact admin credentials and Django login verified. Wrong password rejected. Existing user preserved.")
