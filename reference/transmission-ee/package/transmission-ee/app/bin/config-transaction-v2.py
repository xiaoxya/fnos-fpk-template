#!/usr/bin/env python3

"""Adapt native V2 wizard input and execute the existing transaction."""

import os
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

HOST_PATH = (
    "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
)


def report_error(message):

    print("[FAIL]", message, file=sys.stderr)

    logfile = os.environ.get("TRIM_TEMP_LOGFILE")

    if logfile:

        try:

            Path(logfile).write_text(
                message + "\n",
                encoding="utf-8",
            )

        except OSError:

            pass

    return 1


class NativeCredentialChangeError(ValueError):
    """Credential changes require a separate authorized entry."""


def protect_native_credentials(environment):

    # Check the adapted environment rather than raw input.
    #
    # Historical installation credentials and inactive V2
    # account fields have already been removed.

    if (
        environment.get("wizard_rpc_username", "")
        or environment.get("wizard_rpc_password", "")
    ):

        raise NativeCredentialChangeError(
            "原生配置向导不允许修改登录账户或密码，"
            "请使用独立账户管理入口。"
        )


def prepare_environment(source):

    adapter = runpy.run_path(
        str(BASE / "wizard-input.py")
    )

    result = adapter[
        "adapt_environment"
    ](source)

    # Native wizard input is not a reliable source of
    # fresh authorization for credential changes.

    protect_native_credentials(result)

    result["PATH"] = HOST_PATH

    result.pop("LD_LIBRARY_PATH", None)
    result.pop("LD_PRELOAD", None)

    # Do not allow the replacement shell to load
    # arbitrary environment startup scripts.

    result.pop("BASH_ENV", None)
    result.pop("ENV", None)

    for name in (
        "TRIM_APPDEST",
        "TRIM_PKGVAR",
    ):

        if not result.get(name):

            raise ValueError(
                "Missing application environment"
            )

    app = Path(
        result["TRIM_APPDEST"]
    ).resolve()

    var = Path(
        result["TRIM_PKGVAR"]
    ).resolve()

    if app / "bin" != BASE:

        raise ValueError(
            "Application directory mismatch"
        )

    if not var.is_dir():

        raise ValueError(
            "Application data directory unavailable"
        )

    return result


def main():

    os.umask(0o077)

    try:

        import runpy

        root = Path(
            os.environ["TRIM_PKGVAR"]
        ).resolve(strict=True)

        mutation = runpy.run_path(
            str(BASE / "mutation-process.py")
        )

        # This is an independent public entry point.
        # Never trust a caller-supplied inherited lock.

        if "FNOS_MUTATION_LOCK_FD" in os.environ:

            raise RuntimeError(
                "Unexpected inherited lifecycle descriptor"
            )

        with mutation["acquire_lock"](root) as descriptor:

            environment = prepare_environment(
                dict(os.environ)
            )

            launcher = BASE / "config-transaction"

            if not launcher.is_file():

                raise OSError(
                    "Transaction launcher missing"
                )

            environment = mutation[
                "mutation_environment"
            ](
                root,
                descriptor,
                environment,
            )

            # The original adapter is replaced by the
            # transaction launcher. Its validated lock
            # descriptor must survive execve.

            os.set_inheritable(
                descriptor,
                True,
            )

            try:

                os.execve(
                    "/bin/bash",
                    [
                        "/bin/bash",
                        str(launcher),
                    ],
                    environment,
                )

            finally:

                os.set_inheritable(
                    descriptor,
                    False,
                )

    except NativeCredentialChangeError as exc:

        return report_error(str(exc))

    except Exception as exc:

        return report_error(
            "配置输入处理失败: "
            + type(exc).__name__
        )


if __name__ == "__main__":

    sys.exit(main())
