"""Provide tests for recording the versions of external dependencies."""

# Authors: Federico Raimondo <f.raimondo@fz-juelich.de>
# License: AGPL

import subprocess
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, ClassVar

import pytest

from junifer.datagrabber import DataType
from junifer.markers import BaseMarker
from junifer.pipeline import ExtDep
from junifer.pipeline import utils as pipeline_utils
from junifer.pipeline.utils import (
    _EXT_DEPENDENCY_REGISTRY,
    cache_with_ext_dependencies,
    check_ext_dependencies,
    get_ext_dependency_version,
    record_ext_dependency,
    recording_ext_dependencies,
    register_ext_dependency,
)
from junifer.preprocess import BasePreprocessor
from junifer.storage import StorageType
from junifer.storage.utils import get_dependency_version
from junifer.utils import run_ext_cmd


@pytest.fixture(autouse=True)
def _clear_version_cache() -> Iterator[None]:
    """Look up the versions again in each test."""
    get_ext_dependency_version.cache_clear()
    yield
    get_ext_dependency_version.cache_clear()


def _mock_output(
    monkeypatch: pytest.MonkeyPatch,
    outputs: dict[str, str | tuple[str, str]],
) -> list[str]:
    """Mock the output of the commands; return the commands run.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.
    outputs : dict
        The output of each command: its stdout, or its stdout and stderr.

    Returns
    -------
    list of str
        The commands run, filled as they are run.

    """
    run = []

    def _run(command: str, **kwargs: Any) -> subprocess.CompletedProcess:
        run.append(command)
        output = outputs.get(command, "")
        stdout, stderr = output if isinstance(output, tuple) else (output, "")
        return subprocess.CompletedProcess(
            command, 0, stdout=stdout.encode(), stderr=stderr.encode()
        )

    monkeypatch.setattr(pipeline_utils.subprocess, "run", _run)
    return run


@pytest.mark.parametrize(
    "name, command, output, expected",
    [
        (
            "afni",
            "afni -ver",
            "Precompiled binary linux_ubuntu_16_64_glw_local_shared: Aug 25 "
            "2026 (Version AFNI_26.2.05 'Gordian III')\n",
            "26.2.05",
        ),
        ("fsl", "flirt -version", "FLIRT version 6.0\n", "6.0"),
        (
            "ants",
            "antsRegistration --version",
            "ANTs Version: 2.5.0.dev1-g592625b\nCompiled: Aug 28 2023\n",
            "2.5.0.dev1-g592625b",
        ),
        (
            "freesurfer",
            "mri_binarize --version",
            "mri_binarize freesurfer 7.4.1\n",
            "7.4.1",
        ),
    ],
)
def test_get_ext_dependency_version(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    command: str,
    output: str,
    expected: str,
) -> None:
    """Test getting the versions of the external dependencies.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.
    name : str
        The name of the dependency.
    command : str
        The command run to get the version.
    output : str
        The output of the command.
    expected : str
        The expected version.

    """
    monkeypatch.delenv("FSLDIR", raising=False)
    run = _mock_output(monkeypatch, {command: output})
    assert get_ext_dependency_version(name) == expected
    # The version is looked up once
    assert get_ext_dependency_version(name) == expected
    assert run == [command]
    # As the versions of the Python packages
    assert get_dependency_version(name) == expected


def test_get_ext_dependency_version_fsldir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test getting FSL's version from $FSLDIR.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.
    tmp_path : pathlib.Path
        The path to the test directory.

    """
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "fslversion").write_text("6.0.4:ddd0a010\n")
    monkeypatch.setenv("FSLDIR", str(tmp_path))
    run = _mock_output(monkeypatch, {})
    assert get_ext_dependency_version("fsl") == "6.0.4"
    assert run == []
    # Without the file, from flirt
    get_ext_dependency_version.cache_clear()
    (tmp_path / "etc" / "fslversion").unlink()
    run = _mock_output(monkeypatch, {"flirt -version": "FLIRT version 6.0"})
    assert get_ext_dependency_version("fsl") == "6.0"
    assert run == ["flirt -version"]


def test_get_ext_dependency_version_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test the version of an external dependency that cannot be found.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.

    """
    _mock_output(monkeypatch, {"afni -ver": "afni: command not found"})
    with pytest.warns(RuntimeWarning, match="version of afni"):
        assert get_ext_dependency_version("afni") == "unknown"
    # Both outputs are shown
    get_ext_dependency_version.cache_clear()
    _mock_output(monkeypatch, {"afni -ver": ("Usage: afni", "Error: -ver")})
    with pytest.warns(RuntimeWarning, match="Usage: afniError: -ver"):
        assert get_ext_dependency_version("afni") == "unknown"


# The output of AFNI run in a container by a wrapper (on juseless), which
# prints its messages, including the path of the image, to stderr
_AFNI_VERSION = (
    "Precompiled binary linux_ubuntu_16_64_glw_local_shared: Aug 25 2026 "
    "(Version AFNI_26.2.05 'Gordian III')\n"
)
_WRAPPER_STDERR = (
    "Singularity args: \n"
    "Corrected args for AFNI: afni -ver\n"
    "Running command: /tools/afni_26.2.05/singularity_cmd exec  "
    "/tools/afni_26.2.05/afni_make_build_AFNI_26.2.05.sif afni -ver\n"
    "WARNING: While bind mounting '/tmp:/tmp': destination is already in "
    "the mount point list\n"
)


@pytest.mark.parametrize(
    "stdout, stderr",
    [
        # The version in stdout, the messages of the wrapper in stderr
        (_AFNI_VERSION, _WRAPPER_STDERR),
        # Only in stderr, as some commands print their version
        ("", _AFNI_VERSION),
    ],
)
def test_get_ext_dependency_version_stderr(
    monkeypatch: pytest.MonkeyPatch, stdout: str, stderr: str
) -> None:
    """Test getting the version from stdout first and then stderr.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.
    stdout : str
        The stdout of the command.
    stderr : str
        The stderr of the command.

    """
    _mock_output(monkeypatch, {"afni -ver": (stdout, stderr)})
    assert get_ext_dependency_version("afni") == "26.2.05"


def test_recording_ext_dependencies() -> None:
    """Test recording the external dependencies used."""
    # Not recorded outside of a context
    record_ext_dependency(ExtDep.AFNI)
    with recording_ext_dependencies() as outer:
        record_ext_dependency(ExtDep.ANTs)
        with recording_ext_dependencies() as inner:
            record_ext_dependency("fsl")
        # Also recorded in the outer context
        assert inner == {"fsl"}
    assert outer == {"ants", "fsl"}
    with recording_ext_dependencies() as other:
        pass
    assert other == set()


def test_marker_ext_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test the external dependencies used by a marker are in its metadata.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.

    """

    class _Marker(BaseMarker):
        _MARKER_INOUT_MAPPINGS: ClassVar = {
            DataType.BOLD: {"feat": StorageType.Vector},
        }

        def compute(self, input, extra_input):
            # E.g., warping a parcellation to the space of the data
            record_ext_dependency(ExtDep.ANTs)
            return {"feat": {"data": [[1.0]], "col_names": ["a"]}}

    input_ = {
        "BOLD": {
            "data": "data",
            "meta": {"element": {"subject": "sub-01"}},
        },
    }
    output = _Marker(on=["BOLD"]).fit_transform(input=input_)
    assert output["BOLD"]["feat"]["meta"]["dependencies"] == {"ants"}
    # The input is not changed
    assert "dependencies" not in input_["BOLD"]["meta"]


def test_preprocessor_ext_dependencies() -> None:
    """Test the external dependencies used by a preprocessor are recorded."""

    class _Preprocessor(BasePreprocessor):
        _VALID_DATA_TYPES: ClassVar[Sequence[str]] = ["BOLD"]

        def preprocess(self, input, extra_input=None):
            # E.g., warping a mask to the space of the data
            record_ext_dependency(ExtDep.FSL)
            return input

    input_ = {
        "BOLD": {
            "data": "data",
            "meta": {"element": {"subject": "sub-01"}},
        },
    }
    output = _Preprocessor(on=["BOLD"]).fit_transform(input=input_)
    assert output["BOLD"]["meta"]["dependencies"] == {"fsl"}


@pytest.fixture
def mytool() -> Iterator[str]:
    """Unregister the external dependency "mytool" after the test."""
    yield "mytool"
    _EXT_DEPENDENCY_REGISTRY.pop("mytool", None)


def test_register_ext_dependency_commands(
    monkeypatch: pytest.MonkeyPatch, mytool: str
) -> None:
    """Test registering an external dependency checked with commands.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        The monkeypatch fixture.
    mytool : str
        The name of the dependency.

    """
    register_ext_dependency(
        mytool,
        check="mytool --help",
        version=("mytool --version", r"mytool v(\S+)"),
    )
    found = {"mytool --help", "mytool --version", "mytool_a"}

    def _run(command: str, **kwargs: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(
            command,
            0 if command in found else 127,
            stdout=b"mytool v1.2.3\n",
        )

    monkeypatch.setattr(pipeline_utils.subprocess, "run", _run)
    assert check_ext_dependencies(mytool)
    assert check_ext_dependencies(mytool, commands=["mytool_a"])
    assert check_ext_dependencies(mytool, commands="mytool_a")
    # A missing command gives a warning
    with pytest.warns(RuntimeWarning, match="mytool_b"):
        assert check_ext_dependencies(
            mytool, commands=["mytool_a", "mytool_b"]
        )
    assert get_ext_dependency_version(mytool) == "1.2.3"
    assert get_dependency_version(mytool) == "1.2.3"
    # Not installed
    found.clear()
    assert not check_ext_dependencies(mytool, optional=True)
    with pytest.raises(RuntimeError, match="mytool is not installed"):
        check_ext_dependencies(mytool)


def test_register_ext_dependency_functions(mytool: str) -> None:
    """Test registering an external dependency with functions.

    Parameters
    ----------
    mytool : str
        The name of the dependency.

    """
    checked = []

    def _check(commands: list[str] | None = None) -> bool:
        checked.append(commands)
        return True

    register_ext_dependency(mytool, check=_check, version=lambda: "4.5")
    assert check_ext_dependencies(mytool, commands=["a"])
    assert checked == [["a"]]
    assert get_ext_dependency_version(mytool) == "4.5"
    # Its commands record it
    with recording_ext_dependencies() as recorded:
        run_ext_cmd(name="true", cmd=["true"], dependency=mytool)
    assert recorded == {mytool}
    # Only once
    with pytest.raises(ValueError, match="already registered"):
        register_ext_dependency(mytool, check=_check, version=lambda: "4.6")


def test_unknown_ext_dependency() -> None:
    """Test using an external dependency that is not registered."""
    with pytest.raises(ValueError, match="Unknown external dependency"):
        check_ext_dependencies("unknowntool")
    with pytest.raises(ValueError, match="Unknown external dependency"):
        get_ext_dependency_version("unknowntool")
    with recording_ext_dependencies():
        with pytest.raises(ValueError, match="Unknown external dependency"):
            record_ext_dependency("unknowntool")
    with recording_ext_dependencies():
        with pytest.raises(ValueError, match="Unknown external dependency"):
            run_ext_cmd(name="true", cmd=["true"], dependency="unknowntool")


def test_run_ext_cmd_records() -> None:
    """Test running an external command records its dependency."""
    with recording_ext_dependencies() as recorded:
        run_ext_cmd(name="true", cmd=["true"], dependency=ExtDep.AFNI)
        # Commands of no external dependency (e.g., to submit jobs)
        run_ext_cmd(name="true", cmd=["true"])
    assert recorded == {"afni"}


def test_cache_with_ext_dependencies() -> None:
    """Test the dependencies of cached results are recorded again."""
    computed = []

    @cache_with_ext_dependencies
    def _compute(value: int) -> int:
        computed.append(value)
        record_ext_dependency(ExtDep.AFNI)
        if value > 1:
            record_ext_dependency(ExtDep.FSL)
        return value * 2

    with recording_ext_dependencies() as first:
        assert _compute(1) == 2
    # From the cache, recording AFNI again
    with recording_ext_dependencies() as second:
        assert _compute(1) == 2
    with recording_ext_dependencies() as third:
        assert _compute(2) == 4
    assert computed == [1, 2]
    assert first == second == {"afni"}
    assert third == {"afni", "fsl"}
    _compute.cache_clear()
    assert _compute(1) == 2
    assert computed == [1, 2, 1]
