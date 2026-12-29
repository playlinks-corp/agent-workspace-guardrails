"""Keep the tests off the network and away from the real user cache.

Importing this points the version cache at a temporary folder and switches the
update check off, for this process and everything it starts. Every test module
imports it, because an installed hook would otherwise look its source up.
"""

from __future__ import annotations

import os
import tempfile


CACHE_HOME = tempfile.TemporaryDirectory(prefix="guardrails-cache-")
os.environ["XDG_CACHE_HOME"] = CACHE_HOME.name
os.environ["LOCALAPPDATA"] = CACHE_HOME.name
os.environ["AGENT_GUARDRAILS_NO_UPDATE_CHECK"] = "1"
