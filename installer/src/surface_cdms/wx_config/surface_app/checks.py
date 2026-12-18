"""Session-bound approval, verified again inside the installation lock."""
from pathlib import Path
import yaml
from django.core import signing
from surface_cdms import runtime as rt
from surface_cdms.preflight import report


class ReviewRequired(ValueError):
    pass


def inspect(data, network):
    env = rt.session() / "deployment/env/extravars"
    archive = Path(yaml.safe_load(env.read_text())["surface_artifact_path"])
    return report(data, archive, (rt.session() / "sudo").read_text(), network)


def review(data):
    """Issue a short-lived ticket for the exact destination, backup and host state shown to the operator."""
    rows, plan = inspect(data, True)
    return {
        "rows": rows,
        "ticket": signing.dumps(plan, salt=rt.session().name, compress=True) if plan else "",
        "replace": bool(plan and plan["state"][0] == "replace"),
        "target": plan.get("target"),
    }


def approved(form):
    """Check for drift before the worker starts. The playbook repeats checks around shutdown."""
    try:
        previous = signing.loads(form.data.get("approval", ""), salt=rt.session().name, max_age=1800)
    except signing.BadSignature:
        raise ReviewRequired("Run the system checks again before installing.")
    _, current = inspect(form.cleaned_data, False)
    if not current or current != previous:
        raise ReviewRequired("The destination, backup or system changed. Review the checks again.")
    replacing = current["state"][0] == "replace"
    if replacing and (form.data.get("confirm_replace") != "yes" or
                      form.data.get("replace_phrase") != "REINSTALL SURFACE"):
        raise ReviewRequired("Confirm the existing installation before continuing.")
    return dict(current, replace=replacing, confirmed=True)
