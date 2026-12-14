"""Frame format helpers (PyAV produces BGR24 directly for OpenCV)."""
import numpy as np


def bgr_frame_info(frame: np.ndarray) -> tuple[int, int]:
    """(width, height) of a BGR HxWx3 frame."""
    if frame is None or frame.ndim < 2:
        return (0, 0)
    return (int(frame.shape[1]), int(frame.shape[0]))


def ensure_bgr24(frame: np.ndarray) -> np.ndarray:
    """Return a contiguous uint8 HxWx3 BGR array (no-op if already one)."""
    arr = np.ascontiguousarray(frame)
    if arr.dtype != np.uint8:
        arr = arr.astype(np.uint8)
    if arr.ndim == 2:  # greyscale safety net
        arr = np.stack((arr, arr, arr), axis=2)
    return arr
