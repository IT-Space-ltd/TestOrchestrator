"""Production WSGI entry point.

Production WSGI entry point — Waitress binds loopback for internal
probes; the in-process Cheroot tier owns the public listeners:

    waitress-serve --listen=127.0.0.1:8080 wsgi:app

Never run the Flask development server in production.
"""

import os

from testorchestrator import create_app

app = create_app()

if __name__ == "__main__":
    # Convenience for `python wsgi.py`; identical to waitress-serve above.
    from testorchestrator import frontend
    frontend.serve_production(app)
