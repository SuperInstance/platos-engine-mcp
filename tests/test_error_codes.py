"""The README's error-code list is the core's vocabulary, held against the code.

The server answers with the core's error codes, and the README is where a
client reads what they are. A list that drifts from the code is a client that
read a promise the server does not keep, so the two are checked against each
other here. The HTTP sibling holds its own list against the same vocabulary
the same way.
"""

from __future__ import annotations

import re
from pathlib import Path

from platos_engine.protocol import ErrorCode, Retryability

from platos_engine_mcp.tools import INTERNAL, INVALID_REQUEST

README = Path(__file__).resolve().parents[1] / "README.md"

#: The line of the README that lists the codes. A client reads this line and
#: nothing else, so this line is the list.
CODE_LINE = "is the core's error code"


def _documented_codes() -> set[str]:
    """Return the codes the README's error-code line names."""
    for line in README.read_text(encoding="utf-8").splitlines():
        if CODE_LINE in line:
            _, _, listed = line.partition(":")
            return set(re.findall(r"`([a-z_]+)`", listed))
    return set()


def test_the_readme_names_every_core_error_code() -> None:
    """Every code the core defines is in the README's list."""
    documented = _documented_codes()
    assert documented, "the README no longer names the core's error codes"
    missing = sorted(code.value for code in ErrorCode if code.value not in documented)
    assert not missing, f"codes the core defines and the README does not: {missing}"


def test_the_readme_names_no_code_the_core_does_not_define() -> None:
    """The README's list is the core's vocabulary and nothing else."""
    defined = {code.value for code in ErrorCode}
    unknown = sorted(code for code in _documented_codes() if code not in defined)
    assert not unknown, f"codes the README names that the core does not define: {unknown}"


def test_the_codes_this_server_raises_are_core_codes() -> None:
    """A code this server made up would be a second vocabulary for one fact."""
    defined = {code.value for code in ErrorCode}
    for code in (INVALID_REQUEST, INTERNAL):
        assert code in defined, f"{code} is not a code the core defines"


def test_the_readme_names_every_core_retryability() -> None:
    """The retryability vocabulary is the core's too."""
    readme = README.read_text(encoding="utf-8")
    missing = sorted(
        value for value in {r.value for r in Retryability} if f"`{value}`" not in readme
    )
    assert not missing, f"retryabilities the core defines and the README does not: {missing}"
