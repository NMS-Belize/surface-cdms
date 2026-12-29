const advice = {
  admin_ready: 'Enter new administrator details or continue with existing accounts.',
  admin_conflict: 'Choose a different username or continue with existing accounts.',
  admin_create: 'Check that the new administrator username is unique and the email address is valid.',
  admin_login:
    'SURFACE is running, but administrator verification failed. Check the account before retrying.',
  migration:
    'Check migration history and dependencies on a backup copy. Avoid forcing migrations or loading fixtures.',
  credentials: 'Check the database credentials against the original production.env file.',
  backup: 'Verify the backup, available disk space and PostgreSQL readiness.',
  web: 'Check the application port and service logs. SURFACE may already be running.',
  docker: 'Check Docker Engine and Compose before retrying.',
  fixtures: 'Check the initial data script and country fixtures.',
  destination: 'Check whether the previous services stopped and their ports are free.',
  general: 'Review the last task and the installation log.',
};
(() => {
  const brand = JSON.parse(document.getElementById('run-brand').textContent);
  window.showSurfaceLogo(brand.logo);
  surfacePage({
    data: () => ({
      brand,
      run: { events: [], status: '' },
      lost: false,
      cancelDialog: false,
      sending: false,
      dark: false,
      selected: null,
      copies: [],
      removing: false,
      note: '',
      confirm: '',
      password: '',
      timer: null,
      revealed: {},
      recovering: false,
      busy: false,
      recoveryError: '',
      choice: '',
      username: '',
      email: '',
      secret: '',
      repeatSecret: '',
      sudo: '',
    }),
    computed: {
      countryName() {
        const lang = ['en', 'es', 'fr'][surfaceLocale.index];
        if (!brand.iso2 || lang === 'en' || !Intl.DisplayNames) return brand.country;
        return new Intl.DisplayNames([lang], { type: 'region' }).of(brand.iso2);
      },
      active() {
        return ['', 'RUNNING', 'PENDING', 'STARTED', 'CANCELLING'].includes(this.run.status);
      },
      success() {
        return this.run.status === 'SUCCESS';
      },
      paused() {
        return this.run.status === 'RECOVERY_REQUIRED';
      },
      tone() {
        return this.active ? 'primary' : this.success ? 'success' : this.paused ? 'warning' : 'error';
      },
      guidance() {
        return advice[this.run.hint] || advice.general;
      },
      accessNote() {
        return {
          active: 'Docker access is already active.',
          login: 'Sign out and back in to use Docker without sudo.',
          failed: 'Docker group access was not granted. Continue using sudo.',
          root: 'Docker group access was not granted. Continue using sudo.',
        }[this.run.docker_access];
      },
      statusText() {
        if (this.lost) return 'Connection lost. Retrying…';
        return (
          this.run.message ||
          (this.success ? 'Installation successful.' : this.run.current_task || 'Loading...')
        );
      },
      elapsed() {
        const s = this.run.elapsed || 0;
        return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
          .map((x) => String(x).padStart(2, '0'))
          .join(':');
      },
      logText() {
        return this.run.events
          .map((e) => e.stdout)
          .filter((x) => x && x !== 'output')
          .join('\n')
          .replace(/\x1b\[[0-9;]*m/g, '');
      },
    },
    mounted() {
      this.poll();
    },
    beforeDestroy() {
      clearTimeout(this.timer);
    },
    methods: {
      clearSecrets() {
        this.revealed = {};
        this.secret = this.repeatSecret = this.sudo = '';
        this.recoveryError = '';
      },
      openRecovery() {
        this.clearSecrets();
        this.choice = this.run.resume ? (this.run.resume.admin ? 'create' : 'resume') : 'review';
        this.recovering = true;
      },
      async recover() {
        if (this.busy) return;
        const form = new FormData(this.$refs.recoveryForm);
        form.set('action', this.choice);
        form.set('sudo', this.sudo);
        if (this.choice === 'create') {
          form.set('username', this.username);
          form.set('email', this.email);
          form.set('secret', this.secret);
          form.set('confirm', this.repeatSecret);
        }
        this.busy = true;
        this.clearSecrets();
        try {
          const response = await fetch(this.$refs.content.dataset.recover, {
            method: 'POST', body: form, cache: 'no-store', mode: 'same-origin',
          });
          const result = await response.json();
          if (response.ok && result.url) {
            location.replace(result.url);
            return;
          }
          this.recoveryError = result.error;
        } catch {
          this.recoveryError = 'Check installation status before trying again.';
        }
        this.busy = false;
      },
      ask() {
        this.cancelDialog = true;
        this.$nextTick(() => requestAnimationFrame(() => this.$refs.keepRunning?.$el.focus()));
      },
      stop() {
        if (this.sending || !this.active || !this.cancelDialog || !this.$refs.cancel) return;
        this.sending = true;
        this.$refs.cancel.submit();
      },
      async poll() {
        const ctl = new AbortController();
        const timeout = setTimeout(() => ctl.abort(), 15000);
        try {
          const response = await fetch(this.$refs.content.dataset.status, {
            cache: 'no-store',
            signal: ctl.signal,
          });
          if (!response.ok) throw Error();
          const data = await response.json();
          const log = this.$refs.log;
          const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 15;
          this.run = data;
          this.lost = false;
          if (follow) this.$nextTick(() => (log.scrollTop = log.scrollHeight));
          if (!this.active || data.status === 'CANCELLING') this.cancelDialog = false;
          if (!this.active) {
            if (this.success) this.loadCopies();
            if (this.paused && data.resume?.reason === 'admin_ready') this.openRecovery();
            return;
          }
        } catch {
          this.lost = true;
        } finally {
          clearTimeout(timeout);
        }
        this.timer = setTimeout(this.poll, 2000);
      },
      save() {
        const lines = ['SURFACE CDMS', this.run.task_id, this.run.status, this.elapsed, this.logText];
        const url = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], { type: 'text/plain' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'surface-install-' + this.run.task_id + '.log';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 3000);
      },
      clear() {
        this.selected = null;
        this.revealed = {};
        this.confirm = this.password = '';
      },
      keep() {
        this.copies = [];
        this.note = 'Copies kept indefinitely. Run surface cleanup when you’re ready to remove them.';
      },
      async loadCopies() {
        try {
          const response = await fetch(this.$refs.content.dataset.copies, { cache: 'no-store' });
          if (!response.ok) throw Error();
          this.copies = (await response.json()).rows;
        } catch {
          this.note = 'Use surface previous to check for older installations. Cleanup is always manual.';
        }
      },
      async remove() {
        if (this.removing || this.confirm !== 'REMOVE' || !this.password || !this.selected) return;
        const body = new FormData(this.$refs.remove);
        this.revealed = {};
        this.password = '';
        this.removing = true;
        this.note = 'Removing selected files…';
        try {
          const response = await fetch(this.$refs.content.dataset.copies, { method: 'POST', body });
          const result = await response.json();
          if (!response.ok) {
            this.note = result.error;
            return;
          }
          this.clear();
          this.copies = [];
          this.note = 'Selected previous installation removed.';
          await this.loadCopies();
        } catch {
          this.note = 'Connection lost. Run surface previous to check what remains.';
        } finally {
          this.removing = false;
        }
      },
    },
  });
})();
