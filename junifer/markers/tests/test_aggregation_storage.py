"""Provide tests for storing the output of the aggregation markers."""

# Authors: Asadullah Maliyawala
# License: AGPL

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import nibabel as nib
import numpy as np
import pytest
from numpy.testing import assert_allclose, assert_array_equal

from junifer.data import (
    CoordinatesRegistry,
    MapsRegistry,
    ParcellationRegistry,
)
from junifer.markers import (
    MapsAggregation,
    ParcelAggregation,
    SphereAggregation,
)
from junifer.pipeline import WorkDirManager
from junifer.storage import HDF5FeatureStorage, SQLiteFeatureStorage
from junifer.storage.base import BaseFeatureStorage


if TYPE_CHECKING:
    from junifer.markers.base import BaseMarker


SPACE = "MNI152NLin6Asym"
LABELS = ["a", "b"]
MARKERS = {
    "parcels": (ParcelAggregation, {"parcellation": "two_rois"}),
    "spheres": (SphereAggregation, {"coords": "two_rois", "radius": 1.5}),
    "maps": (MapsAggregation, {"maps": "two_rois"}),
}


@pytest.fixture(autouse=True)
def two_rois(tmp_path: Path) -> Iterator[None]:
    """Register a parcellation, coordinates and maps with two ROIs."""
    affine = np.eye(4)
    labels = np.zeros((8, 8, 8), dtype=np.int16)
    labels[1:4, 1:7, 1:7] = 1
    labels[4:7, 1:7, 1:7] = 2
    parcellation_path = tmp_path / "parcellation.nii.gz"
    nib.save(nib.Nifti1Image(labels, affine), parcellation_path)
    maps_path = tmp_path / "maps.nii.gz"
    maps = np.stack([labels == 1, labels == 2], axis=-1).astype(np.float32)
    nib.save(nib.Nifti1Image(maps, affine), maps_path)

    ParcellationRegistry().register(
        name="two_rois",
        parcellation_path=parcellation_path,
        parcels_labels=LABELS,
        space=SPACE,
    )
    CoordinatesRegistry().register(
        name="two_rois",
        coordinates=np.array([[2, 3, 3], [5, 3, 3]]),
        voi_names=LABELS,
        space=SPACE,
    )
    MapsRegistry().register(
        name="two_rois", maps_path=maps_path, maps_labels=LABELS, space=SPACE
    )
    WorkDirManager().workdir = tmp_path / "workdir"
    yield
    for registry in (ParcellationRegistry, CoordinatesRegistry, MapsRegistry):
        registry().deregister(name="two_rois")


def _input(data_type: str, n_timepoints: int | None = None) -> dict:
    """Get the input of a marker with a few different integer values."""
    shape = (8, 8, 8) if n_timepoints is None else (8, 8, 8, n_timepoints)
    data = np.random.default_rng(0).integers(0, 4, size=shape)
    return {
        data_type: {
            "data": nib.Nifti1Image(data.astype(np.float32), np.eye(4)),
            "space": SPACE,
            "meta": {"element": {"subject": "sub-01"}, "dependencies": set()},
        }
    }


@pytest.mark.parametrize(
    "storage_class", [HDF5FeatureStorage, SQLiteFeatureStorage]
)
@pytest.mark.parametrize("time_method", ["mean", "std", "mode", "count"])
@pytest.mark.parametrize("marker", MARKERS)
def test_time_aggregation_storage(
    tmp_path: Path,
    marker: str,
    time_method: str,
    storage_class: type[BaseFeatureStorage],
) -> None:
    """Test storing and reading the data aggregated over time.

    Parameters
    ----------
    tmp_path : pathlib.Path
        The path to the test directory.
    marker : str
        The parametrized key of the marker.
    time_method : str
        The parametrized time aggregation method.
    storage_class : type
        The parametrized storage class.

    """
    klass, params = MARKERS[marker]
    input = _input("BOLD", n_timepoints=5)
    instance: BaseMarker = klass(
        **params, time_method=time_method, on="BOLD", name="agg"
    )
    output = instance.fit_transform(input)["BOLD"]["aggregation"]
    assert output["data"].shape == (1, 2)

    storage = storage_class(uri=tmp_path / "features" / "test.db")
    instance.fit_transform(input, storage=storage)
    df = storage.read_df(feature_name="BOLD_agg_aggregation")
    assert list(df.columns) == LABELS
    assert list(df.index.get_level_values("subject")) == ["sub-01"]
    assert_allclose(df.to_numpy(), output["data"], rtol=1e-6)


@pytest.mark.parametrize(
    "storage_class", [HDF5FeatureStorage, SQLiteFeatureStorage]
)
@pytest.mark.parametrize(
    "data_type, n_timepoints", [("VBM_GM", None), ("BOLD", 5)]
)
@pytest.mark.parametrize("marker", ["parcels", "spheres"])
def test_mode_storage(
    tmp_path: Path,
    marker: str,
    data_type: str,
    n_timepoints: int | None,
    storage_class: type[BaseFeatureStorage],
) -> None:
    """Test storing and reading the mode of the voxels of each ROI.

    Parameters
    ----------
    tmp_path : pathlib.Path
        The path to the test directory.
    marker : str
        The parametrized key of the marker.
    data_type : str
        The parametrized data type.
    n_timepoints : int or None
        The parametrized number of time points.
    storage_class : type
        The parametrized storage class.

    """
    klass, params = MARKERS[marker]
    input = _input(data_type, n_timepoints=n_timepoints)
    instance: BaseMarker = klass(
        **params, method="mode", on=data_type, name="agg"
    )
    output = instance.fit_transform(input)[data_type]["aggregation"]
    assert output["data"].shape == (n_timepoints or 1, 2)
    if marker == "parcels":
        data = input[data_type]["data"].get_fdata()
        # The mode is the most frequent of the integer values
        expected = [
            np.bincount(roi[..., 0].astype(int).ravel()).argmax()
            for roi in (
                data.reshape(8, 8, 8, -1)[1:4, 1:7, 1:7],
                data.reshape(8, 8, 8, -1)[4:7, 1:7, 1:7],
            )
        ]
        assert_array_equal(output["data"][0], expected)

    storage = storage_class(uri=tmp_path / "features" / "test.db")
    instance.fit_transform(input, storage=storage)
    df = storage.read_df(feature_name=f"{data_type}_agg_aggregation")
    assert list(df.columns) == LABELS
    assert_array_equal(df.to_numpy(), output["data"])
