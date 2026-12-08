"""Provide utility functions for pipeline sub-package."""

# Authors: Synchon Mandal <s.mandal@fz-juelich.de>
#          Federico Raimondo <f.raimondo@fz-juelich.de>
# License: AGPL

import os
import re
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from functools import cache, lru_cache, wraps
from pathlib import Path
from typing import Any

from ..utils import raise_error, warn_with_log


__all__ = [
    "ExtDep",
    "cache_with_ext_dependencies",
    "check_ext_dependencies",
    "get_ext_dependency_version",
    "record_ext_dependency",
    "recording_ext_dependencies",
    "register_ext_dependency",
]


class ExtDep(StrEnum):
    """External dependencies registered by junifer.

    Other external dependencies can be registered with
    :func:`.register_ext_dependency`.

    """

    AFNI = "afni"
    FSL = "fsl"
    ANTs = "ants"
    FreeSurfer = "freesurfer"


@dataclass(frozen=True)
class _ExtDependency:
    """How to check an external dependency and get its version."""

    check: Callable[..., bool]
    version: Callable[[], str]


# The registered external dependencies (name -> how to check it and get its
# version); filled with the ones of junifer at the end of the module
_EXT_DEPENDENCY_REGISTRY: dict[str, _ExtDependency] = {}


def _command_found(command: str) -> bool:
    """Check whether a command is found (it does not fail as not found).

    Parameters
    ----------
    command : str
        The command to run.

    Returns
    -------
    bool
        Whether the command is found.

    """
    process = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    # 127 is the exit status of the shell if the command is not found
    return process.returncode != 127


def _version_from_command(name: str, command: str, pattern: str) -> str:
    """Get the version of an external dependency from a command's output.

    Parameters
    ----------
    name : str
        The name of the dependency.
    command : str
        The command to run.
    pattern : str
        The regular expression to find the version in the output of the
        command, with the version as its first group. It is searched in
        stdout first and then in stderr, as the wrappers running a command
        (e.g., in a container) print their messages to stderr, which could
        match too (e.g., the path of the container image).

    Returns
    -------
    str
        The version, or ``"unknown"`` if it is not in the output.

    """
    process = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        shell=True,  # is unsafe but kept for resolution via PATH
        check=False,
    )
    outputs = [
        stream.decode(errors="replace")
        for stream in (process.stdout, process.stderr)
        if stream
    ]
    for output in outputs:
        match = re.search(pattern, output)
        if match is not None:
            return match.group(1)
    warn_with_log(
        f"Could not get the version of {name} from the output of "
        f"`{command}`, it is recorded as unknown: {''.join(outputs)}"
    )
    return "unknown"


def register_ext_dependency(
    name: str,
    check: str | Callable[..., bool],
    version: tuple[str, str] | Callable[[], str],
) -> None:
    """Register an external dependency.

    Pipeline steps can then list it in their ``_EXT_DEPENDENCIES`` (to check
    it before running and store its version in the metadata of the features)
    and :func:`.record_ext_dependency` can record its use. Extensions (e.g.,
    loaded with ``with`` in the YAML) register theirs when imported.

    Parameters
    ----------
    name : str
        The name of the dependency. It must not be the name of a Python
        package, as it is stored with them in the dependencies of the
        metadata.
    check : str or callable
        How to check that the dependency is installed: a command that is
        found if the dependency is installed (e.g., ``"mrconvert -version"``),
        or a function returning whether it is installed, called with the
        keys of the ``_EXT_DEPENDENCIES`` entry other than ``name`` and
        ``optional`` (e.g., ``commands``). With a command, the ``commands``
        of the entry are also checked to be found.
    version : tuple of (str, str) or callable
        How to get the version of the dependency: a command and a regular
        expression finding the version in its output, as its first group
        (e.g., ``("mrconvert -version", r"== mrconvert (\\S+)")``), or a
        function returning the version.

    Raises
    ------
    ValueError
        If ``name`` is already registered.

    """
    if name in _EXT_DEPENDENCY_REGISTRY:
        raise_error(
            f"The external dependency {name} is already registered",
            klass=ValueError,
        )
    if isinstance(check, str):
        check_command = check

        def check(commands: list[str] | str | None = None) -> bool:
            if not _command_found(check_command):
                return False
            if commands is None:
                return True
            if not isinstance(commands, list):
                commands = [commands]
            not_found = [c for c in commands if not _command_found(c)]
            if not_found:
                warn_with_log(
                    f"{name} is installed but some of the required "
                    f"commands were not found: {not_found}"
                )
            return True

    if not callable(version):
        version_command, pattern = version

        def version() -> str:
            return _version_from_command(name, version_command, pattern)

    _EXT_DEPENDENCY_REGISTRY[name] = _ExtDependency(
        check=check, version=version
    )


def _get_registered(name: str) -> _ExtDependency:
    """Get a registered external dependency.

    Parameters
    ----------
    name : str
        The name of the dependency.

    Returns
    -------
    _ExtDependency
        How to check the dependency and get its version.

    Raises
    ------
    ValueError
        If ``name`` is not registered.

    """
    if name not in _EXT_DEPENDENCY_REGISTRY:
        raise_error(
            f"Unknown external dependency: {name}. The registered ones are "
            f"{sorted(_EXT_DEPENDENCY_REGISTRY)}; others can be registered "
            "with `register_ext_dependency`",
            klass=ValueError,
        )
    return _EXT_DEPENDENCY_REGISTRY[name]


def check_ext_dependencies(
    name: str, optional: bool = False, **kwargs: Any
) -> bool:
    """Check if external dependency `name` is found if mandatory.

    Parameters
    ----------
    name : str
        The name of the dependency (one of :enum:`.ExtDep` or registered
        with :func:`.register_ext_dependency`).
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
    found = _get_registered(str(name)).check(**kwargs)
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


@cache
def get_ext_dependency_version(name: str) -> str:
    """Get the version of an external dependency.

    The version is looked up once per process.

    Parameters
    ----------
    name : str
        The name of the dependency (one of :enum:`.ExtDep` or registered
        with :func:`.register_ext_dependency`).

    Returns
    -------
    str
        The version of the dependency, or ``"unknown"`` if it cannot be
        found.

    """
    return _get_registered(str(name)).version()


def _fsl_version() -> str:
    """Get FSL's version.

    It is read from ``$FSLDIR/etc/fslversion`` if it exists (e.g.,
    ``"6.0.4"``), and else from ``flirt -version`` (e.g., ``"6.0"``).

    Returns
    -------
    str
        The version, or ``"unknown"`` if it cannot be found.

    """
    fsldir = os.environ.get("FSLDIR")
    if fsldir:
        version_file = Path(fsldir) / "etc" / "fslversion"
        if version_file.is_file():
            # E.g., "6.0.4:ddd0a010"
            return version_file.read_text().strip().split(":")[0]
    return _version_from_command(
        "fsl", "flirt -version", r"FLIRT version (\S+)"
    )


# The external dependencies used by the pipeline step being run (see
# `recording_ext_dependencies`)
_RECORDED_EXT_DEPENDENCIES: ContextVar[set[str] | None] = ContextVar(
    "_RECORDED_EXT_DEPENDENCIES", default=None
)


def record_ext_dependency(name: str) -> None:
    """Record that an external dependency is used.

    The dependency is recorded for the pipeline step being run, to store its
    version in the metadata of the features computed with it (see
    :func:`.recording_ext_dependencies`). :func:`.run_ext_cmd` records the
    dependency of the command it runs; call it to record a dependency used
    in another way.

    Parameters
    ----------
    name : str
        The name of the dependency (one of :enum:`.ExtDep` or registered
        with :func:`.register_ext_dependency`).

    """
    recorded = _RECORDED_EXT_DEPENDENCIES.get()
    if recorded is not None:
        recorded.add(str(_get_name(name)))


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


def cache_with_ext_dependencies(func: Callable) -> Callable:
    """Cache the results of a function, with the external dependencies used.

    As :func:`functools.lru_cache` (with no size limit), but the external
    dependencies recorded when computing a result are recorded again each
    time it is returned from the cache, so that they are stored in the
    metadata of all the features computed with it (e.g., the ALFF and fALFF
    maps computed once with AFNI for two markers). Use it instead of
    :func:`functools.lru_cache` for the functions that run external
    commands.

    Parameters
    ----------
    func : callable
        The function to cache (its arguments must be hashable).

    Returns
    -------
    callable
        The cached function, with ``cache_clear()`` to clear its cache.

    """

    @lru_cache(maxsize=None, typed=True)
    def _cached(*args: Any, **kwargs: Any) -> tuple[Any, frozenset[str]]:
        with recording_ext_dependencies() as recorded:
            result = func(*args, **kwargs)
        return result, frozenset(recorded)

    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        result, recorded = _cached(*args, **kwargs)
        for name in recorded:
            record_ext_dependency(name)
        return result

    wrapper.cache_clear = _cached.cache_clear  # type: ignore[attr-defined]
    return wrapper


def _get_name(name: str) -> str:
    """Get the name of a registered external dependency, as a string.

    Parameters
    ----------
    name : str
        The name of the dependency.

    Returns
    -------
    str
        The name.

    Raises
    ------
    ValueError
        If ``name`` is not registered.

    """
    name = str(name)
    _get_registered(name)
    return name


# The external dependencies of junifer
register_ext_dependency(
    ExtDep.AFNI,
    check=_check_afni,
    version=("afni -ver", r"AFNI_(\d[^\s')]*)"),
)
register_ext_dependency(
    ExtDep.FSL,
    check=_check_fsl,
    version=_fsl_version,
)
register_ext_dependency(
    ExtDep.ANTs,
    check=_check_ants,
    version=("antsRegistration --version", r"ANTs Version: (\S+)"),
)
register_ext_dependency(
    ExtDep.FreeSurfer,
    check=_check_freesurfer,
    version=("mri_binarize --version", r"freesurfer (\S+)"),
)
