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
