"""Documented limits (see API.md)."""
MAX_NAME = 200            # characters, after trimming
MAX_SOURCE = 20_000       # characters of LAMBDA source
MAX_DESCRIPTION = 2_000   # characters
MAX_VALUE = 20_000        # characters of an expected formatted value
DEFAULT_PAGE, MAX_PAGE = 50, 100
MAX_CASES = 200           # test cases per collection
MAX_PROGRAMS = 1_000
MAX_COLLECTIONS = 1_000
MAX_BODY_BYTES = 256 * 1024
SNAPSHOT_TTL_SECONDS = 600
MAX_SNAPSHOTS = 256
