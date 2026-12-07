#!/usr/bin/env python3

import ast
import grp
import os
import pwd
import stat
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


BASE = (
    Path(__file__).resolve().parents[3]
    / "package/transmission-ee/app/bin"
)

MODULES = (
    "lifecycle-control.py",
    "mutation-process.py",
    "transaction-journal.py",
    "config-worker.py",
    "restore-config-entry.py",
)

NATIVE_ROOT = Path(
    "/vol2/@appdata/transmission-ee"
)


def load_policy(filename):

    source = (BASE / filename).read_text()

    tree = ast.parse(source)

    nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "fnos_root_permissions"
    ]

    assert len(nodes) == 1

    module = ast.Module(
        body=nodes,
        type_ignores=[],
    )

    namespace = {
        "Path": Path,
        "os": os,
        "stat": stat,
    }

    exec(
        compile(module, filename, "exec"),
        namespace,
    )

    return namespace["fnos_root_permissions"]


class NativeRootTests(unittest.TestCase):

    def check_policy(
        self,
        expected,
        *,
        mode=0o770,
        uid=950,
        owner=950,
        gid=945,
        path=NATIVE_ROOT,
        username="transmission-ee",
        groupname="transmission-ee",
        members=None,
        groups=(901, 945),
        extra_primary_member=False,
        directory=True,
    ):

        account = SimpleNamespace(
            pw_name=username,
            pw_uid=uid,
            pw_gid=901,
        )

        group = SimpleNamespace(
            gr_name=groupname,
            gr_mem=(
                ["transmission-ee"]
                if members is None
                else members
            ),
        )

        users = [account]

        if extra_primary_member:

            users.append(
                SimpleNamespace(
                    pw_name="unexpected-user",
                    pw_uid=1001,
                    pw_gid=gid,
                )
            )

        info = SimpleNamespace(
            st_uid=owner,
            st_gid=gid,
            st_mode=(
                stat.S_IFDIR
                if directory
                else stat.S_IFREG
            ) | mode,
        )

        with (
            patch.object(os, "geteuid", return_value=uid),
            patch.object(os, "getegid", return_value=901),
            patch.object(os, "getgroups", return_value=groups),
            patch.object(pwd, "getpwuid", return_value=account),
            patch.object(pwd, "getpwall", return_value=users),
            patch.object(grp, "getgrgid", return_value=group),
        ):

            for filename in MODULES:

                with self.subTest(module=filename):

                    policy = load_policy(filename)

                    self.assertEqual(
                        policy(path, info),
                        expected,
                    )

    def test_native_770_allowed(self):
        self.check_policy(True)

    def test_native_700_allowed(self):
        self.check_policy(True, mode=0o700)

    def test_native_750_allowed(self):
        self.check_policy(True, mode=0o750)

    def test_world_write_rejected(self):
        self.check_policy(False, mode=0o777)

    def test_unexpected_775_rejected(self):
        self.check_policy(False, mode=0o775)

    def test_wrong_owner_rejected(self):
        self.check_policy(False, owner=1000)

    def test_wrong_account_rejected(self):
        self.check_policy(False, username="another-app")

    def test_shared_group_rejected(self):
        self.check_policy(False, groupname="AppUsers")

    def test_missing_group_membership_rejected(self):
        self.check_policy(False, groups=(901,))

    def test_extra_group_member_rejected(self):
        self.check_policy(
            False,
            members=["transmission-ee", "other"],
        )

    def test_extra_primary_group_member_rejected(self):
        self.check_policy(
            False,
            extra_primary_member=True,
        )

    def test_arbitrary_root_770_rejected(self):
        self.check_policy(
            False,
            path=Path("/tmp/transmission-ee"),
        )

    def test_private_config_770_rejected(self):
        self.check_policy(
            False,
            path=NATIVE_ROOT / "config",
        )

    def test_private_backups_770_rejected(self):
        self.check_policy(
            False,
            path=NATIVE_ROOT / "backups",
        )

    def test_private_transaction_770_rejected(self):
        self.check_policy(
            False,
            path=NATIVE_ROOT / ".config-transaction-test",
        )

    def test_root_exception_rejected(self):
        self.check_policy(
            False,
            uid=0,
            owner=0,
        )

    def test_regular_file_rejected(self):
        self.check_policy(
            False,
            directory=False,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
