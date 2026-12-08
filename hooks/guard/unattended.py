"""AI_UNATTENDED, read once for every hook (risk 0587; docs/sdlc/specs/shared-task-state.md R9).

The rule: set when the value is non-empty and not 0, false or no, case and blanks ignored. The other
packages keep their own copy, because they install apart and import nothing from here:
skills/ai-task/rr_state/fs.py, skills/project-update/rr_update/gate.py and skills/rr-setup/setup.py.
tests/test_unattended_parity.py feeds all of them the same values. Stdlib only: hooks run under
`python3 -I -S`.
"""
import os


def ai_unattended():
    """AI_UNATTENDED is set when it is non-empty and not 0, false or no (case
    and blanks ignored): one rule in every reader (risk 0587)."""
    return os.environ.get("AI_UNATTENDED", "").strip().lower() not in ("", "0", "false", "no")
