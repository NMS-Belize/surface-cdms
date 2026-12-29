"""CLI access decisions without a real socket, sudo or account changes."""
import os
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner
from surface_cdms import cli, docker_access as access

runner = CliRunner()
with patch.dict(os.environ, {"DOCKER_HOST": "", "DOCKER_CONTEXT": ""}), \
        patch.object(access.subprocess, "run", return_value=SimpleNamespace(stdout="default")) as context, \
        patch("socket.socket") as sock, patch.object(cli, "validate_sudo_password", return_value=True) as validate:
    connect = sock.return_value.__enter__.return_value.connect
    for name, function in (("up", "start_services"), ("down", "stop_services"),
                           ("restart", "restart_services"), ("containers", "show_containers"), ("logs", "show_logs")):
        with patch.object(cli, function, return_value=0) as action:
            for reason in (None, PermissionError(), FileNotFoundError()):
                validate.reset_mock()
                action.reset_mock()
                connect.side_effect = reason
                output = runner.invoke(cli.main, [name], input="test-only\n")
                assert output.exit_code == 0, output.output
                assert action.call_count == 1 and "test-only" not in output.output
                assert validate.called == isinstance(reason, PermissionError)
                args, kwargs = action.call_args
                assert (kwargs.get("sudo") if name=="logs" else args[0]) == (
                    "test-only" if isinstance(reason, PermissionError) else None)
    connect.side_effect = PermissionError()
    context.return_value.stdout = "remote"
    assert access.compose_password(None, validate) is None
    with patch.dict(os.environ, {"DOCKER_HOST":"unix:///tmp/test.sock"}):
        connect.reset_mock()
        assert access.compose_password(None, validate) is None
        connect.assert_not_called()

with patch("surface_cdms.previous.privileged") as privileged, \
        patch.object(access, "account", return_value="operator"), \
        patch("os.geteuid",return_value=1234), patch("os.getegid",return_value=1234), \
        patch("os.getgroups",return_value=[]), patch("grp.getgrnam") as lookup:
    group = SimpleNamespace(gr_gid=444, gr_mem=[])
    lookup.return_value = group
    assert access.grant("test") == "login"
    privileged.assert_called_once_with("test", ["/usr/sbin/usermod","-aG","docker","--","operator"])
    privileged.reset_mock()
    group.gr_mem.append("operator")
    assert access.grant("test") == "login"
    with patch("os.getgroups",return_value=[444]):
        assert access.grant("test") == "active"
    privileged.assert_not_called()
print("Local Docker access, prompt fallback and opt-in group membership passed.")
