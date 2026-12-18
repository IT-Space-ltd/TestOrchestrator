# Minimal Arktos Drumlin extension example

This package is intentionally small and is used by the PLG regression tests.
It registers one additional report kind and one read-only case panel.

Install it on the server with the product's Python environment, for example
from the repository checkout:

```sh
.venv/bin/python -m pip install examples/extensions/tm_example_extension
```

Then open **Drumlin → Settings → Extensions** as an administrator, confirm
compatibility/state, and enable or configure the package. There is no web
upload or installation mechanism. The service contract is documented in
`docs/tm/Extension-Service-Interface.md`.
