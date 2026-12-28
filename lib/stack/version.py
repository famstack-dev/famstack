"""The version of this source, as a person typed it for the last release.

`script/cibuild`, `scripts/bump-version.sh`, `tests/e2e/_check_versions.py`
and `apps/macos/build.sh` read the line below as text. It therefore stays one
plain assignment with double quotes. What a checkout runs, between two
releases too, is `stack.updater.running_version`.
"""

VERSION = "0.5.1"
