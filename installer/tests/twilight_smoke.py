"""Optional Playwright check. Uses temporary HOME and no live map service."""
import os
from pathlib import Path
import tempfile
import sys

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
    assert rt.ROOT.parent == home
    rt.initialize()
    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)
    mode = InstallType.objects.create(install_type="local")
    client = Client(HTTP_HOST="localhost")
    local = "/install-surface/backups/local/"
    assert client.post(local).status_code == 403
    session = rt.new_session("test-only")
    from django.core.wsgi import get_wsgi_application
    from wsgiref.simple_server import make_server
    from threading import Thread
    from playwright.sync_api import sync_playwright
    import shutil
    from django.conf import settings
    base = settings.STATIC_ROOT / "surface_app"
    assert base.is_relative_to(home)
    shutil.rmtree(base/"branding")
    (base/"js/countries.js").write_text('throw Error("stale script")')
    rt.write(session/"deployment/env/extravars","surface_artifact_path: /tmp/test")
    web=make_server("127.0.0.1",0,get_wsgi_application())
    Thread(target=web.serve_forever,daemon=True).start()
    from surface_app.models import AnsibleRun
    AnsibleRun.objects.create(status="SUCCESS",task_id="sample")
    rt.save(rt.DRAFT, {"selected_country":"JAM"})
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get('SURFACE_TEST_BROWSER'))
        page=browser.new_page(device_scale_factor=.5)
        page.set_default_timeout(5000)
        errors=[]
        requests=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('response', lambda r: requests.append((r.url,r.status)))
        page.route('https://**',lambda r:r.abort())
        from surface_app.tasks import installation_progress, _planned_tasks
        events = [{"task":name,"event_type":"runner_on_ok"} for name in _planned_tasks().elements()]
        assert len(events)>30 and installation_progress(events, "RUNNING")==99
        assert installation_progress(events[:4],"FAILURE")<100
        assert installation_progress(events,"SUCCESS")==100
        assert installation_progress([{"task":events[0]["task"], "event_type":"runner_item_on_ok"}],"RUNNING")==0
        root=f"http://127.0.0.1:{web.server_port}"
        page.set_viewport_size({"width":1440,"height":900})
        page.goto(root)
        assert page.locator(".last-run").is_visible()
        assert page.locator("section").evaluate("el=>getComputedStyle(el).borderRadius")== "10px"
        page.click(".entry-install")
        page.wait_for_url("**/install-surface/")
        assert page.input_value("#country-search") == "Jamaica"
        assert page.evaluate('Vue.version.startsWith("2.") && Vuetify.version.startsWith("2.")')
        assert page.locator('.slate-nav').evaluate("e=>!getComputedStyle(e).backgroundImage.includes('url(')")
        page.click('.btn-continue')
        page.fill('#id_admin','TestAdmin')
        page.select_option('#surface-language','es')
        assert page.inner_text('.tablinks.active span') == 'Seguridad'
        page.click('.btn-continue')
        page.wait_for_selector('text=Natural Earth')
        for code in ('ATG','BLZ','JAM','BLZ'):
            page.fill('#country-search',code)
            page.click('#region-options [role=option]')
            page.wait_for_function("""code=>document.querySelector('link[rel=icon]').dataset.source?.includes('/'+code+'/icon.png')""",arg=code)
        page.click('#geo-edit')
        page.locator('#country-map').click(position={'x':120,'y':180})
        page.click('#geo-edit')
        before = page.input_value('#id_map_latitude')
        page.select_option('#surface-language','fr')
        assert "undefined" not in page.inner_text(".wizard-head")
        assert page.inner_text('.tablinks.active span') == 'Pays'
        assert page.input_value('#id_map_latitude') == before
        # A repeat selection and a trip through the regional map must preserve edits.
        def saved_view():
            return page.evaluate("""()=>['map_latitude','map_longitude','map_zoom'].map(
                name=>document.querySelector('[name="'+name+'"]').value)""")
        saved = saved_view()
        page.click('#overview')
        assert page.get_attribute('#overview','aria-pressed')=='true'
        page.wait_for_selector('.country-pin.selected[title="Belize"]')
        page.hover('.country-pin.selected')
        page.wait_for_selector('.leaflet-tooltip:has-text("Belize")')
        page.click('.country-pin.selected')
        page.wait_for_timeout(650)
        assert saved_view()==saved
        page.fill('#country-search','BZ')
        page.press('#country-search','Enter')
        assert saved_view()==saved
        page.click('#overview')
        page.click('#focus-country')
        page.click('#geo-edit')
        page.click('#geo-edit')
        assert saved_view()==saved
        page.fill('#country-search','Jamaique')
        page.press('#country-search','Enter')
        page.wait_for_function("document.getElementById('id_selected_country').value==='JAM'")
        page.wait_for_selector('.country-pin.selected[title="Jamaïque"]')
        page.select_option('#surface-language','es')
        page.wait_for_selector('.country-pin.selected[title="Jamaica"]')
        page.emulate_media(reduced_motion="reduce")
        page.fill('#country-search','belize')
        page.press('#country-search','Enter')
        page.wait_for_selector('.country-pin.selected[title="Belice"]')
        page.click('#overview')
        page.wait_for_selector('.country-pin.selected[title="Belice"]')
        page.click('#focus-country')
        page.select_option('#surface-language','fr')
        assert "undefined" not in page.inner_text(".wizard-head")
        assert page.input_value('#id_selected_country')=='BLZ'
        assert page.input_value('#id_map_latitude')!=before
        assert not errors, errors
        page.click("#geo-settings summary")
        assert page.locator("#geo-settings input").first.evaluate("e=>e.readOnly && getComputedStyle(e).backgroundColor==='rgb(238, 241, 244)'")
        assert page.input_value('#id_admin') == 'TestAdmin'
        assert page.eval_on_selector_all('.version-flag','imgs=>imgs.length===2 && imgs.every(img=>img.src.includes("/config_app/images/"))')
        page.click('.btn-back')
        assert page.input_value('#id_admin') == 'TestAdmin'
        page.click('.btn-back')
        page.check('[name=with_data][value=yes]')
        page.click('.btn-continue')
        assert page.is_visible('#restore-security')
        page.set_viewport_size({'width':390,'height':844})
        for i in range(5):
            page.locator('.tablinks').nth(i).click()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), i
        assert page.is_disabled('#submitBtn')
        assert page.inner_text('#submitBtn')=='Installer SURFACE'
        page.reload()
        assert page.input_value('#surface-language') == 'fr'
        assert not errors, errors
        assert not [(url,status) for url,status in requests if '/static/' in url and status>=400]
        page.set_viewport_size({"width":1440,"height":900})
        page.select_option('#surface-language','en')
        page.click('.tablinks:nth-child(4)')
        page.wait_for_selector('#check-results .check-row')
        assert page.locator("#checks-panel").is_visible()
        assert page.locator(".step-scroll").evaluate("e=>getComputedStyle(e).overflowY")=="auto"
        assert not page.locator('#toggle-lrgs').count()
        page.click('.tablinks:first-child')
        assert not page.is_visible('#checks-panel')
        layouts = [(1440,900), (1100,820), (390,844)]
        def measure(selector):
            values = []
            for w,h in layouts:
                page.set_viewport_size({'width':w,'height':h})
                values.append(page.locator(selector).bounding_box()['width'])
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.set_viewport_size({'width':1440,'height':900})
            return values
        setup = measure('.wizard-panel')
        assert page.locator('.slate-nav').evaluate('e=>getComputedStyle(e).backgroundColor') == 'rgb(22, 87, 133)'
        page.check('[name=with_data][value=yes]')
        (home/'daily').mkdir()
        (home/'daily'/'surface-december.tar.gz').touch()
        (home/'daily'/'other.tgz').touch()
        page.fill('#id_data_path','/mnt/original.tar.gz')
        page.click('#browse-local')
        page.click('#backup-items .folder:text("daily")')
        page.fill('#filter-backups','december')
        page.wait_for_selector('#backup-items .archive:visible')
        assert page.locator('#backup-items .archive:visible').count()==1
        page.click('#backup-items .archive:visible')
        page.keyboard.press('Escape')
        assert page.input_value('#id_data_path')=='/mnt/original.tar.gz'
        page.click('#browse-local')
        page.click('#backup-items .folder:text("daily")')
        page.click('#backup-items .archive:text("other.tgz")')
        page.click('#use-backup')
        assert page.input_value('#id_data_path')==str(home/'daily'/'other.tgz')
        page.click('#browse-local')
        page.click('#ftp-source')
        page.click('#configure-ftp')
        page.fill('#id_dump_ftp_host','192.0.2.1')
        page.fill('#id_dump_ftp_port','21')
        page.fill('#id_dump_ftp_username','example')
        page.fill('#id_dump_ftp_password','dummy')
        page.route('**/backups/ftp/',lambda route:route.fulfill(json={
            'folder':'/','parent':'','limited':False,
            'items':[dict(name='remote.tar.gz',dir=False,path='/remote.tar.gz')]}))
        page.click('#browse-ftp')
        page.click('#backup-items .archive')
        assert not page.input_value('#id_dump_ftp_dump_path')
        page.click('#use-backup')
        assert page.input_value('#id_dump_ftp_dump_path')=='/remote.tar.gz'
        (home/'daily'/'belize.env').write_text("POSTGRES_PASSWORD=example\nSURFACE_SECRET_KEY=secret\nSURFACE_SECRET_ENCRYPTION_KEY="+"A"*43+"=\n")
        page.click('.tablinks:nth-child(2)')
        page.click('#browse-env')
        assert not page.is_visible('#ftp-source')
        page.click('#backup-items .folder:text("daily")')
        page.click('#backup-items .archive:text("belize.env")')
        assert page.locator('#backup-items .archive').count()==1
        page.click('#use-backup')
        page.wait_for_selector('#import-note:text("Imported three")')
        assert page.input_value('#id_surface_database_password') == 'example'
        assert page.input_value('#id_dump_ftp_dump_path') == '/remote.tar.gz'
        assert page.input_value('#id_surface_encryption_key') == 'A'*43+'='
        page.click('.tablinks:first-child')
        page.click('#browse-ftp')
        page.wait_for_selector('#ftp-source:visible')
        page.keyboard.press('Escape')
        sample = dict(task_id='sample',elapsed=3661,total=50,completed=23,heartbeat_age=40,status='RUNNING', progress=46, current_task='Prepare SURFACE',
                      events=[{'stdout':'Checking files'}])
        page.route('**/task-status/**',lambda route:route.fulfill(json=sample))
        page.route('**/previous/**',lambda route:route.fulfill(json={'rows':[
            dict(path='/srv/.surface-previous-01',state='Released',date='2026-12-15',size='12 GB',ticket='test'),
            dict(path='/srv/.surface-previous-02',state='Protected',date='2026-12-16',size='16 GB',reason='Protected')]}))
        page.goto(root+'/install-surface/config-complete/sample/')
        page.wait_for_selector('#percent:text("46%")')
        assert measure("#content section")==setup
        assert page.locator("body > .wizard-head .logo").count()==1
        assert not page.locator("section .logo").count()
        posts=[]
        def intercept_cancel(route):
            posts.append((route.request.method,route.request.post_data))
            route.fulfill(status=200,content_type="text/html",body="<p>Cancellation requested</p>")
        page.route("**/terminate-task/sample/",intercept_cancel)
        page.click("#cancel button")
        page.wait_for_selector("#cancel-card[open]")
        assert page.locator("#keep-installing").evaluate("el=>el===document.activeElement")
        page.click("#keep-installing")
        assert not posts and not page.is_visible("#cancel-card")
        page.click("#cancel button")
        page.keyboard.press("Escape")
        page.wait_for_selector("#cancel-card",state="hidden")
        assert not posts
        page.click("#cancel button")
        page.click("#confirm-cancel button")
        page.wait_for_selector("p:text('Cancellation requested')")
        assert len(posts)==1 and posts[0][0]=="POST" and "csrfmiddlewaretoken=" in posts[0][1]
        page.goto(root+'/install-surface/config-complete/sample/')
        page.wait_for_selector('#percent:text("46%")')
        log = page.locator('#output')
        width = log.bounding_box()['width']
        log.evaluate("el=>el.textContent='a'.repeat(5000)")
        assert width == log.bounding_box()['width']
        page.click('#toggleModeButton')
        assert 'dark-mode' in log.get_attribute('class')
        assert page.inner_text('#elapsed') == '01:01:01'
        assert page.is_visible('#heartbeat')
        page.click("#cancel button")
        page.wait_for_selector("#cancel-card[open]")
        sample.update(status='FAILURE',failed_task='Check history',hint='migration',message='Failed')
        page.wait_for_selector('#recovery')
        assert not page.is_visible("#cancel-card") and len(posts)==1
        assert 'migration' in page.inner_text('#guidance')
        assert page.is_visible('#restart-note') and not page.is_visible('#retry')
        assert not page.is_visible('#open')
        with page.expect_download() as result:
            page.click('#save-log')
        assert 'Checking files' in result.value.path().read_text()
        page.select_option('#surface-language','fr')
        assert "undefined" not in page.inner_text(".wizard-head")
        page.wait_for_selector('#save-log:text("Télécharger")')
        page.select_option('#surface-language','en')
        sample.update(status='RECOVERY_REQUIRED', hint='migration')
        page.reload()
        page.wait_for_selector('#resume-steps')
        assert 'surface install --resume' in page.inner_text('#resume-steps')
        assert not page.is_visible('#normal-retry') and not page.is_visible('#open')
        sample.update(status='SUCCESS',restored=True,admin_verified=True,progress=100,port=8080,message='Installation successful.')
        page.reload()
        page.wait_for_selector('#copies button.danger')
        assert page.is_visible('#admin-verified')
        assert page.is_visible('#restore-result') and not page.is_visible('#recovery')
        assert page.locator('#copies button.danger').count()==1
        assert page.locator(".copy-card").count()==2
        assert measure("#content section")==setup
        page.click('#copies button.danger')
        assert page.is_visible('#remove-copy') and page.input_value('input[name=ticket]')=='test'
        page.click('#back')
        assert page.is_visible('#copies')
        assert not errors,errors
        browser.close()
        print('Atlantic, same-width cards, local and mock FTP, Vue navigation, translations, fixed footer, favicon, local map fallback and restore passed.')
    web.shutdown()
