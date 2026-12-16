// This component owns only the Data Capture Forms tab. The server remains the
// source of truth for access, station eligibility, revisions and validation.
(function () {
  const editor = JSON.parse(document.getElementById("capture-editor").textContent);
  const defaults = {
    synop: [
      4041, 4062, 4056, 1001, 55, 50, 10, 19, 18, 30, 60, 61, 4057, 0, 4055, 4043, 1002, 1003, 1004,
      4005, 1006, 1007, 1008, 4044, 4045, 4046, 4047, 16, 14, 1009, 1010, 4058, 1012, 1013, 4059, 1015,
      1016, 4060, 1018, 1019, 4061, 4006,
    ],
    monthly: [
      0, 16, 14, 12, 102, 103, 77, 4053, 4054, 40, 10, 18, 21, 23, 104, 106, 105, 4052, 70, 34, 33, 32,
    ],
  };
  const catalogue = Object.freeze(
    Object.fromEntries(editor.catalogue.map((v) => [v.variable_id, { ...v, id: v.variable_id }])),
  );
  const clone = (o) => JSON.parse(JSON.stringify(o));
  // Normalize server records once. Column identity always uses the variable ID,
  // including ID zero. Array positions serve only as the display order.
  function readLayout(a) {
    const hourly = a.minutes % 60 === 0;
    return {
      id: a.slug,
      revision: a.revision,
      name: a.name,
      fixed: a.system,
      desc: a.description || "",
      active: a.active,
      type: a.kind === "daily" ? "daily" : "hourly",
      amount: hourly ? a.minutes / 60 : a.minutes,
      scale: hourly ? 60 : 1,
      range: a.schedule === "range",
      start: a.start || "06:00",
      end: a.end || "18:00",
      cols: a.variables.map((c) => c.variable_id),
      heads: Object.fromEntries(a.variables.map((c) => [c.variable_id, c.custom_heading || ""])),
    };
  }
  function payload(f) {
    return {
      slug: f.id,
      revision: f.revision,
      variables: f.cols.map((id, i) => ({
        variable_id: id,
        custom_heading: (f.heads[id] || "").trim(),
        order: i + 1,
      })),
      settings: {
        name: f.name.trim(),
        description: f.desc,
        active: f.active,
        kind: f.type === "daily" ? "daily" : "intraday",
        minutes: f.type === "daily" ? 1440 : f.amount * f.scale,
        schedule: f.range ? "range" : "full_day",
        start: f.start,
        end: f.end,
      },
    };
  }
  async function post(url, data) {
    const response = await wxFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.success)
      throw new Error(
        result.message || "Could not confirm this change. Check your access and reload the form.",
      );
    return result;
  }
  const mins = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  const pad = (i) => String(i).padStart(2, "0");
  const time = (n) => pad(Math.floor(n / 60)) + ":" + pad(n % 60);
  const matches = (a, q) =>
    [a.name, a.symbol, a.title, a.code]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(q.trim().toLowerCase());

  Vue.component("capture-designer", {
    template: "#capture-designer-template",
    delimiters: ["[[", "]]"],
    props: {
      activeTab: Boolean,
      canEdit: Boolean,
      canDelete: Boolean,
      saveUrl: String,
      deleteUrl: String,
      synopUrl: String,
      dailyUrl: String,
      customUrl: String,
    },
    data() {
      const forms = Object.values(editor.layouts).map(readLayout);
      const requested = new URLSearchParams(location.search).get("form");
      const first =
        forms.find((f) => f.id === requested) || forms.find((f) => f.id === "synop") || forms[0];
      return {
        v: catalogue,
        forms,
        saved: clone(forms),
        key: first.id,
        selected: first.cols[0],
        previous: first.id,
        saving: false,
        error: "",
        clock: "",
        clockValue: null,
        pop: "",
        fq: "",
        q: "",
        hit: 0,
        dialog: "",
        action: "",
        draft: null,
        staged: [],
        checks: [],
        sq: "",
        aq: "",
        drag: null,
        over: null,
        last: null,
        big: false,
        maximum: 0,
        offset: 0,
        thumb: 0,
        visible: "",
      };
    },
    computed: {
      missingInputs() {
        if (this.key !== "synop") return [];
        const ids = new Set(this.f.cols),
          missing = [];
        if (ids.has(4055) && !ids.has(0)) missing.push("precipitation");
        if (ids.has(4057) && !ids.has(61)) missing.push("sea-level pressure");
        return missing;
      },
      scheduleChanged() {
        if (!this.key || this.daily) return false;
        const old = this.saved.find((a) => a.id === this.key);
        return (
          !!old &&
          (old.amount * old.scale !== this.f.amount * this.f.scale ||
            old.range !== this.f.range ||
            (this.f.range && (old.start !== this.f.start || old.end !== this.f.end)))
        );
      },
      positions() {
        return this.f.cols.map((_, i) => i + 1);
      },
      stagedPositions() {
        return this.staged.map((_, i) => i + 1);
      },
      f() {
        return this.forms.find((x) => x.id === this.key) || this.forms[0];
      },
      daily() {
        return this.f.type === "daily";
      },
      pos() {
        return this.f.cols.indexOf(this.selected);
      },
      col() {
        return this.v[this.selected];
      },
      dirty() {
        return this.isDirty(this.f);
      },
      schedule() {
        const f = this.f;
        return this.daily
          ? "Daily"
          : (f.amount * f.scale === 60
              ? "Hourly"
              : "Every " + f.amount + (f.scale === 60 ? " h" : " min")) +
              " · " +
              (f.range ? f.start + " – " + f.end : "Full day");
      },
      rows() {
        const f = this.f,
          start = f.range ? mins(f.start) : 0,
          end = f.range ? mins(f.end) : 1439,
          step = f.amount * f.scale;
        return Array.from(
          { length: this.daily ? 5 : Math.min(5, 1 + Math.floor((end - start) / step)) },
          (_, i) => (this.daily ? pad(i + 1) : time(start + i * step)),
        );
      },
      matches() {
        return this.forms.filter((f) => f.name.toLowerCase().includes(this.fq.trim().toLowerCase()));
      },
      results() {
        return this.list(this.f.cols, this.q);
      },
      filtered() {
        return this.list(this.staged, this.sq);
      },
      available() {
        return Object.values(this.v)
          .filter((a) => !this.staged.includes(a.id) && matches(a, this.aq))
          .sort((a, b) => a.name.localeCompare(b.name));
      },
      dialogTitle() {
        return {
          discard: "Discard edits?",
          reset: "Restore default columns?",
          delete: "Delete this form?",
          manage: "Manage columns",
          help: "Using the table designer",
          settings: { edit: "Form settings", copy: "Duplicate form", new: "Create form" }[this.action],
        }[this.dialog];
      },
      problem() {
        const d = this.draft;
        if (!d || !d.name.trim()) return "Enter a form name.";
        if (
          this.forms.some((f) => f.id !== d.id && f.name.toLowerCase() === d.name.trim().toLowerCase())
        )
          return "Choose a unique form name.";
        if (d.type === "daily") return "";
        const step = d.amount * d.scale;
        if (!Number.isInteger(d.amount) || step < 1 || step >= 1440)
          return "Use whole minutes or hours under one day.";
        if (!d.range) return 1440 % step ? "The interval must divide evenly into 24 hours." : "";
        if (!d.start || !d.end || d.start >= d.end) return "Choose a later end time on the same day.";
        return (mins(d.end) - mins(d.start)) % step
          ? "The range must contain a whole number of intervals."
          : "";
      },
    },
    methods: {
      pad,
      title(id) {
        return this.f.heads[id]?.trim() || this.v[id].name;
      },
      list(ids, q) {
        return ids
          .map((id, i) => ({ ...this.v[id], title: this.title(id), pos: i + 1 }))
          .filter((a) =>
            /^#?\d+$/.test(q.trim()) ? a.pos === Number(q.trim().replace("#", "")) : matches(a, q),
          );
      },
      isDirty(f) {
        const old = this.saved.find((a) => a.id === f.id);
        return !old || JSON.stringify(payload(f)) !== JSON.stringify(payload(old));
      },
      // Keep the loaded revision until the API accepts the entire draft.
      async save() {
        if (this.saving || !this.canEdit || !this.dirty || !this.f.cols.length) return;
        this.saving = true;
        this.error = "";
        try {
          const request = payload(this.f);
          const result = await post(this.saveUrl, request);
          const saved = readLayout({ ...result.layout, variables: request.variables });
          const original = this.saved.findIndex((a) => a.id === this.key);
          if (original < 0) this.saved.push(clone(saved));
          else this.$set(this.saved, original, clone(saved));
          this.$set(this.forms, this.forms.indexOf(this.f), saved);
          this.key = saved.id;
          this.syncLink();
          this.$emit("notice", "Form layout saved successfully.", "success");
        } catch (e) {
          this.error = e.message;
        } finally {
          this.saving = false;
        }
      },
      async confirmAction() {
        if (this.saving) return;
        if (this.dialog === "delete") {
          if (!this.canDelete || this.f.fixed || !this.key || this.dirty) return;
          this.saving = true;
          this.error = "";
          try {
            await post(this.deleteUrl, { slug: this.key, revision: this.f.revision });
            this.saved = this.saved.filter((a) => a.id !== this.key);
            this.forms = this.forms.filter((a) => a.id !== this.key);
            this.choose("synop", true);
            this.$emit("notice", "Custom form deleted. Observations were retained.", "success");
          } catch (e) {
            this.error = e.message;
          } finally {
            this.saving = false;
          }
        } else if (this.canEdit && this.dialog === "reset" && this.f.fixed) {
          const ids = defaults[this.key];
          if (!ids || ids.some((id) => !this.v[id]))
            this.error = "Default variable missing. Check your catalogue.";
          else {
            this.f.cols = ids.slice();
            this.f.heads = {};
            this.go(ids[0]);
          }
        } else if (this.canEdit && this.dialog === "discard") {
          const old = this.saved.find((a) => a.id === this.key);
          if (old) this.$set(this.forms, this.forms.indexOf(this.f), clone(old));
          else this.forms = this.forms.filter((a) => a.id);
          this.choose(old ? old.id : this.previous, true);
        }
        this.close();
      },
      syncLink() {
        const url = new URL(location.href);
        url.searchParams.set("tab", "2");
        url.searchParams.set("form", this.key);
        history.replaceState(history.state, "", url.href);
      },
      capture() {
        if (this.dirty || this.saving || !this.f.active) return;
        location.assign(
          this.f.fixed
            ? this.key === "synop"
              ? this.synopUrl
              : this.dailyUrl
            : this.customUrl + "?form=" + encodeURIComponent(this.key),
        );
      },
      toggleForms() {
        if (this.dirty || this.saving) return;
        this.pop = this.pop === "forms" ? "" : "forms";
        this.fq = "";
        this.$nextTick(() => this.$refs.formSearch?.focus());
      },
      choose(id, force = false) {
        if (!force && (this.dirty || this.saving)) return;
        this.key = id;
        this.error = "";
        this.pop = "";
        this.selected = this.f.cols[0];
        this.q = "";
        this.syncLink();
        this.$nextTick(() => {
          this.$refs.grid.scrollLeft = 0;
          this.measure();
        });
      },
      cycle(n) {
        if (!this.results.length) return;
        this.hit = (this.hit + n + this.results.length) % this.results.length;
        this.$nextTick(() =>
          this.$refs.jumpList?.children[this.hit]?.scrollIntoView({ block: "nearest" }),
        );
      },
      focusColumn(index) {
        const id = this.f.cols[index];
        if (id == null) return;
        this.go(id);
        this.$nextTick(() =>
          this.$refs.grid.querySelector("th.sel button")?.focus({ preventScroll: true }),
        );
      },
      go(id) {
        this.selected = id;
        this.pop = "";
        this.q = "";
        this.reveal();
      },
      reveal() {
        this.$nextTick(() => {
          const box = this.$refs.grid,
            h = box.querySelector("th.sel");
          if (h) {
            const x = h.getBoundingClientRect().left - box.getBoundingClientRect().left;
            if (x < 86 || x + h.offsetWidth > box.clientWidth)
              box.scrollLeft += x - 86 - (box.clientWidth - 86 - h.offsetWidth) / 2;
          }
          this.measure();
        });
      },
      measure() {
        const g = this.$refs.grid;
        if (!g || !g.clientWidth) return;
        this.maximum = Math.max(0, g.scrollWidth - g.clientWidth);
        this.offset = Math.round(g.scrollLeft);
        this.thumb = Math.max(
          42,
          Math.round(((g.clientWidth - 104) * g.clientWidth) / (g.scrollWidth || 1)),
        );
        const x = g.getBoundingClientRect().left,
          shown = [...g.querySelectorAll("th")]
            .map((a, i) => [i, a.getBoundingClientRect()])
            .filter(([i, r]) => i && r.right > x + 87 && r.left < x + g.clientWidth - 1);
        this.visible = shown.length
          ? "Columns " + shown[0][0] + "–" + shown.at(-1)[0] + " of " + this.f.cols.length
          : "No variables";
      },
      slide(n) {
        this.$refs.grid.scrollLeft += n * 154;
      },

      expand() {
        this.big = !this.big;
        this.reveal();
      },
      move(i) {
        if (!this.canEdit || this.saving || i < 0 || i >= this.f.cols.length) return;
        const a = this.f.cols;
        a.splice(i, 0, ...a.splice(this.pos, 1));
        this.reveal();
      },
      remove() {
        if (!this.canEdit || this.saving) return;
        const i = this.pos;
        if (this.f.cols.length <= 1) return;
        this.f.cols.splice(i, 1);
        this.go(this.f.cols[Math.min(i, this.f.cols.length - 1)]);
      },
      open(t) {
        this.pop = "";
        this.dialog = t;
      },
      close() {
        if (this.saving) return;
        this.clock = "";
        this.dialog = "";
      },
      // Cancel discards this independent list without changing the main draft.
      manage() {
        if (!this.canEdit || this.saving) return;
        this.staged = this.f.cols.slice();
        this.aq = this.sq = "";
        this.checks = [];
        this.last = null;
        this.open("manage");
      },
      add() {
        this.staged.push(...this.checks);
        this.last = this.checks.at(-1);
        this.checks = [];
        this.aq = this.sq = "";
        this.$nextTick(() => {
          let s = this.$refs.selectedList;
          s.scrollTop = s.scrollHeight;
        });
      },
      reorder(id, n) {
        const a = this.staged;
        if (!a.includes(id)) return;
        a.splice(n, 0, ...a.splice(a.indexOf(id), 1));
        this.last = id;
        this.$nextTick(() =>
          this.$refs.selectedList.children[this.filtered.findIndex((x) => x.id === id)]?.scrollIntoView(
            { block: "nearest" },
          ),
        );
      },
      drop(n) {
        if (!this.sq && this.drag !== null) this.reorder(this.drag, n);
        this.drag = this.over = null;
      },
      apply() {
        if (!this.canEdit || this.saving || !this.staged.length) return;
        this.f.cols = this.staged.slice();
        this.close();
        this.go(
          this.f.cols.includes(this.last)
            ? this.last
            : this.f.cols.includes(this.selected)
              ? this.selected
              : this.f.cols[0],
        );
      },

      settings(action) {
        if (this.saving || !this.canEdit || (action !== "edit" && this.dirty)) return;
        this.action = action;
        this.draft = clone(this.f);
        if (action !== "edit") {
          Object.assign(this.draft, {
            fixed: false,
            id: "",
            revision: 0,
            name: this.f.name.slice(0, 95) + " copy",
            active: true,
          });
          // A daily form has 1,440 minutes. If a copy becomes intraday,
          // start it with a valid hourly interval instead.
          if (this.daily) this.draft.amount = 1;
          if (action === "new")
            Object.assign(this.draft, {
              name: "",
              desc: "",
              cols: [],
              heads: {},
              type: "hourly",
              amount: 1,
              scale: 60,
              range: false,
              start: "06:00",
              end: "18:00",
            });
        }
        this.open("settings");
      },
      openClock(key) {
        this.clock = key;
        this.clockValue = this.draft[key];
      },
      applySettings() {
        if (!this.canEdit || this.saving || this.problem) return;
        this.draft.name = this.draft.name.trim();
        if (this.action === "edit") {
          this.$set(this.forms, this.forms.indexOf(this.f), this.draft);
        } else {
          this.previous = this.key;
          this.forms.push(this.draft);
          this.key = "";
          this.selected = this.draft.cols[0];
        }
        this.close();
        this.reveal();
        if (!this.f.cols.length) this.$nextTick(() => this.manage());
      },
      dismiss(e) {
        if (!e.target.closest(".cd-picker")) this.pop = "";
      },
      onKey(e) {
        if (e.key === "Escape" && !this.dialog) {
          if (this.pop) this.pop = "";
          else if (this.big) this.expand();
        }
      },
    },
    watch: {
      activeTab(on) {
        if (!on) {
          this.pop = "";
          this.big = false;
        } else this.reveal();
      },
    },
    mounted() {
      document.addEventListener("pointerdown", this.dismiss);
      document.addEventListener("keydown", this.onKey);
      this.observer = new ResizeObserver(() => this.measure());
      this.observer.observe(this.$refs.grid);
      this.measure();
    },
    beforeDestroy() {
      document.removeEventListener("pointerdown", this.dismiss);
      document.removeEventListener("keydown", this.onKey);
      if (this.observer) this.observer.disconnect();
    },
  });
})();
