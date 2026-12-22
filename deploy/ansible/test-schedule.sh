#!/usr/bin/env bash
set -euo pipefail
cd deploy/ansible
python3 -B - <<'PY'
from settings import schedule
valid = 'binlog_interval_minutes: 10\ndaily_backup_time: "04:15"'
for value in ('2', '7', 'true', '10.0', '"{{ lookup }}"'):
    try:
        schedule(valid.replace('10', value))
    except ValueError:
        continue
    raise AssertionError(value)
for clock in ('24:00', '03:60', '12:10 UTC', '03:00\\nExecStart=other'):
    try:
        schedule(valid.replace('04:15', clock))
    except ValueError:
        continue
    raise AssertionError(clock)
PY
