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
        assert page.locator(".entry-install.v-btn").count()==1
        assert page.is_visible('.entry-exit.v-btn--outlined')
        assert page.is_visible('.last-run .green.lighten-4')
        assert page.locator(".last-run .v-chip").evaluate("e=>{const s=getComputedStyle(e);return s.color!==s.backgroundColor && s.borderTopWidth==='0px'}")
        assert page.is_visible(".entry-install.primary")
        page.click(".entry-install")
        page.wait_for_url("**/install-surface/")
        # Exercise the logo navigation. Both background layers must survive
        # the outgoing fade and be present before the landing card mounts.
        background = page.evaluate("getComputedStyle(document.body).backgroundImage")
        assert background.startswith("linear-gradient(") and "background.png" in background
        def inspect_before_vue(route):
            response = route.fetch()
            probe = "window.homeBackground = getComputedStyle(document.body).backgroundImage;\n"
            route.fulfill(response=response, body=probe + response.text())
        page.route("**/vendor/ui/vue.min.js", inspect_before_vue, times=1)
        assert page.evaluate("""() => {
            document.querySelector('#wizard-brand').click();
            return document.body.getAnimations().length === 0 &&
                document.querySelector('#installer-ui').getAnimations().length > 0;
        }""")
        page.wait_for_url(root + '/')
        assert page.evaluate('window.homeBackground') == background
        page.click('.entry-install')
        page.wait_for_url("**/install-surface/")
        assert page.locator('.install-modes .v-input--switch--inset').count() == 3
        # Wait for the backup transition to finish after switching back to Fresh.
        for mode in ('fresh', 'backup', 'demo', 'demo', 'fresh'):
            page.click(f'label[for=mode-{mode}]')
            assert page.eval_on_selector_all('.install-modes input:checked', 'els => els.map(e=>e.id)') == ['mode-'+mode]
        page.wait_for_selector("#toggle-ftp", state="detached")
        assert not page.input_value("#country-search")
        assert page.input_value('#id_selected_country') == 'JAM'
        assert page.evaluate('Vue.version.startsWith("2.") && Vuetify.version.startsWith("2.")')
        assert page.locator('.slate-nav').evaluate("e=>!getComputedStyle(e).backgroundImage.includes('url(')")
        assert page.locator('#tab0 .v-text-field--outlined.v-input--dense').count()==2
        assert not page.is_checked('#id_django_debug') and not page.is_checked('#id_docker_access')
        for key in ('docker_access','django_debug'):
            page.click('label[for=id_'+key+']')
            assert page.evaluate("k=>new FormData(document.querySelector('#installation')).get(k)",key)=='on'
        page.click('.btn-continue')
        page.fill('#id_admin','TestAdmin')
        page.select_option('#surface-language','es')
        assert page.inner_text('.tablinks.active .step-name') == 'Seguridad'
        page.click('.btn-continue')
        page.wait_for_selector('text=Natural Earth')
        favicon=page.get_attribute("link[rel=icon]","href")
        assert favicon.endswith("/images/favicon.png")
        page.fill('#country-search','xx-missing')
        assert page.is_visible('#geo-list [role=status]')
        assert page.input_value('#id_selected_country') == 'JAM'
        for code in ('ATG','BLZ','JAM','BLZ'):
            page.fill('#country-search',code)
            page.click(f'#geo-list [data-code="{code}"]')
            assert page.is_visible('#geo-selection') and page.is_visible('#geo-list')
            assert page.locator('#geo-list .chosen-location').get_attribute('data-code') == code
            assert not page.input_value('#country-search')
            page.wait_for_function("""code=>document.querySelector('#wizard-brand img:last-child')?.src.includes('/'+code+'/logo.png')""",arg=code)
            assert page.get_attribute("link[rel=icon]","href")==favicon
            page.wait_for_function("code=>document.querySelector('#country-flag')?.src.includes('/'+code+'/flag.png') && document.querySelector('#country-flag').naturalWidth>0",arg=code)
        assert page.locator('#geo-list').evaluate('''el =>
            el.getBoundingClientRect().bottom <= document.querySelector('#geo-settings').getBoundingClientRect().top &&
            el.scrollHeight > el.clientHeight''')
        page.click('#geo-edit')
        page.locator('#country-map').click(position={'x':120,'y':180})
        page.click('#geo-edit')
        before = page.input_value('#id_map_latitude')
        page.select_option('#surface-language','fr')
        assert "undefined" not in page.inner_text(".wizard-head")
        assert page.inner_text('.tablinks.active .step-name') == 'Pays'
        assert page.input_value('#id_map_latitude') == before
        # A repeat selection and a trip through the regional map must preserve edits.
        def saved_view():
            return page.evaluate("""()=>['map_latitude','map_longitude','map_zoom'].map(
                name=>document.querySelector('[name="'+name+'"]').value)""")
        saved = saved_view()
        assert page.locator('#geo-list .chosen-location').evaluate("e => getComputedStyle(e).boxShadow === 'none'")
        focused_height = page.locator('#country-map').bounding_box()['height']
        page.click('#overview')
        assert page.get_attribute('#overview','aria-pressed')=='true'
        assert page.is_visible('#geo-list .chosen-location')
        assert not page.is_visible('#geo-selection')
        overview_height = page.locator('#country-map').bounding_box()['height']
        assert overview_height > focused_height
        assert abs(overview_height - page.locator('.country-preview').bounding_box()['height']) < 1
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
        assert page.locator("#geo-settings input:disabled").count()==6
        topic = page.locator('#id_wis2box_topic_hierarchy')
        topic.fill('   ')
        page.click('.btn-continue')
        assert page.is_visible('#tab2') and topic.is_editable()
        topic.fill('origin/a/wis2/custom/data')
        page.click('#geo-reset')
        assert topic.input_value()=='origin/a/wis2/custom/data'
        assert page.input_value('#id_admin') == 'TestAdmin'
        assert page.eval_on_selector_all('.version-flag','imgs=>imgs.length===2 && imgs.every(img=>img.src.includes("/config_app/images/"))')
        page.click('.btn-back')
        assert page.input_value('#id_admin') == 'TestAdmin'
        page.click('.btn-back')
        page.click('label[for=mode-backup]')
        page.click('.btn-continue')
        assert page.is_visible('#restore-security')
        # Check every number and translated label against its actual button.
        for width in (1440, 960, 390, 320):
            page.set_viewport_size({'width':width,'height':844})
            for language in ('en','es','fr'):
                page.select_option('#surface-language',language)
                assert page.eval_on_selector_all('.tablinks', """buttons => buttons.length===5 &&
                    buttons.every(button => {
                        const b=button.getBoundingClientRect();
                        return [...button.querySelectorAll('i,.step-name')].every(child=>{
                            const c=child.getBoundingClientRect();
                            return c.left>=b.left-1 && c.right<=b.right+1 && c.top>=b.top-1 &&
                                   c.bottom<=b.bottom+1 && child.scrollWidth<=child.clientWidth+1;
                        });
                    })"""), (width,language)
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
        page.route("**/install-surface/preflight/",lambda r:r.fulfill(json={
            "ticket":"","target":"","replace":False,"suggestions":[8081,8083],
            "rows":[dict(name="SURFACE",status="fail",detail="Port 8080 already in use")]}), times=1)
        page.click("#check-again")
        page.click('#checks-panel button:has-text("8081")')
        assert page.input_value('#id_surface_port')=='8081'
        page.wait_for_selector('#check-results .check-row')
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
        page.click('label[for=mode-backup]')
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
        assert not page.locator('#ftp-source,#local-source').count()
        assert '.tar.gz' in page.inner_text('#archive-filter')
        assert page.locator('#backup-items .archive').count()==1
        page.click('#backup-items .archive:text("surface-december.tar.gz")')
        page.click('#use-backup')
        assert page.input_value('#id_data_path')==str(home/'daily'/'surface-december.tar.gz')
        page.click('label[for=toggle-ftp]')
        assert page.input_value('#id_dump_ftp_port')=='21'
        page.click('#test-ftp-button')
        assert 'Enter the FTP' in page.inner_text('#ftp-result')
        page.fill('#id_dump_ftp_host','192.0.2.1')
        page.fill('#id_dump_ftp_port','21')
        page.fill('#id_dump_ftp_username','example')
        page.fill('#id_dump_ftp_password','dummy')
        page.route('**/test-ftp/',lambda r:r.fulfill(json={'status':'success','message':'FTP login successful.'}))
        with page.expect_request('**/test-ftp/') as request_info:
            page.click('#test-ftp-button')
        assert 'dump_path' not in request_info.value.post_data
        page.wait_for_selector('#ftp-result:text("FTP login successful.")')
        page.fill('#id_dump_ftp_username','changed')
        assert not page.inner_text('#ftp-result')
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
        page.wait_for_selector('#archive-filter:visible')
        assert not page.is_visible('#roots')
        assert '.tar.gz' in page.inner_text('#archive-filter')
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
        page.wait_for_selector("#cancel-card")
        assert page.locator("#keep-installing").evaluate("el=>el===document.activeElement")
        page.click("#keep-installing")
        assert not posts and not page.is_visible("#cancel-card")
        page.click("#cancel button")
        page.keyboard.press("Escape")
        page.wait_for_selector("#cancel-card",state="hidden")
        assert not posts
        page.click("#cancel button")
        page.click("#confirm-cancel")
        page.wait_for_selector("p:text('Cancellation requested')")
        assert len(posts)==1 and posts[0][0]=="POST" and "csrfmiddlewaretoken=" in posts[0][1]
        rt.save(rt.META, dict(installation_id='sample', country='BLZ', surface_cdms_version='1.1.0-beta.1'))
        page.goto(root+'/install-surface/config-complete/sample/')
        page.wait_for_selector('#percent:text("46%")')
        page.wait_for_function("document.querySelector('img.cog-wheel')?.naturalWidth > 0")
        assert page.locator('.cog-wheel').get_attribute('src').endswith('/branding/BLZ/icon.png')
        log = page.locator('#output')
        width = log.bounding_box()['width']
        log.evaluate("el=>el.textContent='a'.repeat(5000)")
        assert width == log.bounding_box()['width']
        page.click('#toggleModeButton')
        assert 'dark-mode' in log.get_attribute('class')
        assert page.inner_text('#elapsed') == '01:01:01'
        assert page.is_visible('#heartbeat')
        assert page.is_visible('.install-cog.cog-paused')
        assert page.locator('.cog-centre').evaluate("""e => e.currentSrc === e.previousElementSibling.currentSrc
            && getComputedStyle(e).clipPath.startsWith('circle(') && getComputedStyle(e).transform === 'none'""")
        sample.update(heartbeat_age=1)
        page.wait_for_selector('.install-cog:not(.cog-paused)')
        page.emulate_media(reduced_motion='reduce')
        assert page.locator('.cog-wheel').evaluate("e=>getComputedStyle(e).animationName==='none'")
        page.emulate_media(reduced_motion='no-preference')
        assert page.locator('.cog-wheel').evaluate("e=>getComputedStyle(e).animationName==='cog-spin'")
        page.click("#cancel button")
        page.wait_for_selector("#cancel-card")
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
        page.wait_for_selector('#save-log:has-text("Télécharger")')
        page.select_option('#surface-language','en')
        sample.update(status='RUNNING',resuming=True,total=11,completed=6,progress=54)
        page.reload()
        page.wait_for_selector('h3:has-text("Resuming SURFACE installation")')
        assert page.inner_text('#task-count')=='6 / 11'
        assert page.inner_text('#percent')=='54%'
        sample.update(status='RECOVERY_REQUIRED', hint='migration')
        page.reload()
        page.wait_for_selector('#resume-steps')
        assert 'surface install --resume' in page.inner_text('#resume-steps')
        assert not page.is_visible('#normal-retry') and not page.is_visible('#open')
        rt.save(rt.META,dict(installation_id='sample',country='BLZ',surface_cdms_version='1.1.0-beta.1'))
        sample.update(resume=dict(reason="migration",admin=False))
        page.reload()
        page.click("#recover-action")
        page.wait_for_selector("#resume-sudo")
        assert not page.locator("#resume-user").count()
        assert "sudo password" in page.inner_text("#sudo-explanation")
        assert not page.locator("#admin-explanation").count()
        sample.update(resume=dict(reason="admin_ready",admin=True),hint="admin_ready")
        page.reload()
        page.wait_for_selector("#resume-user")
        assert "Administrator setup" in page.inner_text("#recovery-title")
        assert "before SURFACE checked" in page.inner_text("#admin-explanation")
        assert "cleared the administrator password" in page.inner_text("#admin-explanation")
        assert not page.locator("#admin-conflict").count()
        sample.update(resume=dict(reason="admin",admin=True),hint="admin_conflict")
        page.reload()
        page.click("#recover-action")
        page.wait_for_selector("#resume-user")
        assert "already in use" in page.inner_text("#admin-conflict")
        assert not page.locator("#admin-explanation").count()
        assert page.locator("label[for=resume-sudo]").inner_text()=="Sudo password"
        page.fill("#resume-user","operator")
        page.fill("#resume-email","admin@example.org")
        page.fill("#resume-password","example")
        page.fill("#resume-confirm","mismatch")
        page.fill("#resume-sudo","example")
        assert page.is_disabled("#resume-submit")
        sent=[]
        def recover_request(route):
            sent.append(route.request.post_data)
            route.fulfill(status=403,json={"error":"Sudo authorization failed. Check your sudo password and try again."})
        page.route("**/recover/sample/", recover_request)
        for field in ["resume-password","resume-confirm","resume-sudo"]:
            button=page.locator(f'button[aria-controls="{field}"]')
            assert page.get_attribute("#"+field,"type")=="password"
            button.click()
            assert page.get_attribute("#"+field,"type")=="text"
            assert page.locator('#recovery-card input[type=password]').count()==2
            button.click()
            assert page.get_attribute("#"+field,"type")=="password"
        page.fill("#resume-confirm","example")
        page.click("#resume-submit")
        page.wait_for_selector("#recovery-card .v-alert")
        assert "csrfmiddlewaretoken" in sent[0] and "operator" in sent[0]
        assert not page.input_value("#resume-password") and not page.input_value("#resume-sudo")
        page.locator("#recovery-card .v-radio").last.click()
        page.wait_for_selector("#resume-user",state="hidden")
        page.fill("#resume-sudo","example")
        page.click("#resume-submit")
        page.wait_for_selector("#recovery-card .v-alert")
        assert len(sent)==2 and "skip" in sent[1] and "operator" not in sent[1]
        sample.pop('resume')
        sample.update(status='SUCCESS',restored=True,admin_verified=True,progress=100,port=8080,message='Installation successful.')
        page.reload()
        page.wait_for_selector('#copies button.danger')
        assert not page.locator('.install-cog').count()
        facts = page.inner_text('.deployment-facts')
        assert all(label in facts for label in ('Belize','1.1.0-beta.1','localhost:8080','Restored','01:01:01'))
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
        rt.save(rt.META,dict(installation_id='other',country='JAM',surface_cdms_version='1.0.0'))
        sample.update(restored=False)
        page.reload()
        page.wait_for_selector('.deployment-facts')
        facts = page.inner_text('.deployment-facts')
        assert 'Jamaica' not in facts and '1.0.0' not in facts and 'Fresh installation' in facts
        assert not page.is_visible('#restore-result')
        # Exercise actual Vue submission, but intercept it before deployment.
        from urllib.parse import parse_qs
        payloads=[]
        page.route("**/install-surface/preflight/",lambda r:r.fulfill(json={
            "ticket":"reviewed","target":"/tmp/sample/surface","replace":False,"rows":[]}))
        def capture(route):
            if route.request.method=="POST":
                payloads.append(parse_qs(route.request.post_data))
                route.fulfill(status=200,content_type="text/plain",body="captured")
            else:
                route.continue_()
        page.route("**/install-surface/",capture)
        page.goto(root+'/install-surface/')
        page.click('label[for=mode-demo]')
        assert page.locator('.tablinks').count()==4
        assert page.is_visible('#demo-note')
        page.click('.btn-continue')
        page.click('.btn-continue')
        assert page.is_visible('#checks-panel')
        page.click('.btn-back')
        assert page.is_visible('#tab1')
        for field,value in [('admin','operator'),('admin_email','user@example.org'),('admin_password','test'),('confirm_admin_password','test')]:
            page.fill('#id_'+field,value)
        for button in page.locator('#tab1 .line button:not(.hint-button)').all():
            button.click()
        page.click('.tablinks:last-child')
        page.wait_for_selector('#submitBtn:enabled')
        assert 'World map' in page.inner_text('#mode-summary')
        assert page.locator('#tab4 .review-card').count()==2
        page.click('#submitBtn')
        page.wait_for_selector('text=captured')
        demo = payloads.pop()
        assert demo['with_data']==['demo'] and 'selected_country' not in demo
        assert 'wis2box_topic_hierarchy' not in demo and 'data_path' not in demo
        page.goto(root+'/install-surface/')
        page.click('label[for=mode-demo]')
        page.click('label[for=mode-fresh]')
        assert page.locator('.tablinks').count()==5
        page.locator('.hint-button').first.focus()
        page.wait_for_selector('.v-tooltip__content:visible')
        page.click('label[for=id_django_debug]')
        page.click('label[for=id_docker_access]')
        page.click('.btn-continue')
        for field,value in [('admin','operator'),('admin_email','user@example.org'),('admin_password',' pass '),('confirm_admin_password',' pass ')]:
            page.fill('#id_'+field,value)
        for button in page.locator('#tab1 .line button:not(.hint-button)').all():
            button.click()
        page.wait_for_function("document.querySelector('#id_surface_encryption_key').value.length===44")
        page.click('.tablinks:nth-child(3)')
        assert page.locator('.tablinks:not(.active).step-done i').all_text_contents()==['✓', '✓']
        assert page.locator('.geo-map').evaluate("e=>getComputedStyle(e).borderTopWidth==='0px'")
        assert page.locator('.tablinks.active').evaluate("e=>getComputedStyle(e).boxShadow.includes('89, 198, 183')")
        page.click('.tablinks:nth-child(2)')
        page.fill('#id_confirm_admin_password','does-not-match')
        page.click('.tablinks:nth-child(3)')
        assert page.is_visible('.tablinks:nth-child(2).step-invalid')
        page.click('.tablinks:nth-child(2)')
        page.fill('#id_confirm_admin_password',' pass ')
        page.click('.tablinks:nth-child(3)')
        assert page.is_visible('.tablinks:nth-child(2).step-done')
        page.click('#geo-settings summary')
        page.fill('#id_wis2box_topic_hierarchy','origin/a/wis2/custom/data')
        page.click('#overview')
        page.click('#focus-country')
        assert page.input_value('#id_wis2box_topic_hierarchy')=='origin/a/wis2/custom/data'
        page.click('.tablinks:nth-child(5)')
        page.wait_for_selector('#submitBtn:enabled')
        assert 'origin/a/wis2/custom/data' in page.inner_text('#tab4')
        assert ' pass ' not in page.inner_text('#tab4')
        # Exercise a replacement without issuing a real installation request.
        page.route("**/install-surface/preflight/", lambda r:r.fulfill(json={
            "ticket":"reviewed","target":"/tmp/sample/surface","replace":True,
            "rows":[{"name":"Docker","status":"pass","detail":"OK"},
                    {"name":"Installation","status":"warning","detail":"Existing deployment"}]}))
        page.click('.tablinks:nth-child(4)')
        page.wait_for_selector('#check-results .green.lighten-4')
        assert page.is_visible('#check-results .amber.lighten-4')
        assert page.locator(".check-row .v-chip").first.inner_text()=="Review"
        assert page.locator(".check-totals strong").all_inner_texts()==["1","1","0"]
        assert page.eval_on_selector_all(".check-row .v-chip","els=>els.every(e=>getComputedStyle(e).borderTopWidth==='0px')")
        page.click('.btn-continue')
        page.wait_for_selector('#replace-phrase')
        assert page.is_disabled('#submitBtn')
        assert not page.locator('#replace-panel .v-alert input').count()
        assert page.locator('#replace-phrase').evaluate("e=>getComputedStyle(e).color==='rgb(20, 44, 64)'")
        page.fill('#replace-phrase','REINSTALL SURFACE')
        assert page.is_disabled('#submitBtn')
        page.fill('#replace-phrase','incorrect')
        page.click('label[for=approve-reinstall]')
        assert page.is_disabled('#submitBtn')
        page.fill('#replace-phrase','REINSTALL SURFACE')
        page.wait_for_selector('#submitBtn:enabled')
        page.click('#submitBtn')
        page.wait_for_selector('body:has-text("captured")')
        browser.close()
    from django.http import QueryDict
    from surface_app.forms import SurfaceConfigurationForm
    request=QueryDict('',mutable=True)
    for k,values in payloads[0].items():
        request.setlist(k,values)
    form=SurfaceConfigurationForm(request)
    assert form.is_valid(),form.errors
    assert form.cleaned_data['wis2box_topic_hierarchy']=='origin/a/wis2/custom/data'
    assert form.cleaned_data['django_debug'] and form.cleaned_data['docker_access']
    assert form.cleaned_data['admin_password']==' pass '
    assert request['confirm_replace']=='yes' and request['replace_phrase']=='REINSTALL SURFACE'
    assert request['approval']=='reviewed' and request['csrfmiddlewaretoken']
    print('Atlantic, same-width cards, local and mock FTP, Vue navigation, translations, fixed footer, favicon, local map fallback and restore passed.')
    web.shutdown()
