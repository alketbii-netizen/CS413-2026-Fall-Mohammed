"""Mounts the separate Assign07 LAMBDA3 JSON-RPC service at POST /rpc.

This module imports only the Assign07 envelope handler (assigns/07/MySolution
/rpc.py). It has no access to the account or library database; the database
service itself never parses, checks or runs LAMBDA source.
"""
from __future__ import annotations

import sys
from pathlib import Path

A7 = Path(__file__).resolve().parents[3] / "07" / "MySolution"


def load_handler():
    if str(A7) not in sys.path:
        sys.path.insert(0, str(A7))
    import rpc as a7_rpc  # Assign07 rpc.py: handle_payload(text) -> (status, body|None)
    return a7_rpc.handle_payload
