"""Array conversion helpers for retrieval model outputs."""

from typing import cast

import numpy as np
from numpy.typing import NDArray

from narraitor.retrieval.errors import RetrievalError

VECTOR_NDIM = 1
MATRIX_NDIM = 2


def float_vector(value: object, *, label: str, length: int) -> list[float]:
    """Convert a model output to a finite one-dimensional float vector."""
    array = _float_array(value, label=label)
    if array.ndim != VECTOR_NDIM:
        raise RetrievalError(f"{label} must be one-dimensional.")
    if array.shape[0] != length:
        raise RetrievalError(f"{label} has length {array.shape[0]}, expected {length}.")
    _require_finite(array, label=label)
    return cast(list[float], array.astype(float, copy=False).tolist())


def float_matrix(
    value: object,
    *,
    label: str,
    rows: int,
    width: int,
) -> list[list[float]]:
    """Convert a model output to a finite two-dimensional float matrix."""
    array = _float_array(value, label=label)
    if array.ndim != MATRIX_NDIM:
        raise RetrievalError(f"{label} must be two-dimensional.")
    if array.shape != (rows, width):
        actual_rows, actual_width = array.shape
        raise RetrievalError(
            f"{label} has shape {actual_rows}x{actual_width}, expected {rows}x{width}."
        )
    _require_finite(array, label=label)
    return cast(list[list[float]], array.astype(float, copy=False).tolist())


def probability_vector(value: object, *, label: str, count: int) -> list[float]:
    """Convert reranker output to finite probabilities."""
    scores = float_vector(value, label=label, length=count)
    if not all(0.0 <= score <= 1.0 for score in scores):
        raise RetrievalError(f"{label} must contain values from 0.0 to 1.0.")
    return scores


def _float_array(value: object, *, label: str) -> NDArray[np.float64]:
    try:
        return np.asarray(value, dtype=float)
    except (TypeError, ValueError) as exc:
        raise RetrievalError(f"{label} must contain numeric values.") from exc


def _require_finite(array: NDArray[np.float64], *, label: str) -> None:
    if not bool(np.isfinite(array).all()):
        raise RetrievalError(f"{label} contains non-finite values.")
