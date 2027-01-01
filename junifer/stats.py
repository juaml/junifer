"""Statistical functions and helpers."""

# Authors: Federico Raimondo <f.raimondo@fz-juelich.de>
#          Synchon Mandal <s.mandal@fz-juelich.de>
# License: AGPL

from collections.abc import Callable
from enum import StrEnum
from typing import Any

import numpy as np
import structlog
from pydantic import validate_call
from scipy.stats import mode, trim_mean
from scipy.stats.mstats import winsorize

from .utils import raise_error


__all__ = [
    "AggFunc",
    "count",
    "get_aggfunc_by_name",
    "select",
    "winsorized_mean",
]

_log = structlog.get_logger("junifer")
logger = _log.bind(pkg="stats")


class AggFunc(StrEnum):
    """Accepted aggregation function names.

    * ``mean`` -> :func:`numpy.mean`
    * ``winsorized_mean`` -> :func:`scipy.stats.mstats.winsorize`
    * ``trim_mean`` -> :func:`scipy.stats.trim_mean`
    * ``mode`` -> :func:`scipy.stats.mode`
    * ``std`` -> :func:`numpy.std`
    * ``count`` -> :func:`.count`
    * ``select`` -> :func:`.select`

    """

    Mean = "mean"
    WinsorizedMean = "winsorized_mean"
    TrimMean = "trim_mean"
    Mode = "mode"
    Std = "std"
    Count = "count"
    Select = "select"


@validate_call
def get_aggfunc_by_name(
    name: AggFunc, func_params: dict[str, Any] | None = None
) -> Callable:
    """Get an aggregation function by its name.

    Parameters
    ----------
    name : :enum:`.AggFunc`
        Aggregation function name.
    func_params : dict, optional
        Parameters to pass to the function.
        E.g. for ``winsorized_mean``: ``func_params = {'limits': [0.1, 0.1]}``
        (default None).

    Returns
    -------
    function
        Respective function with ``func_params`` parameter set.

    """
    from functools import partial  # local import to avoid sphinx error

    if func_params is None:
        func_params = {}
    # apply functions
    if name == "winsorized_mean":
        # check validity of func_params
        limits = func_params.get("limits")
        if limits is None or not isinstance(limits, list):
            raise_error(
                "func_params must contain a list of limits for "
                "winsorized_mean",
                ValueError,
            )
        if len(limits) != 2:
            raise_error(
                "func_params must contain a list of two limits for "
                "winsorized_mean",
                ValueError,
            )
        if any((lim < 0.0 or lim > 1) for lim in limits):
            raise_error(
                "Limits for the winsorized mean must be between 0 and 1."
            )
        logger.info(f"Limits for winsorized mean are set to {limits}.")
        # partially interpret func_params
        func = partial(winsorized_mean, **func_params)
    elif name == "mean":
        func = np.mean
    elif name == "std":
        func = np.std
    elif name == "trim_mean":
        func = partial(trim_mean, **func_params)
    elif name == "count":
        func = count
    elif name == "select":
        pick = func_params.get("pick", None)
        drop = func_params.get("drop", None)
        if pick is None and drop is None:
            raise_error("Either pick or drop must be specified.")
        elif pick is not None and drop is not None:
            raise_error("Either pick or drop must be specified, not both.")
        func = partial(select, **func_params)
    elif name == "mode":
        func = partial(_mode, **func_params)

    return func


def _mode(data: np.ndarray, axis: int = 0, **mode_params) -> np.ndarray:
    """Compute the mode along the given axis, without the counts.

    Parameters
    ----------
    data : numpy.ndarray
        Data to compute the mode on.
    axis : int, optional
        The axis to compute the mode on (default 0).
    **mode_params : dict
        Dictionary containing the keyword arguments for
        :func:`scipy.stats.mode`.

    Returns
    -------
    numpy.ndarray
        The modal value(s) of the data.

    """
    return mode(data, axis=axis, **mode_params).mode


def count(data: np.ndarray, axis: int = 0) -> np.ndarray:
    """Count the number elements along the given axis.

    Parameters
    ----------
    data : numpy.ndarray
        Data to count elements on.
    axis : int, optional
        The axis to count elements on (default 0).

    Returns
    -------
    numpy.ndarray
        Number of elements along the given axis.

    """
    ax_size = data.shape[axis]
    if axis < 0:
        axis = data.ndim + axis
    # keep the shape on the other axes
    out = np.ones([x for i, x in enumerate(data.shape) if i != axis]) * ax_size
    return out


def winsorized_mean(
    data: np.ndarray, axis: int | None = None, **win_params
) -> np.ndarray:
    """Compute a winsorized mean by chaining winsorization and mean.

    Parameters
    ----------
    data : numpy.ndarray
        Data to calculate winsorized mean on.
    axis : int, optional
        The axis to calculate winsorized mean on (default None).
    **win_params : dict
        Dictionary containing the keyword arguments for the winsorize function.
        E.g., ``{'limits': [0.1, 0.1]}``.

    Returns
    -------
    numpy.ndarray
        Winsorized mean of the inputted data with the winsorize settings
        applied as specified in ``win_params``.

    See Also
    --------
    scipy.stats.mstats.winsorize :
        The winsorize function used in this function.

    """
    win_dat = winsorize(data, axis=axis, **win_params)
    win_mean = win_dat.mean(axis=axis)

    return win_mean


def select(
    data: np.ndarray,
    axis: int = 0,
    pick: list[int] | None = None,
    drop: list[int] | None = None,
) -> np.ndarray:
    """Select a subset of the data.

    Parameters
    ----------
    data : numpy.ndarray
        Data to select a subset from.
    axis : int, optional
        The axis to select a subset from (default 0).
    pick : list of int, optional
        List of indices to select (default None).
    drop : list of int, optional
        List of indices to drop (default None).

    Returns
    -------
    numpy.ndarray
        Subset of the inputted data with the select settings
        applied as specified in ``select_params``.

    Raises
    ------
    ValueError
        If both ``pick`` and ``drop`` are None or
        if both ``pick`` and ``drop`` are not None.

    """

    if pick is None and drop is None:
        raise_error("Either pick or drop must be specified.")
    elif pick is not None and drop is not None:
        raise_error("Either pick or drop must be specified, not both.")
    elif drop is not None:
        pick = [i for i in range(data.shape[axis]) if i not in drop]
    if not isinstance(pick, np.ndarray):
        pick = np.array(pick)  # type: ignore
    out = data.take(pick, axis=axis)  # type: ignore
    return out
