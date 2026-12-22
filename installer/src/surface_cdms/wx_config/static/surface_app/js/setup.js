// Vue owns the editable state. Serialize only applicable values into Django's
// CSRF-protected form. Hidden sections never submit stale credentials.
(() => {
  const config = JSON.parse(document.getElementById('wizard-data').textContent);
  const countries = JSON.parse(document.getElementById('country-data').textContent);
  const options = ['docker_access', 'django_debug'];
  const normalize = (s) =>
    String(s)
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .trim();
  config.original = Object.fromEntries(Object.keys(config.errors).map((key) => [key, config.initial[key]]));
  window.setupWizard = surfacePage({
    mixins: [restoreOptions],
    data: () => ({
      f: config.initial,
      demoBrand: config.demo_brand,
      installModes: [
        { id: 'fresh', value: 'no', label: 'Fresh installation' },
        { id: 'backup', value: 'yes', label: 'Restore a database backup' },
        { id: 'demo', value: 'demo', label: 'Demo installation' },
      ],
      options,
      flags: [...options, 'new_admin'],
      account: config.account,
      steps: ['Installation', 'Security', 'Country', 'System checks', 'Summary'],
      adminKeys: ['admin', 'admin_email', 'admin_password', 'confirm_admin_password'],
      regional: Object.keys(Object.values(countries)[0].fields),
      step: 0,
      seen: [true, false, false, false, false],
      serverErrors: Object.keys(config.errors),
      editing: false,
      ftp: !!config.initial.dump_ftp_host,
      visible: {},
      errors: Object.values(config.errors)
        .flat()
        .map((e) => e.message),
      warnings: {
        docker_access: 'Grants root-level access on this host. Sign out and back in after installation.',
        django_debug:
          'Development only. Error pages can expose settings and sensitive data. Keep off in production.',
      },
      checking: false,
      suggestions: [],
      rows: [],
      checkNote: '',
      target: '',
      ticket: '',
      confirmed: false,
      phrase: '',
      replace: false,
      sending: false,
      sequence: 0,
      timer: null,
      overviewMode: true,
      countryQuery: '',
      badges: { pass: 'Passed', warning: 'Review', fail: 'Failed' },
    }),
    computed: {
      demo() {
        return this.f.with_data === 'demo';
      },
      restore() {
        return this.f.with_data === 'yes';
      },
      admin() {
        return !this.restore || this.f.new_admin;
      },
      mismatch() {
        return !!this.f.confirm_admin_password && this.f.admin_password !== this.f.confirm_admin_password;
      },
      posted() {
        const keys = ['surface_repo_path', 'surface_port', 'with_data', ...this.secrets];
        // Django supplies all demo geography from the packaged profile.
        if (!this.demo) keys.push('selected_country', 'map_latitude', 'map_longitude', 'map_zoom', ...this.regional);
        if (this.admin) keys.push(...this.adminKeys);
        if (this.restore) keys.push(this.dumpKey, ...(this.ftp ? this.ftpKeys : []));
        return keys;
      },
      // These are local readiness hints. Django and signed checks still
      // decide whether installation may proceed.
      validPort() {
        const port = this.f.surface_port;
        return /^\d+$/.test(port) && +port > 0 && +port <= 65535 && ![52376, 5432].includes(+port);
      },
      validSteps() {
        const f = this.f;
        const present = (k) => !!String(f[k] ?? '').trim();
        const port = (v) => /^\d+$/.test(v) && +v > 0 && +v <= 65535;
        const ipv4 = String(f.dump_ftp_host || '').split('.');
        const ftpReady =
          !this.ftp ||
          (this.ftpKeys.every(present) &&
            port(f.dump_ftp_port) &&
            ipv4.length === 4 &&
            ipv4.every((n) => /^(0|[1-9]\d{0,2})$/.test(n) && +n <= 255));
        const install =
          present('surface_repo_path') &&
          this.validPort &&
          (!this.restore || (present(this.dumpKey) && ftpReady));
        const security =
          this.secrets.every(present) &&
          this.secrets.slice(0, 2).every((k) => /^[!-~]+$/.test(f[k]) && !/[$'"\\]/.test(f[k])) &&
          /^[A-Za-z0-9_-]{43}=$/.test(f.surface_encryption_key) &&
          (!this.admin ||
            (this.adminKeys.every(present) && !this.mismatch && /^[^\s@]+@[^\s@]+$/.test(f.admin_email)));
        const country =
          !!countries[f.selected_country] &&
          this.validTopic &&
          ['map_latitude', 'map_longitude', 'map_zoom'].every(present) &&
          Math.abs(f.map_latitude) <= 90 &&
          Math.abs(f.map_longitude) <= 180 &&
          Number.isInteger(+f.map_zoom) &&
          +f.map_zoom >= 0 &&
          +f.map_zoom <= 15;
        return [install, security, country];
      },
      indicators() {
        const groups = [
          ['surface_repo_path', 'surface_port', 'with_data', this.dumpKey, ...this.ftpKeys],
          [...this.adminKeys, ...this.secrets],
          ['selected_country', ...this.regional, 'map_latitude', 'map_longitude', 'map_zoom'],
        ];
        const states = this.validSteps.map((valid, i) => {
          if (groups[i].some((key) => this.serverErrors.includes(key))) return 'invalid';
          if (!this.seen[i]) return 'pending';
          if (
            (i === 0 && !!this.f.surface_port && !this.validPort) ||
            (i === 0 && this.ftp && this.ftpNote && !this.ftpOk) ||
            (i === 1 && this.mismatch) ||
            (i === 2 && this.f.selected_country && !this.validTopic)
          )
            return 'invalid';
          return valid ? 'done' : 'attention';
        });
        states.push(
          (!this.seen[3] && !this.seen[4]) ||
            this.checking ||
            !this.checkNote ||
            this.checkNote === 'Checking this computer…'
            ? 'pending'
            : !this.ticket || this.rows.some((r) => r.status === 'fail')
            ? 'invalid'
            : this.rows.some((r) => r.status === 'warning')
            ? 'attention'
            : 'done'
        );
        states.push(
          this.seen[4] &&
            (!this.complete ||
              !this.ticket ||
              (this.replace && (!this.confirmed || this.phrase !== 'REINSTALL SURFACE')))
            ? 'attention'
            : 'pending'
        );
        return states;
      },
      complete() {
        return (
          this.validTopic &&
          !(this.admin && this.mismatch) &&
          this.posted.every((k) => String(this.f[k] ?? '').trim())
        );
      },
      ready() {
        return (
          this.step === 4 &&
          !!this.ticket &&
          !this.sending &&
          !this.checking &&
          this.complete &&
          (!this.replace || (this.confirmed && this.phrase === 'REINSTALL SURFACE'))
        );
      },
      validTopic() {
        if (this.demo) return true;
        const topic = String(this.f.wis2box_topic_hierarchy || '').trim();
        return !!topic && !/[\s$'"\\#]/.test(topic);
      },
      fixedFields() {
        return this.regional.filter((k) => k !== 'wis2box_topic_hierarchy');
      },
      reviewGroups() {
        // Display only non-secret fields. Keep long paths and topic strings selectable.
        return [
          {
            step: 0,
            keys: this.review.filter(
              (k) => k.startsWith('surface_') || k.startsWith('dump_') || k === 'data_path'
            ),
          },
          { step: 1, keys: this.admin ? ['admin', 'admin_email'] : [] },
          { step: 2, keys: ['timezone_name', 'wis2box_topic_hierarchy'] },
        ].filter(group => !this.demo || group.step !== 2);
      },
      review() {
        return this.posted.filter(
          (k) => !this.secrets.includes(k) && !k.includes('password') && k !== 'with_data'
        );
      },
      summary() {
        if (this.demo) return this.t('World map · UTC · Create administrator and load demo fixtures');
        if (!this.restore) return this.t('Fresh installation · Create administrator and load initial data');
        return [
          this.t('Restore from') + ' ' + (this.ftp ? 'FTP' : this.t('Home')),
          this.t(this.admin ? 'Add administrator' : 'Keep existing accounts'),
          this.t('No fixtures will be loaded automatically.'),
        ].join(' · ');
      },
      countryFlag() {
        return countries[this.f.selected_country]?.brand.flag;
      },
      checkGroups() {
        return ['pass', 'warning', 'fail'].map((status, index) => ({
          status,
          icon: ['mdi-check-circle', 'mdi-alert', 'mdi-alert-circle'][index],
          items: this.rows.filter((row) => row.status === status),
        }));
      },
      locations() {
        return Object.values(countries)
          .map((c) => ({
            text: this.t(c.name),
            value: c.notation,
            source: c.name,
            iso: c.iso2,
            flag: c.brand.flag,
          }))
          .sort((a, b) => a.text.localeCompare(b.text));
      },
      filteredLocations() {
        const query = normalize((this.countryQuery || '').trim());
        return this.locations.filter(item => !query || this.match(item, query));
      },
      locationName() {
        const c = countries[this.f.selected_country];
        return c ? this.t(c.name) + ' · ' + c.notation : '';
      },
      // Never send secret values as part of the preflight check.
      inputs() {
        const keys = [
          'surface_repo_path',
          'surface_port',
          'with_data',
          'data_path',
          'dump_ftp_host',
          'dump_ftp_port',
          'dump_ftp_dump_path',
        ];
        return {
          ...Object.fromEntries(keys.map((k) => [k, this.f[k]])),
          ...Object.fromEntries(options.map((k) => [k, this.f[k] ? 'on' : ''])),
        };
      },
    },
    watch: {
      f: {
        deep: true,
        handler() {
          // Clear only errors for fields that have actually been edited.
          this.serverErrors = this.serverErrors.filter((k) => this.f[k] === config.original[k]);
        },
      },
      inputs() {
        this.invalidate();
        this.timer = setTimeout(this.check, 600);
      },
    },
    mounted() {
      this.check();
      document.addEventListener('keydown', this.escape);
    },
    beforeDestroy() {
      document.removeEventListener('keydown', this.escape);
      clearTimeout(this.timer);
    },
    methods: {
      selectMode(value) {
        // Re-selecting the active switch must never clear credentials.
        if (this.f.with_data === value) return;
        this.f.with_data = value;
        this.changeMode();
      },
      indicatorLabel(i) {
        const names = { pending: 'Pending', done: 'Complete', attention: 'Review', invalid: 'Failed' };
        return this.t(this.steps[i]) + ' · ' + this.t(names[this.indicators[i]]);
      },
      escape(event) {
        if (event.key === 'Escape' && this.picker) this.closePicker();
      },
      label(key) {
        return this.t(key === 'selected_country' ? 'Country ISO3 Code:' : config.labels[key]).replace(
          /:$/,
          ''
        );
      },
      optionLabel(key) {
        return key === 'docker_access'
          ? this.t('Allow Docker without sudo') + ' · ' + this.account
          : this.t('Application debug mode') + ' · SURFACE_DJANGO_DEBUG';
      },
      type(key) {
        return key.includes('password') && !this.visible[key]
          ? 'password'
          : key.endsWith('_port')
          ? 'number'
          : 'text';
      },
      eye(key) {
        return key.includes('password') ? (this.visible[key] ? 'mdi-eye-off' : 'mdi-eye') : '';
      },
      toggle(key) {
        this.$set(this.visible, key, !this.visible[key]);
      },
      match(item, q) {
        return [item.text, item.value, item.source, item.iso].some((s) =>
          normalize(s).includes(normalize(q))
        );
      },
      chooseMatch(event) {
        if (event.isComposing || !this.countryQuery?.trim()) return;
        const query = normalize(this.countryQuery.trim());
        const exact = this.filteredLocations.find(item =>
          [item.iso, item.value, item.source, item.text].some(value => normalize(value) === query)
        );
        const match = exact || (this.filteredLocations.length === 1 && this.filteredLocations[0]);
        if (match) this.choose(match.value);
      },
      revealSelection() {
        // Scroll only the directory, leaving the installer and map in place.
        const list = document.getElementById('geo-list');
        const row = list.querySelector('.chosen-location');
        if (!row) return;
        const box = list.getBoundingClientRect(), item = row.getBoundingClientRect();
        if (item.top < box.top || item.bottom > box.bottom)
          list.scrollTop += item.top - box.top - (box.height - item.height) / 2;
      },
      highlight(code) {
        window.previewLocation?.(code);
      },
      choose(code) {
        this.highlight(null);
        if (!countries[code]) return;
        this.countryQuery = '';
        this.f.selected_country = code;
        this.$nextTick(this.revealSelection);
        window.countryChanged(code);
      },
      go(i) {
        // Keep the underlying step IDs stable for validation and review links.
        if (this.demo && i === 2) i = this.step < 2 ? 3 : 1;
        if (this.step === 2 && i > 2 && this.f.selected_country && !this.validTopic) {
          document.getElementById('geo-settings').open = true;
          document.getElementById('id_wis2box_topic_hierarchy').focus();
          return;
        }
        this.$set(this.seen, i, true);
        this.step = i;
        this.$refs.scroll.scrollTop = 0;
        if (i === 2) this.$nextTick(() => { window.showCountries(); this.revealSelection(); });
        if (i === 3 || i === 4) this.check();
      },
      async post(url, params) {
        const response = await fetch(url, {
          method: 'POST',
          cache: 'no-store',
          body: new URLSearchParams(params),
          headers: { 'X-CSRFToken': this.$refs.setup.elements.csrfmiddlewaretoken.value },
        });
        const data = await response.json();
        if (!response.ok) throw Error(data.error || data.message);
        return data;
      },
      invalidate() {
        clearTimeout(this.timer);
        this.sequence++;
        this.suggestions = [];
        this.rows = [];
        this.target = this.ticket = this.phrase = '';
        this.replace = this.confirmed = false;
        this.checkNote = 'Checking this computer…';
      },
      async check() {
        this.invalidate();
        this.checking = true;
        const id = this.sequence;
        try {
          const result = await this.post(this.$refs.setup.dataset.checks, this.inputs);
          if (id !== this.sequence) return;
          this.rows = result.rows;
          this.suggestions = result.suggestions || [];
          this.ticket = result.ticket;
          this.replace = result.replace;
          this.target = result.target;
          this.checkNote = !this.ticket
            ? 'Resolve failed checks before installing.'
            : this.replace
            ? 'Reinstallation requires confirmation on the Summary tab.'
            : 'No blocking issues found. Review any warnings.';
        } catch {
          if (id === this.sequence) this.checkNote = 'Could not complete checks. Run them again.';
        } finally {
          if (id === this.sequence) this.checking = false;
        }
      },
      submit(event) {
        if (!this.ready) event.preventDefault();
        else this.sending = true;
      },
    },
  });
})();
