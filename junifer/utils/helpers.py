"""Provide helper functions for the package."""

# Authors: Synchon Mandal <s.mandal@fz-juelich.de>
# License: AGPL

import collections.abc
import subprocess
import sys
from pathlib import Path
from typing import Any

from .logging import logger, raise_error


__all__ = [
    "check_standardize",
    "deep_update",
    "ensure_list",
    "ensure_list_or_none",
    "run_ext_cmd",
]


def run_ext_cmd(
    name: str,
    cmd: list[str],
    cwd: Path | None = None,
    dependency: str | None = None,
) -> None:
    """Run external command via subprocess.

    Parameters
    ----------
    name : str
        The name of the command.
    cmd : list of str
        The command to run as list of string.
    cwd : pathlib.Path or None, optional
        The directory to run the command in, e.g., for commands that write
        extra files in the current directory. If None, the current directory
        is used (default None).
    dependency : str or None, optional
        The external dependency the command is from (one of
        :enum:`.ExtDep` or registered with
        :func:`.register_ext_dependency`), recorded as used to store its
        version in the metadata of the features computed with it (see
        :func:`.recording_ext_dependencies`). If None, nothing is recorded
        (default None).

    Raises
    ------
    RuntimeError
        If command fails.

    """
    if dependency is not None:
        # Imported here to avoid circular import
        from ..pipeline.utils import record_ext_dependency

        record_ext_dependency(dependency)
    # Convert list to str
    cmd_str = " ".join(cmd)
    logger.info(f"{name} command to be executed:\n{cmd_str}")
    # Run command via subprocess
    process = subprocess.run(
        cmd_str,  # string needed with shell=True
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=True,  # needed for respecting $PATH
        check=False,
        cwd=cwd,
    )
    # Check for success or failure
    if process.returncode == 0:
        logger.info(
            f"{name} command succeeded with the following output:\n"
            f"{process.stdout.decode(sys.stdout.encoding)}"
        )
    else:
        raise_error(
            msg=(
                f"{name} command failed with the following error:\n"
                f"{process.stdout.decode(sys.stdout.encoding)}"
            ),
            klass=RuntimeError,
        )


def deep_update(d: dict, u: dict) -> dict:
    """Deep update `d` with `u`.

    From: "https://stackoverflow.com/questions/3232943/update-value-of-a-nested
    -dictionary-of-varying-depth"

    Parameters
    ----------
    d : dict
        The dictionary to deep-update.
    u : dict
        The dictionary to deep-update `d` with.

    Returns
    -------
    dict
        The updated dictionary.

    """
    for k, v in u.items():
        if isinstance(v, collections.abc.Mapping):
            d[k] = deep_update(d.get(k, {}), v)
        else:
            d[k] = v
    return d


def ensure_list(value: Any) -> Any:
    """Ensure list."""
    if not isinstance(value, list):
        return [value]
    else:
        return value


def ensure_list_or_none(value: Any) -> Any:
    """Ensure list or None."""
    if value is None:
        return None
    if not isinstance(value, list):
        return [value]
    else:
        return value


def check_standardize(value: Any) -> Any:
    """Check the value of a ``standardize`` parameter.

    Booleans were replaced by the strategy names used by nilearn, so they
    raise an error explaining the change instead of a generic validation
    error.

    Parameters
    ----------
    value : Any
        The value of the parameter.

    Returns
    -------
    Any
        The value of the parameter.

    Raises
    ------
    ValueError
        If ``value`` is a boolean.

    """
    if isinstance(value, bool):
        raise_error(
            "`standardize` does not accept booleans anymore, following "
            "nilearn, which is removing them: True used to z-score with the "
            "population standard deviation, while nilearn now z-scores with "
            "the sample standard deviation ('zscore_sample'). Use "
            "'zscore_sample' instead of True and None instead of False "
            f"(got {value})."
        )
    return value
