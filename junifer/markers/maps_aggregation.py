"""Provide class for maps aggregation."""

# Authors: Synchon Mandal <s.mandal@fz-juelich.de>
# License: AGPL

from typing import Annotated, Any, ClassVar, Literal

import numpy as np
from nilearn.maskers import NiftiMapsMasker
from pydantic import BeforeValidator

from ..api.decorators import register_marker
from ..data import get_data
from ..datagrabber import DataType
from ..stats import get_aggfunc_by_name
from ..storage import StorageType
from ..typing import Dependencies, MarkerInOutMappings
from ..utils import ensure_list_or_none, raise_error, warn_with_log
from .base import BaseMarker, logger


__all__ = ["MapsAggregation"]

_on = Literal[
    DataType.T1w,
    DataType.T2w,
    DataType.BOLD,
    DataType.VBM_GM,
    DataType.VBM_WM,
    DataType.VBM_CSF,
    DataType.FALFF,
    DataType.GCOR,
    DataType.LCOR,
]


@register_marker
class MapsAggregation(BaseMarker):
    """Class for maps aggregation.

    Parameters
    ----------
    maps : str
        The name of the map(s) to use.
        See :func:`.list_data` for options.
    time_method : str or None, optional
        The aggregation function to use for time series after applying
        :term:`method` (only applicable to BOLD data). If None,
        it will not operate on the time dimension (default None).
    time_method_params : dict or None, optional
        The parameters to pass to the time aggregation method (default None).
    on : {``DataType.T1w``, ``DataType.T2w``, ``DataType.BOLD``, \
         ``DataType.VBM_GM``, ``DataType.VBM_WM``, ``DataType.VBM_CSF``, \
         ``DataType.FALFF``, ``DataType.GCOR``, ``DataType.LCOR``} or \
         list of them or None, optional
        The data type(s) to apply the marker on.
        If None, will work on all available data.
        Check :enum:`.DataType` for valid values (default None).
    masks : str, dict, list of them or None, optional
        The specification of the masks to apply to regions before extracting
        signals. Check :ref:`Using Masks <using_masks>` for more details.
        If None, will not apply any mask (default None).
    name : str or None, optional
        The name of the marker.
        If None, will use the class name (default None).

    Raises
    ------
    ValueError
        If ``time_method`` is specified for non-BOLD data or if
        ``time_method_params`` is not None when ``time_method`` is None.

    """

    _DEPENDENCIES: ClassVar[Dependencies] = {"nilearn", "numpy"}

    _MARKER_INOUT_MAPPINGS: ClassVar[MarkerInOutMappings] = {
        DataType.T1w: {
            "aggregation": StorageType.Vector,
        },
        DataType.T2w: {
            "aggregation": StorageType.Vector,
        },
        DataType.BOLD: {
            "aggregation": StorageType.Timeseries,
        },
        DataType.VBM_GM: {
            "aggregation": StorageType.Vector,
        },
        DataType.VBM_WM: {
            "aggregation": StorageType.Vector,
        },
        DataType.VBM_CSF: {
            "aggregation": StorageType.Vector,
        },
        DataType.FALFF: {
            "aggregation": StorageType.Vector,
        },
        DataType.GCOR: {
            "aggregation": StorageType.Vector,
        },
        DataType.LCOR: {
            "aggregation": StorageType.Vector,
        },
    }

    maps: str
    time_method: str | None = None
    time_method_params: dict[str, Any] | None = None
    masks: Annotated[
        dict | str | list[dict | str] | None,
        BeforeValidator(ensure_list_or_none),
    ] = None
    on: Annotated[
        _on | list[_on] | None, BeforeValidator(ensure_list_or_none)
    ] = None

    def validate_marker_params(self) -> None:
        """Run extra logical validation for marker."""
        # self.on is set already
        if "BOLD" not in self.on and self.time_method is not None:
            raise_error(
                "`time_method` can only be used with BOLD data. "
                "Please remove `time_method` parameter."
            )
        if self.time_method is None and self.time_method_params is not None:
            raise_error(
                "`time_method_params` can only be used with `time_method`. "
                "Please remove `time_method_params` parameter."
            )

    def compute(
        self, input: dict[str, Any], extra_input: dict | None = None
    ) -> dict:
        """Compute.

        Parameters
        ----------
        input : dict
            A single input from the pipeline data object in which to compute
            the marker.
        extra_input : dict, optional
            The other fields in the pipeline data object. Useful for accessing
            other data kind that needs to be used in the computation. For
            example, the functional connectivity markers can make use of the
            confounds if available (default None).

        Returns
        -------
        dict
            The computed result as dictionary. This will be either returned
            to the user or stored in the storage by calling the store method
            with this as a parameter. The dictionary has the following keys:

            * ``aggregation`` : dictionary with the following keys:

                - ``data`` : ROI values as ``numpy.ndarray``
                - ``col_names`` : ROI labels as list of str

        Warns
        -----
        RuntimeWarning
            If time aggregation is required but only time point is available.

        """
        t_input_img = input["data"]
        logger.debug("Maps aggregation")

        # Get maps tailored to target image
        maps_img, labels = get_data(
            kind="maps",
            names=self.maps,
            target_data=input,
            extra_input=extra_input,
        )

        # Load mask
        mask_img = None
        if self.masks is not None:
            logger.debug(f"Masking with {self.masks}")
            # Get tailored mask
            mask_img = get_data(
                kind="mask",
                names=self.masks,
                target_data=input,
                extra_input=extra_input,
            )

        # Initialize masker; the maps (and mask) are already tailored to the
        # input image, so no resampling is needed
        logger.debug("Masking")
        masker = NiftiMapsMasker(
            maps_img=maps_img,
            mask_img=mask_img,
            resampling_target=None,
            standardize=None,
            # Not used, and computing their data at fit time reads the data
            reports=False,
        )
        # Mask the input data and extract data
        # nilearn maskers return 1D arrays for 3D images, keep 2D
        data = np.atleast_2d(masker.fit_transform(t_input_img))

        # Apply time dimension aggregation if required
        if self.time_method is not None:
            if data.shape[0] > 1:
                logger.debug("Aggregating time dimension")
                time_agg_func = get_aggfunc_by_name(
                    self.time_method, func_params=self.time_method_params
                )
                # Keep the time dimension, as the data is stored as timeseries
                data = np.atleast_2d(time_agg_func(data, axis=0))
            else:
                warn_with_log(
                    "No time dimension to aggregate as only one time point is "
                    "available."
                )
        # Format the output
        return {
            "aggregation": {
                "data": data,
                "col_names": labels,
            },
        }
