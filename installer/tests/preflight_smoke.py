"""Run from installer/ after editable installation. Only temporary directories are touched."""
from pathlib import Path
import io
import os
import sys
import tarfile
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import yaml

def rejected(fn, *args):
    try:
        fn(*args)
    except (ValueError, ReviewRequired):
        return
    raise AssertionError(f"Unexpected approval from {fn}")

def backup(path,version="13"):
    with tarfile.open(path,"w:gz") as t:
        for key in ("PG_VERSION","backup_label","global/pg_control","base/123/456"):
            member = tarfile.TarInfo("./"+key)
            member.size = len(version)
            t.addfile(member,io.BytesIO(version.encode()))

with tempfile.TemporaryDirectory() as directory:
    home=Path(directory)
    os.environ["HOME"]=directory
    os.environ["DJANGO_SETTINGS_MODULE"]="wx_config.settings"
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src/surface_cdms/wx_config"))
    import django
    django.setup()
    from surface_cdms import runtime as rt, preflight as pf
    from surface_cdms.install import get_packaged_surface_artifact_path
    from surface_app.checks import approved, review, ReviewRequired
    path=get_packaged_surface_artifact_path()
    assert pf.artifact(path)>0
    with patch.object(pf,"host",return_value=("ubuntu","20.04","x86_64")):
        assert not pf.supported()
    for version in ("22.04","24.04"):
        with patch.object(pf,"host",return_value=("ubuntu",version,"x86_64")):
            assert pf.supported()
    source=home/"test.tar.gz"
    backup(source,"14")
    rejected(pf.validate_backup,source,10000)
    backup(source)
    rejected(pf.validate_backup,source,1)
    assert pf.validate_backup(source,10000)>0
    print("OS, package, backup version and disk checks passed")
    root=rt.new_session("test")
    rt.write(root/"deployment/env/extravars",yaml.safe_dump({"surface_artifact_path":str(path)}))
    import uuid
    key = str(uuid.uuid4())
    rt.write(root/"run",key)
    data={"surface_repo_path":directory, "surface_port":"8080","with_data":"no"}
    form=SimpleNamespace(data={},cleaned_data=data)
    dest=home/"surface"
    with patch.object(pf,"host",return_value=("ubuntu","24.04","x86_64")), \
            patch.object(pf,"docker",return_value=(True,set())) as docker, \
            patch.object(pf,"port_free",return_value=True) as free, \
            patch.object(pf.socket,"create_connection"):
        rejected(approved,form)
        form.data["approval"]=review(data)["ticket"]
        for option in ("docker_access","django_debug"):
            data[option]=True
            rejected(approved,form)
            del data[option]
        plan=approved(form)
        rt.save(root/"approved.json",plan)
        pf.guard(root,"validate")
        pf.guard(root,"recheck")
        data["surface_port"]="8081"
        rejected(approved,form)
        data["surface_port"]="8080"
        free.side_effect=lambda p:p not in (8080,8082)
        conflict=review(data)
        assert not conflict["ticket"] and conflict["suggestions"]==[8081,8083,8084]
        free.side_effect=lambda p:p!=5432
        assert not review(data)["suggestions"]
        free.side_effect=None
        free.return_value=False
        assert not review(data)["ticket"]
        free.return_value=True
        dest.symlink_to(home)
        assert not review(data)["ticket"]
        dest.unlink()
        dest.mkdir()
        (dest/"keep").write_text("important")
        rejected(pf.guard,root,"reserve")
        assert not review(data)["ticket"]
        print("Blocked stale checks, port conflicts, links, changed and unrelated directories")
        (dest/"api").mkdir()
        for name in ("api/manage.py","api/startup.sh","api/production.env",".env","docker-compose.yml"):
            (dest/name).write_text("surface-api surface-database surface-nginx")
        backup(dest/"db.tar.gz")
        assert not review(dict(data,with_data="yes",data_path=str(dest/"db.tar.gz")))["ticket"]
        docker.return_value=(True,{8080,5432})
        free.return_value=False
        result=review(data)
        assert result["replace"]
        form.data["approval"]=result["ticket"]
        rejected(approved,form)
        form.data.update(confirm_replace="yes",replace_phrase="wrong")
        rejected(approved,form)
        form.data.update(replace_phrase="REINSTALL SURFACE")
        rt.save(root/"approved.json",approved(form))
        pf.guard(root,"recheck")
        free.return_value=True
        rejected(pf.guard,root,"reserve")
        docker.return_value=(True,set())
        with patch.object(pf.time, "monotonic", side_effect=[0, 76]):
            free.side_effect=lambda port: port != 5432
            try:
                pf.guard(root,"reserve")
            except ValueError as error:
                assert str(error) == "TCP ports still unavailable after shutdown: 5432"
            else:
                raise AssertionError("Persistent port conflict allowed")
        assert (dest/"keep").read_text()=="important"
        assert not (root/"replacement-started").exists()
        free.side_effect=None
        with patch.object(pf.time, "sleep") as pause:
            free.side_effect=[False,True,True,True,True,True]
            pf.guard(root,"reserve")
            pause.assert_called_once()
        free.side_effect=None
        print("Delayed release passed. Persistent conflict kept original deployment intact.")
        assert (home/f".surface-previous-{key}/surface/keep").read_text()=="important"
        assert dest.is_dir() and not list(dest.iterdir())
        from surface_cdms.previous import records, retention, identity
        saved=records()[key]
        assert retention(saved)=="Protected" and saved["identity"]==identity(home/f".surface-previous-{key}/surface")
        print("Reinstall confirmation, backup location and previous directory preservation passed")
        dest.rmdir()
        form.data["approval"]=review(data)["ticket"]
        rt.save(root/"approved.json",approved(form))
        pf.guard(root,"reserve")
        assert dest.is_dir()
        print("Fresh installation reservation passed")
        # Simulate a restart before the original worker can publish a result.
        from surface_cdms.previous import inventory
        with rt.installation_lock():
            rt.sweep()
        row = next(item for item in inventory(measure=False) if item["key"] == key)
        assert row["state"] == "Protected" and row["stamp"] is None
        assert not root.exists() and (Path(row["path"])/"keep").read_text()=="important"
        print("Protected copy retained after simulated wizard restart.")
