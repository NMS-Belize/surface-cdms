// Parse only the three credential values. Never import debug or evaluate the file.
window.restoreOptions = (() => {
  const limits = [256, 512, 44];
  function extract(text) {
    const values = Object.create(null);
    const keys = [
      'SURFACE_DB_PASSWORD',
      'POSTGRES_PASSWORD',
      'SURFACE_SECRET_KEY',
      'SURFACE_SECRET_ENCRYPTION_KEY',
    ];
    for (const line of text.split(/\r?\n/)) {
      const match = line.match(/^\s*(?:export\s+)?(\w+)\s*=\s*(.*)$/);
      if (!match || !keys.includes(match[1])) continue;
      const key = match[1];
      if (key in values) throw Error('Duplicate setting ' + key + '. Check the original file.');
      let val = match[2].replace(/\s+#.*$/, '').trim();
      if (/^(['"]).*\1$/.test(val)) val = val.slice(1, -1);
      if (!/^[!-~]+$/.test(val) || /[$'"\\]/.test(val))
        throw Error('Unsupported value for ' + key + '. Check the original file.');
      values[key] = val;
    }
    if (
      values.POSTGRES_PASSWORD &&
      values.SURFACE_DB_PASSWORD &&
      values.POSTGRES_PASSWORD !== values.SURFACE_DB_PASSWORD
    )
      throw Error('The database passwords disagree. Verify the original password before continuing.');
    const result = [
      values.SURFACE_DB_PASSWORD || values.POSTGRES_PASSWORD,
      values.SURFACE_SECRET_KEY,
      values.SURFACE_SECRET_ENCRYPTION_KEY,
    ];
    if (result.some((v, i) => !v || v.length > limits[i]))
      throw Error(
        'Check the database password, secret key and encryption key. A value is missing or too long.'
      );
    if (!/^[A-Za-z0-9_-]{43}=$/.test(result[2])) throw Error('Check the original encryption key format.');
    return result;
  }
  return {
    data: () => ({
      limits,
      secrets: ['surface_database_password', 'surface_secret_key', 'surface_encryption_key'],
      ftpKeys: ['dump_ftp_host', 'dump_ftp_port', 'dump_ftp_username', 'dump_ftp_password'],
      picker: false,
      ftpRevision: 0,
      ftpOk: false,
      settingsMode: false,
      folder: '',
      parent: '',
      filter: '',
      entries: [],
      chosen: null,
      configure: false,
      notice: '',
      request: 0,
      revision: 0,
      reveal: false,
      importNote: '',
      importError: false,
      testing: false,
      ftpNote: '',
    }),
    computed: {
      remote() {
        return !this.settingsMode && this.ftp;
      },
      filtered() {
        return this.entries.filter((i) => i.name.toLowerCase().includes(this.filter.trim().toLowerCase()));
      },
      dumpKey() {
        return this.ftp ? 'dump_ftp_dump_path' : 'data_path';
      },
    },
    watch: {
      filter() {
        if (!this.filtered.includes(this.chosen)) this.chosen = null;
      },
    },
    methods: {
      source(remote) {
        this.ftp = !!remote;
        this.resetFTP();
        if (this.ftp) {
          this.f.data_path = '';
          if (!this.f.dump_ftp_port) this.f.dump_ftp_port = '21';
        } else for (const key of [...this.ftpKeys, 'dump_ftp_dump_path']) this.f[key] = '';
      },
      changeMode() {
        this.edited();
        this.reveal = this.f.new_admin = false;
        this.secrets.forEach((k) => (this.f[k] = ''));
        if (!this.restore) {
          this.source(false);
          this.f.data_path = '';
        }
      },
      edited() {
        ++this.revision;
        this.importNote = '';
        if (this.$refs.file) this.$refs.file.value = '';
      },
      async loadSettings(file, server) {
        if (!file || !this.restore) return;
        const version = ++this.revision;
        this.reveal = this.importError = false;
        this.secrets.forEach((k) => (this.f[k] = ''));
        this.importNote = 'Reading settings…';
        try {
          let values;
          if (server) {
            const data = await this.post('backups/import/', { path: file.path });
            values = data.values;
          } else {
            if (file.size > 131072) throw Error('Select an .env file smaller than 128 KiB.');
            values = extract(await file.text());
          }
          if (version !== this.revision) return;
          if (
            !Array.isArray(values) ||
            values.length !== 3 ||
            values.some((v, i) => !v || v.length > limits[i])
          )
            throw Error();
          this.secrets.forEach((k, i) => (this.f[k] = values[i]));
          this.importNote = 'Imported three values. Confirm this file belongs to the selected backup.';
        } catch (e) {
          if (version !== this.revision) return;
          this.importError = true;
          this.importNote = e.message || 'Check the original settings file.';
          this.$refs.file.value = '';
        }
      },
      async generate(i) {
        if (this.restore) return;
        const version = this.revision;
        try {
          const result = await fetch(['gen-pwd/', 'gen-sec-key/', 'gen-key/'][i], { cache: 'no-store' });
          const data = await result.json();
          if (!this.restore && this.revision === version)
            this.f[this.secrets[i]] = data.key || data.pwd || '';
        } catch {
          this.importNote = 'Could not generate the value. Try again.';
        }
      },
      ftpBody() {
        return Object.fromEntries(this.ftpKeys.map((k) => [k.slice(9), this.f[k]]));
      },
      resetFTP() {
        this.ftpRevision++;
        this.testing = this.ftpOk = false;
        this.ftpNote = '';
      },
      async testFTP() {
        this.resetFTP();
        const id = this.ftpRevision;
        const params = this.ftpBody();
        if (!params.host.trim() || !params.username.trim() || !params.password || !params.port) {
          this.ftpNote = 'Enter the FTP host, port, username and password.';
          return;
        }
        this.testing = true;
        try {
          const data = await this.post('test-ftp/', params);
          if (id !== this.ftpRevision) return;
          this.ftpOk = data.status === 'success';
          this.ftpNote = data.message;
        } catch (error) {
          if (id === this.ftpRevision) this.ftpNote = error.message || 'FTP connection failed.';
        } finally {
          if (id === this.ftpRevision) this.testing = false;
        }
      },
      closePicker() {
        this.request++;
        this.picker = false;
        this.entries = [];
        this.chosen = null;
      },
      pick(settings) {
        this.settingsMode = settings;
        this.picker = true;
        this.browse('');
      },
      async browse(folder) {
        const id = ++this.request;
        const remote = this.remote;
        this.entries = [];
        this.filter = this.folder = this.parent = '';
        this.chosen = null;
        this.configure = false;
        const params = remote ? this.ftpBody() : {};
        if (remote && Object.values(params).some((v) => !v)) {
          this.notice = 'Enter the FTP connection details before browsing.';
          this.configure = true;
          return;
        }
        this.notice = 'Loading folders and backups…';
        try {
          const kind = this.settingsMode ? 'settings' : remote ? 'ftp' : 'local';
          const data = await this.post('backups/' + kind + '/', { ...params, folder });
          if (id !== this.request) return;
          this.entries = data.items;
          this.parent = data.parent;
          this.folder = data.folder;
          this.notice = data.limited
            ? 'Showing the first 500 entries. You can also enter a path manually.'
            : '';
        } catch (e) {
          if (id === this.request) this.notice = e.message;
        }
      },
      use() {
        const selected = this.chosen;
        if (!selected) return;
        this.closePicker();
        if (this.settingsMode) return this.loadSettings(selected, true);
        this.f[this.dumpKey] = selected.path;
      },
    },
  };
})();
