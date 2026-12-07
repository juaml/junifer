"""Provide utility functions for pipeline sub-package."""

# Authors: Synchon Mandal <s.mandal@fz-juelich.de>
#          Federico Raimondo <f.raimondo@fz-juelich.de>
# License: AGPL

import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import validate_call

from ..utils import raise_error, warn_with_log


__all__ = [
    "ExtDep",
    "check_ext_dependencies",
    "get_ext_dependencies",
    "get_ext_dependency_version",
    "record_ext_dependency",
    "recording_ext_dependencies",
]


class ExtDep(StrEnum):
    """Accepted external dependencies."""

    AFNI = "afni"
    FSL = "fsl"
    ANTs = "ants"
    FreeSurfer = "freesurfer"


@validate_call
def check_ext_dependencies(
    name: ExtDep, optional: bool = False, **kwargs: Any
) -> bool:
    """Check if external dependency `name` is found if mandatory.

    Parameters
    ----------
    name : :enum:`.ExtDep`
        The name of the dependency.
    optional : bool, optional
        Whether the dependency is optional (default False).
    **kwargs : dict
        Extra keyword arguments.

    Returns
    -------
    bool
        Whether the external dependency was found.

    Raises
    ------
    RuntimeError
        If ``name`` is mandatory and is not found.

    """
    # Check for afni
    if name == "afni":
        found = _check_afni(**kwargs)
    # Check for fsl
    elif name == "fsl":
        found = _check_fsl(**kwargs)
    # Check for ants
    elif name == "ants":
        found = _check_ants(**kwargs)
    # Check for freesurfer
    elif name == "freesurfer":
        found = _check_freesurfer(**kwargs)

    # Check if the dependency is mandatory in case it's not found
    if not found and not optional:
        raise_error(
            msg=(
                f"{name} is not installed but is "
                "required by one of the pipeline steps"
            ),
            klass=RuntimeError,
        )
    return found


def _check_afni(commands: list[str] | None = None) -> bool:
    """Check if AFNI is present in the system.

    Parameters
    ----------
    commands : list of str, optional
        The commands to specifically check for from AFNI. If None, only
        the basic afni version would be looked up, else, would also
        check for specific commands (default None).

    Returns
    -------
    bool
        Whether afni is found or not.

    """
    completed_process = subprocess.run(
        "afni --version",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    afni_found = completed_process.returncode == 0

    # Check for specific commands
    if afni_found and commands is not None:
        if not isinstance(commands, list):
            commands = [commands]
        # Store command found results
        commands_found_results = {}
        # Set all commands found flag to True
        all_commands_found = True
        # Check commands' existence
        for command in commands:
            command_process = subprocess.run(
                [command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                shell=True,  # is unsafe but kept for resolution via PATH
                check=False,
            )
            command_found = command_process.returncode == 0
            commands_found_results[command] = (
                "found" if command_found else "not found"
            )
            # Set flag to trigger warning
            all_commands_found = all_commands_found and command_found
        # One or more commands were missing
        if not all_commands_found:
            warn_with_log(
                "AFNI is installed but some of the required commands "
                "were not found. These are the results: "
                f"{commands_found_results}"
            )
    return afni_found


def _check_fsl(commands: list[str] | None = None) -> bool:
    """Check if FSL is present in the system.

    Parameters
    ----------
    commands : list of str, optional
        The commands to specifically check for from FSL. If None, only
        the basic FSL flirt version would be looked up, else, would also
        check for specific commands (default None).

    Returns
    -------
    bool
        Whether FSL is found or not.

    """
    completed_process = subprocess.run(
        "flirt",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    fsl_found = (
        completed_process.returncode == 1 or completed_process.returncode == 0
    )

    # Check for specific commands
    if fsl_found and commands is not None:
        if not isinstance(commands, list):
            commands = [commands]
        # Store command found results
        commands_found_results = {}
        # Set all commands found flag to True
        all_commands_found = True
        # Check commands' existence
        for command in commands:
            command_process = subprocess.run(
                [command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                shell=True,  # is unsafe but kept for resolution via PATH
                check=False,
            )
            # FSL commands are incoherent with respect to status code hence a
            # blanket to only look for no command found
            command_found = command_process.returncode != 127
            commands_found_results[command] = (
                "found" if command_found else "not found"
            )
            # Set flag to trigger warning
            all_commands_found = all_commands_found and command_found
        # One or more commands were missing
        if not all_commands_found:
            warn_with_log(
                "FSL is installed but some of the required commands "
                "were not found. These are the results: "
                f"{commands_found_results}"
            )
    return fsl_found


def _check_ants(commands: list[str] | None = None) -> bool:
    """Check if ANTs is present in the system.

    Parameters
    ----------
    commands : list of str, optional
        The commands to specifically check for from ANTs. If None, only
        the basic ANTS help would be looked up, else, would also
        check for specific commands (default None).

    Returns
    -------
    bool
        Whether ANTs is found or not.

    """
    completed_process = subprocess.run(
        "ANTS --help",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    ants_found = completed_process.returncode == 0

    # Check for specific commands
    if ants_found and commands is not None:
        if not isinstance(commands, list):
            commands = [commands]
        # Store command found results
        commands_found_results = {}
        # Set all commands found flag to True
        all_commands_found = True
        # Check commands' existence
        for command in commands:
            command_process = subprocess.run(
                [command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                shell=True,  # is unsafe but kept for resolution via PATH
                check=False,
            )
            command_found = command_process.returncode == 1
            commands_found_results[command] = (
                "found" if command_found else "not found"
            )
            # Set flag to trigger warning
            all_commands_found = all_commands_found and command_found
        # One or more commands were missing
        if not all_commands_found:
            warn_with_log(
                "ANTs is installed but some of the required commands "
                "were not found. These are the results: "
                f"{commands_found_results}"
            )
    return ants_found


def _check_freesurfer(commands: list[str] | None = None) -> bool:
    """Check if FreeSurfer is present in the system.

    Parameters
    ----------
    commands : list of str, optional
        The commands to specifically check for from FreeSurfer. If None, only
        the basic FreeSurfer help would be looked up, else, would also
        check for specific commands (default None).

    Returns
    -------
    bool
        Whether FreeSurfer is found or not.

    """
    completed_process = subprocess.run(
        "recon-all -help",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    fs_found = completed_process.returncode == 0

    # Check for specific commands
    if fs_found and commands is not None:
        if not isinstance(commands, list):
            commands = [commands]
        # Store command found results
        commands_found_results = {}
        # Set all commands found flag to True
        all_commands_found = True
        # Check commands' existence
        for command in commands:
            command_process = subprocess.run(
                [command],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                shell=True,  # is unsafe but kept for resolution via PATH
                check=False,
            )
            command_found = command_process.returncode == 0
            commands_found_results[command] = (
                "found" if command_found else "not found"
            )
            # Set flag to trigger warning
            all_commands_found = all_commands_found and command_found
        # One or more commands were missing
        if not all_commands_found:
            warn_with_log(
                "FreeSurfer is installed but some of the required commands "
                "were not found. These are the results: "
                f"{commands_found_results}"
            )
    return fs_found


# The command to get the version of each external dependency and the regular
# expression to find the version in its output
_EXT_VERSION_COMMANDS = {
    "afni": ("afni -ver", r"AFNI_(\d[^\s')]*)"),
    "fsl": ("flirt -version", r"FLIRT version (\S+)"),
    "ants": ("antsRegistration --version", r"ANTs Version: (\S+)"),
    "freesurfer": ("mri_binarize --version", r"freesurfer (\S+)"),
}


@cache
def get_ext_dependency_version(name: str) -> str:
    """Get the version of an external dependency.

    FSL's version is read from ``$FSLDIR/etc/fslversion`` if it exists, and
    else from ``flirt -version``; the versions of the other dependencies from
    the output of one of their commands. The version is looked up once per
    process.

    Parameters
    ----------
    name : str
        The name of the dependency (one of :enum:`.ExtDep`).

    Returns
    -------
    str
        The version of the dependency, or ``"unknown"`` if it cannot be
        found.

    """
    name = ExtDep(name).value
    if name == ExtDep.FSL:
        fsldir = os.environ.get("FSLDIR")
        if fsldir:
            version_file = Path(fsldir) / "etc" / "fslversion"
            if version_file.is_file():
                # E.g., "6.0.4:ddd0a010"
                return version_file.read_text().strip().split(":")[0]
    command, pattern = _EXT_VERSION_COMMANDS[name]
    process = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    output = process.stdout.decode(errors="replace")
    match = re.search(pattern, output)
    if match is None:
        warn_with_log(
            f"Could not get the version of {name} from the output of "
            f"`{command}`, it is recorded as unknown: {output}"
        )
        return "unknown"
    return match.group(1)


# The external dependencies used by the pipeline step being run (see
# `recording_ext_dependencies`)
_RECORDED_EXT_DEPENDENCIES: ContextVar[set[str] | None] = ContextVar(
    "_RECORDED_EXT_DEPENDENCIES", default=None
)


def record_ext_dependency(name: str) -> None:
    """Record that an external dependency is used.

    The dependency is recorded for the pipeline step being run, to store its
    version in the metadata of the features (see
    :func:`.recording_ext_dependencies`). It is for the external dependencies
    used depending on the data (e.g., to warp a parcellation to the space of
    the data); the ones that a pipeline step always uses are in its
    ``_EXT_DEPENDENCIES`` or ``_CONDITIONAL_DEPENDENCIES``.

    Parameters
    ----------
    name : str
        The name of the dependency (one of :enum:`.ExtDep`).

    """
    recorded = _RECORDED_EXT_DEPENDENCIES.get()
    if recorded is not None:
        recorded.add(ExtDep(name).value)


@contextmanager
def recording_ext_dependencies() -> Iterator[set[str]]:
    """Record the external dependencies used in the context.

    The dependencies recorded in a nested context are also recorded in the
    outer one.

    Yields
    ------
    set of str
        The names of the external dependencies used, filled while the context
        runs.

    """
    recorded: set[str] = set()
    token = _RECORDED_EXT_DEPENDENCIES.set(recorded)
    try:
        yield recorded
    finally:
        _RECORDED_EXT_DEPENDENCIES.reset(token)
        outer = _RECORDED_EXT_DEPENDENCIES.get()
        if outer is not None:
            outer.update(recorded)


def get_ext_dependencies(obj: Any) -> set[str]:
    """Get the external dependencies that a pipeline step always uses.

    They are the mandatory ones in its ``_EXT_DEPENDENCIES`` and in the ones
    of the classes its ``_CONDITIONAL_DEPENDENCIES`` select with its
    ``using``, as checked before running it.

    Parameters
    ----------
    obj : object
        The pipeline step.

    Returns
    -------
    set of str
        The names of the external dependencies.

    """

    def _own(cls: Any) -> set[str]:
        return {
            ExtDep(dependency["name"]).value
            for dependency in getattr(cls, "_EXT_DEPENDENCIES", None) or []
            if not dependency.get("optional", False)
        }

    names = _own(obj)
    using = getattr(obj, "using", None)
    for dependency in getattr(obj, "_CONDITIONAL_DEPENDENCIES", None) or []:
        if using is not None and dependency["using"] == using:
            depends_on = dependency["depends_on"]
            if not isinstance(depends_on, list):
                depends_on = [depends_on]
            for entry in depends_on:
                names |= _own(entry)
    return names
