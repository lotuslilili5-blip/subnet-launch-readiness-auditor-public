"""Subnet launch readiness auditor.

Static checks for a Bittensor subnet repository. The standard library only.
No network access.
"""

__version__ = "0.1.0"

from auditor.audit import run_audit

__all__ = ["__version__", "run_audit"]
