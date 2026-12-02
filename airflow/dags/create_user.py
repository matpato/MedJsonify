###############################################################################
#                                                                             #
# @file: create_user.py                                                       #
# @description: Create the Airflow web user at container start                #
# @date: December 2026                                                        #
# @version: 2.0                                                               #
#                                                                             #
# Reads [USER] from the Airflow configuration (AIRFLOW_CONFIG) and runs       #
# "airflow users create" (stable across Airflow 2.x). Does nothing if         #
# the user exists; exits with an error if it cannot be created.               #
#                                                                             #
###############################################################################

"""
Reads the [USER] section of the Airflow configuration file (AIRFLOW_CONFIG,
default /opt/airflow/dags/airflow.cfg):

    [USER]
    username = admin
    firstname = Admin
    lastname = User
    role = Admin
    email = admin@example.com
    password = admin

Uses the `airflow users` command line, which is stable across Airflow 2.x
(the Python API used before changed in Airflow 2.10). Safe to run at every
start: if the user already exists, nothing is changed. Exits with an error
(non-zero) if the user cannot be created, so the problem shows in the log.
"""
from __future__ import annotations

import configparser
import json
import os
import subprocess
import sys

CFG = os.environ.get('AIRFLOW_CONFIG', '/opt/airflow/dags/airflow.cfg')
DEFAULTS = {'username': 'admin', 'firstname': 'Admin', 'lastname': 'User',
            'role': 'Admin', 'email': 'admin@example.com', 'password': 'admin'}


def read_user() -> dict:
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(CFG)
    section = next((s for s in cfg.sections() if s.lower() == 'user'), None)
    user = dict(DEFAULTS)
    if section:
        user.update({k: v.strip() for k, v in cfg[section].items() if k in DEFAULTS and v.strip()})
    else:
        print(f"create_user: no [USER] section in {CFG}; using the defaults (admin/admin)")
    return user


def existing_users() -> set:
    r = subprocess.run(['airflow', 'users', 'list', '--output', 'json'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"create_user: could not list users:\n{r.stderr}", file=sys.stderr)
        return set()
    # the JSON list may follow log lines that also start with "[" ("[2026-...] INFO")
    lines = r.stdout.splitlines()
    for i, line in enumerate(lines):
        if line.lstrip().startswith('['):
            try:
                users = json.loads('\n'.join(lines[i:]))
            except json.JSONDecodeError:
                continue
            if isinstance(users, list):
                return {u.get('username') for u in users if isinstance(u, dict)}
    return set()


def main() -> int:
    u = read_user()
    if u['username'] in existing_users():
        print(f"create_user: user '{u['username']}' already exists")
        return 0
    r = subprocess.run(['airflow', 'users', 'create',
                        '--username', u['username'], '--password', u['password'],
                        '--firstname', u['firstname'], '--lastname', u['lastname'],
                        '--role', u['role'], '--email', u['email']],
                       capture_output=True, text=True)
    if r.returncode != 0 and u['username'] not in existing_users():
        print(f"create_user: FAILED to create '{u['username']}':\n{r.stdout}\n{r.stderr}", file=sys.stderr)
        return 1
    print(f"create_user: user '{u['username']}' created (role {u['role']})")
    return 0


if __name__ == '__main__':
    sys.exit(main())