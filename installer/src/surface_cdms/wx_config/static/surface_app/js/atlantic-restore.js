// One dialog serves two independent selections. Environment mode reads three
// settings and must not change the backup source or clear the selected dump.
// The request and revision counters discard late responses after user edits.
(() => {
  const el = id => document.getElementById(id);
  const fields = el('installation').elements;
  const secrets = [fields.surface_database_password, fields.surface_secret_key, fields.surface_encryption_key];
  const picker = el('picker');
  const file = el('import-env');
  const note = el('import-note');
  let request = 0, revision = 0;
  const restore = () => fields.with_data.value === 'yes';
  const ftp = () => el('toggle-ftp').checked;
  const newAdmin = () => !restore() || fields.new_admin.checked;

  function closePicker() {
    request++;
    if (picker.open) picker.close();
    el('backup-items').replaceChildren();
  }
  function reveal(show) {
    secrets.forEach(field => field.type = show ? 'text' : 'password');
    el('reveal').textContent = show ? 'Hide security values' : 'Show security values';
    el('reveal').setAttribute('aria-pressed', String(show));
  }
  el('reveal').onclick = () => reveal(secrets[0].type === 'password');
  function update() {
    reveal(false);
    closePicker();
    el('restore-security').hidden = !restore();
    el('fresh-security').hidden = restore();
    el('admin-fields').hidden = !newAdmin();
    el('admin-fields').querySelectorAll('input').forEach(input => {
      input.disabled = !newAdmin();
      input.required = newAdmin();
    });
    document.querySelectorAll('#tab1 .btn-generate').forEach(button => {
      button.hidden = restore();
      button.disabled = restore();
    });
    el('ftp-details').style.display = ftp() ? 'block' : 'none';
    el('manual-dump-details').style.display = ftp() ? 'none' : 'block';
    el('test-ftp-result').textContent = '';
  }
  el('toggle-ftp').checked = Boolean(fields.dump_ftp_host.value);
  el('toggle-ftp').addEventListener('change', update);
  fields.new_admin.addEventListener('change', update);
  document.querySelectorAll('[name=with_data]').forEach(input => input.addEventListener('change', () => {
    revision++;
    secrets.forEach(field => field.value = '');
    file.value = note.textContent = '';
    fields.new_admin.checked = false;
    if (!restore()) {
      el('toggle-ftp').checked = false;
      el('toggle-ftp').dispatchEvent(new Event('change'));
      fields.data_path.value = '';
    }
    update();
  }));
  window.restoreSummary = () => {
    [6,7,8].forEach(n => el('summary'+n).closest('.summary-item').hidden = !newAdmin());
    const language = window.wizardState.language;
    const from = ['Restore from ', 'Restaurar desde ', 'Restaurer depuis '];
    const admin = ['Add administrator', 'Añadir administrador', 'Ajouter un administrateur'];
    const keep = ['Keep existing accounts','Conservar las cuentas existentes','Conserver les comptes existants'];
    const fixtures = ['No fixtures will be loaded automatically.', 'Los datos iniciales no se cargarán automáticamente.', 'Les données initiales ne seront pas chargées automatiquement.'];
    el('mode-summary').textContent = restore()
      ? from[language] + (ftp() ? 'FTP · '+fields.dump_ftp_dump_path.value : fields.data_path.value) +
        ' · ' + (newAdmin() ? admin : keep)[language] +
        ' · ' + fixtures[language]
      : 'Fresh installation · Create administrator and load initial data';
  };

  // Read only known assignments. Never evaluate shell code or upload the entire file.
  function extract(text) {
    const values = Object.create(null);
    const keys = ['SURFACE_DB_PASSWORD','POSTGRES_PASSWORD','SURFACE_SECRET_KEY','SURFACE_SECRET_ENCRYPTION_KEY'];
    for (const line of text.split(/\r?\n/)) {
      const match = line.match(/^\s*(?:export\s+)?(\w+)\s*=\s*(.*)$/);
      if (!match || !keys.includes(match[1])) continue;
      const key = match[1];
      if (key in values) throw Error('Duplicate setting '+key+'. Check the original file.');
      let val = match[2].replace(/\s+#.*$/, '').trim();
      if (/^(['"]).*\1$/.test(val)) val = val.slice(1,-1);
      if (!/^[!-~]+$/.test(val) || /[$'"\\]/.test(val)) throw Error('Unsupported value for '+key+'. Check the original file.');
      values[key] = val;
    }
    if (values.POSTGRES_PASSWORD && values.SURFACE_DB_PASSWORD && values.POSTGRES_PASSWORD !== values.SURFACE_DB_PASSWORD)
      throw Error('The database passwords disagree. Verify the original password before continuing.');
    const result = [values.SURFACE_DB_PASSWORD || values.POSTGRES_PASSWORD, values.SURFACE_SECRET_KEY, values.SURFACE_SECRET_ENCRYPTION_KEY];
    if (result.some((v,i) => !v || v.length > secrets[i].maxLength)) throw Error('Check the database password, secret key and encryption key. A value is missing or too long.');
    if (!/^[A-Za-z0-9_-]{43}=$/.test(result[2])) throw Error('Check the original encryption key format.');
    return result;
  }
  secrets.forEach(field => field.addEventListener('input', () => {
    revision++;
    file.value = note.textContent = '';
  }));
  el('local-env').onclick = () => file.click();
  async function importValues(selected, server) {
    reveal(false);
    const version = ++revision;
    if (!selected || !restore()) return;
    secrets.forEach(field => field.value = '');
    note.textContent = 'Reading settings…';
    try {
      let values;
      if (server) {
        file.value = '';
        const response = await fetch('backups/import/', {
          method:'POST', cache:'no-store', body:new URLSearchParams({path:selected.path}),
          headers:{'X-CSRFToken':fields.csrfmiddlewaretoken.value}
        });
        if (!response.ok) throw Error('Could not read the .env file. Check the file or enter the values manually.');
        values = (await response.json()).values;
        if (!Array.isArray(values) || values.length !== 3 ||
            values.some((v,i)=>!v || v.length > secrets[i].maxLength))
          throw Error('Check the database password, secret key and encryption key. A value is missing or too long.');
      } else {
        if (selected.size > 131072) throw Error('Select an .env file smaller than 128 KiB.');
        values = extract(await selected.text());
      }
      if (version !== revision) return;
      secrets.forEach((field,i) => field.value = values[i]);
      fields.surface_encryption_key.dispatchEvent(new Event('change',{bubbles:true}));
      note.className = '';
      note.textContent = 'Imported three values. Confirm this file belongs to the selected backup.';
    } catch (error) {
      if (version !== revision) return;
      file.value = '';
      note.className = 'error';
      note.textContent = error.message;
    }
  };

  file.onchange = () => importValues(file.files[0], false);

  const items = el('backup-items');
  const search = el('filter-backups');
  const apply = el('use-backup');
  const notice = el('browser-note');
  let settingsMode = false, sourceFTP = false, chosen = null, limited = false;

  function selectBackup(item) {
    chosen = item;
    apply.disabled = !item;
    el('picked-file').textContent = item?.name || '';
    for (const button of items.querySelectorAll('.archive')) {
      button.setAttribute('aria-pressed', String(button.dataset.path === item?.path));
    }
  }

  function filter() {
    const term = search.value.trim().toLocaleLowerCase();
    let matches = 0;
    for (const button of items.children) {
      button.hidden = !button.dataset.name.toLocaleLowerCase().includes(term);
      if (!button.hidden) matches++;
    }
    if (chosen && !chosen.name.toLocaleLowerCase().includes(term)) selectBackup(null);
    notice.textContent = !matches && settingsMode ? 'No matching folders or .env files.' : !matches ? (term ? 'No matching folders or backups.' : 'No folders or backups found.') :
      limited ? 'Showing the first 500 entries. You can also enter a path manually.' : '';
  }
  search.oninput = filter;

  function openPicker(settings) {
    settingsMode = settings;
    picker.classList.toggle('settings-mode', settings);
    el('picker-title').textContent = settings ? 'Choose an .env file' : 'Choose a backup';
    picker.querySelector('label[for="filter-backups"]').textContent = settings ? 'Find a folder or .env file' : 'Find a folder or backup';
    apply.textContent = settings ? 'Use settings' : 'Use backup';
    browse('',settings ? false : ftp());
  }
  async function browse(folder = '', remote = sourceFTP) {
    const id = ++request;
    sourceFTP = remote;
    items.replaceChildren();
    selectBackup(null);
    search.value = '';
    search.disabled = true;
    el('folder-name').textContent = '';
    el('configure-ftp').hidden = true;
    el('local-source').setAttribute('aria-pressed',String(!remote));
    el('ftp-source').setAttribute('aria-pressed',String(remote));
    el('roots').hidden = remote;
    el('up-folder').hidden = true;
    if (!picker.open) picker.showModal();
    const body = new URLSearchParams({folder});
    if (remote) {
      for (const key of ['host','port','username','password']) {
        const value = fields['dump_ftp_'+key].value;
        if (!value) {
          notice.textContent = 'Enter the FTP connection details before browsing.';
          el('configure-ftp').hidden = false;
          return;
        }
        body.set(key,value);
      }
    }
    notice.textContent = settingsMode ? 'Reading settings…' : 'Loading folders and backups…';
    try {
      const response = await fetch('backups/'+(settingsMode?'settings':remote?'ftp':'local')+'/', {
        method:'POST',body,headers:{'X-CSRFToken':fields.csrfmiddlewaretoken.value}
      });
      const data = await response.json();
      if (id !== request) return;
      if (!response.ok) { notice.textContent = data.message; return; }
      el('folder-name').textContent = data.folder;
      limited = data.limited;
      el('up-folder').hidden = !data.parent;
      el('up-folder').onclick = () => browse(data.parent);
      for (const item of data.items) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = item.dir ? 'folder' : 'archive';
        button.dataset.name = button.textContent = item.name;
        button.dataset.path = item.path;
        if (!item.dir) button.setAttribute('aria-pressed','false');
        button.onclick = () => item.dir ? browse(item.path) : selectBackup(item);
        items.append(button);
      }
      search.disabled = false;
      filter();
      if (matchMedia('(pointer:fine)').matches) search.focus();
    } catch {
      if (id === request) notice.textContent = 'Could not read this folder. Enter the file path manually.';
    }
  }
  function changeSource(remote) {
    if (ftp() === remote) return;
    el('toggle-ftp').checked = remote;
    el('toggle-ftp').dispatchEvent(new Event('change',{bubbles:true}));
  }
  el('configure-ftp').onclick = () => {
    closePicker();
    changeSource(true);
    fields.dump_ftp_host.focus();
  };
  apply.onclick = () => {
    if (!chosen) return;
    if (settingsMode) {
      const selected = chosen;
      closePicker();
      importValues(selected, true);
      return;
    }
    const path = chosen.path;
    closePicker();
    changeSource(sourceFTP);
    const target = sourceFTP ? fields.dump_ftp_dump_path : fields.data_path;
    target.value = path;
    target.dispatchEvent(new Event('input',{bubbles:true}));
    target.focus();
  };
  picker.oncancel = () => closePicker();
  el('local-source').onclick = () => browse('',false);
  el('ftp-source').onclick = () => browse('',true);
  el('close-picker').onclick = closePicker;
  el('roots').querySelectorAll('button').forEach(btn => btn.onclick = () => browse(btn.dataset.folder,false));
  el('browse-local').onclick = el('browse-ftp').onclick = () => openPicker(false);
  el('browse-env').onclick = () => openPicker(true);
  el('ftp-details').querySelectorAll('input').forEach(input => input.addEventListener('input', () => {
    closePicker();
    el('test-ftp-result').textContent = '';
  }));
  update();
})();
