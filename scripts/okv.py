#!/usr/bin/env python3
"""okv - Offline Knowledge Vault CLI entrypoint.

Backwards-compatible wrapper delegating to `okv.cli.main()`.
Supports running from the repo root, from a portable vault drive (`app/okv`),
or after `pip install .`.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _cand in (_ROOT, _ROOT / "app"):
    if (_cand / "okv" / "__init__.py").exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from okv.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
