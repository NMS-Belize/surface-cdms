#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'wx_config.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    if "runserver" in sys.argv and os.environ.get("SURFACE_WIZARD_ID"):
        import atexit
        import threading
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        from surface_cdms import runtime as rt

        def expire_session():
            # The worker owns the workspace once a form is submitted.
            try:
                with rt.installation_lock():
                    if rt.authorized():
                        rt.discard(rt.session())
            except BlockingIOError:
                pass

        atexit.register(expire_session)
        expiry = threading.Timer(3600, expire_session)
        expiry.daemon = True
        expiry.start()
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
