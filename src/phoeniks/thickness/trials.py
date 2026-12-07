"""Recording what a thickness search tried."""

import numpy as np


def recorded(objective, trials: list):
    """objective, appending (d, cost) to trials on every call, so the result can show the
    path the optimizer took."""
    def wrapped(x):
        cost = objective(x)
        trials.append((float(np.ravel(x)[0]), float(cost)))
        return cost
    return wrapped


# The cost of a trial that could not be computed. COBYLA does not handle inf well, so
# qs_scheller returns this large finite number, the other searches return inf.
FAILED_COST = 1e10


def computed(result) -> bool:
    """Whether a search ended on a thickness whose cost could be computed. Where every trial
    fails the cost is flat, and the optimizer stops after its first step and reports success
    there, on a thickness that was never assessed."""
    return bool(result.success) and np.isfinite(result.fun) and result.fun < FAILED_COST


def failure(result, trials: list) -> str:
    """Why a search returned no thickness, for a result that was not computed. Told from the
    recorded trials: the optimizer's own success flag for a cost that never could be computed
    differs between scipy versions (COBYLA before and after scipy 1.16)."""
    if not any(np.isfinite(cost) and cost < FAILED_COST for _, cost in trials):
        return "no trial could be computed"
    return "optimizer did not converge"


def at_wall(d: float, d_min: float, d_max: float) -> bool:
    """Whether a search ended on a wall of the range it searched, within half a percent of that
    range. The minimum then lies beyond the wall, or there is none."""
    margin = 0.005 * (d_max - d_min)
    return d <= d_min + margin or d >= d_max - margin


def edge(d: float) -> str:
    """Why a search that ended on the edge of its range returned no thickness."""
    return f"ended at the edge of its range, {d * 1e3:.4f} mm"
