#!/bin/bash
set -e
python3 remove_db.py "$(dirname "$SBY_MAIN")"
