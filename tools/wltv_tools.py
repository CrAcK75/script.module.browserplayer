"""The only link with the publishing tools of World Live TV 2, whose checkout must be next to this repository.

Those modules import a module named ``build``, a name that this repository uses too: they are loaded together with their
own ``build``, then ``sys.modules`` is put back as it was. Every other tool imports them from here.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

from build import BuildError

TOOLS_DIR = Path(__file__).resolve().parents[2] / "plugin.video.wltv" / "tools"
_NAMES = ("build", "publish_git", "publish_site", "publish")


def _load() -> list[ModuleType]:
    """Import the modules of ``_NAMES`` from the checkout of World Live TV 2, leaving no trace in ``sys.modules``.

    Raises:
        BuildError: If the checkout is missing.
    """
    if not (TOOLS_DIR / "publish.py").is_file():
        raise BuildError(f"The publishing tools of World Live TV 2 were not found in {TOOLS_DIR}")
    own = {name: sys.modules.pop(name) for name in _NAMES if name in sys.modules}
    sys.path.insert(0, str(TOOLS_DIR))
    try:
        return [importlib.import_module(name) for name in _NAMES]
    finally:
        sys.path.remove(str(TOOLS_DIR))
        for name in _NAMES:
            sys.modules.pop(name, None)
        sys.modules.update(own)


wltv_build, publish_git, publish_site, wltv_publish = _load()
