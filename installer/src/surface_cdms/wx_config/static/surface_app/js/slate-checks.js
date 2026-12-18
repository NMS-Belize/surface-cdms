(() => {
  const byId = id => document.getElementById(id);
  const form = byId('installation');
  const fields = form.elements;
  const button = byId('submitBtn');
  const reviewChecks = byId('review-checks');
  const note = byId('check-feedback');
  const review = byId('replace-panel');
  const keys = ['surface_repo_path', 'surface_port', 'with_data', 'data_path',
                'dump_ftp_host', 'dump_ftp_port', 'dump_ftp_dump_path'];
  let revision = 0, timer, tab = 0, replace = false;

  function updateButton() {
    const accepted = fields.confirm_replace.checked && fields.replace_phrase.value === 'REINSTALL SURFACE';
    reviewChecks.textContent = fields.approval.value ? 'Review system checks' : 'Review required system checks';
    button.disabled = tab !== 4 || !fields.approval.value || (replace && !accepted);
    button.textContent = replace ? 'Reinstall SURFACE' : 'Install SURFACE';
    if (tab === 4) {
      byId('form-readiness').textContent = !check_filled_fields() ? 'Complete all required fields before installing.' : '';
    }
  }

  function reset() {
    revision++;
    clearTimeout(timer);
    fields.approval.value = '';
    fields.confirm_replace.checked = false;
    fields.replace_phrase.value = '';
    replace = false;
    review.hidden = true;
    byId('check-results').replaceChildren();
    note.textContent = 'Checking this computer…';
    reviewChecks.textContent = 'Checking this computer…';
    button.disabled = true;
  }

  async function refresh() {
    reset();
    const id = revision;
    const data = new URLSearchParams();
    for (const key of keys) data.set(key, fields[key].value);
    try {
      const response = await fetch(form.dataset.checks, {
        method: 'POST', body: data, headers: {'X-CSRFToken': fields.csrfmiddlewaretoken.value}
      });
      const result = await response.json();
      if (id !== revision) return;
      if (!response.ok) {
        reviewChecks.textContent = 'Review required system checks';
        note.textContent = result.error || 'Checks unavailable. Try again.';
        return;
      }
      for (const row of result.rows) {
        const line = document.createElement('div');
        line.className = 'check-row ' + row.status;
        const badge = {pass:'Passed', warning:'Review', fail:'Failed'}[row.status];
        for (const value of [badge, row.name, row.detail]) {
          const span = document.createElement('span');
          span.textContent = value;
          line.append(span);
        }
        byId('check-results').append(line);
      }
      fields.approval.value = result.ticket;
      replace = result.replace;
      review.hidden = !replace;
      byId('replace-details').textContent = 'Selected installation: ' + result.target;
      note.textContent = !result.ticket ? 'Resolve failed checks before installing.' :
        replace ? 'Reinstallation requires confirmation on the Summary tab.' : 'No blocking issues found. Review any warnings.';
      updateButton();
    } catch {
      if (id === revision) reviewChecks.textContent = note.textContent = 'Could not complete checks. Run them again.';
    }
  }

  window.displayChecks = n => {
    tab = n;
    if (n === 3 || n === 4) refresh();
    else updateButton();
  };
  form.addEventListener('input', event => {
    if (keys.includes(event.target.name) || event.target.id === 'toggle-ftp') {
      reset();
      timer = setTimeout(refresh, 600);
    } else if (tab === 4) updateButton();
  });
  form.addEventListener('submit', event => {
    if (button.disabled || !check_filled_fields()) event.preventDefault();
    else button.disabled = true;
  });
  byId('check-again').addEventListener('click', refresh);
  document.addEventListener('DOMContentLoaded', refresh);
})();
