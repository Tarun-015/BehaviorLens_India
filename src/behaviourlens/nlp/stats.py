"""Weighted proportions with cluster-robust standard errors.

Reddit comments come in bunches from the same thread, and comments in one thread are not
independent opinions. Treating them as independent makes intervals far too narrow, so every
share is computed with a linearised (sandwich) variance that clusters rows by thread; a Play
review is its own cluster. Sample weights (n_seen / n_kept) make each month count by its real
volume.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def wprop(df: pd.DataFrame, keys: list[str], y: str, w: str = "w", cluster: str = "cluster") -> pd.DataFrame:
    """Per group of `keys`: weighted share of y (bool), cluster-robust 95% CI, n and n_clusters."""
    d = df[keys + [y, w, cluster]].copy()
    d["wy"] = d[w] * d[y].astype(float)
    g = d.groupby(keys, observed=True)
    tot = g.agg(W=(w, "sum"), WY=("wy", "sum"), n=(y, "size"), n_clusters=(cluster, "nunique")).reset_index()
    tot["p"] = tot.WY / tot.W
    c = d.groupby(keys + [cluster], observed=True).agg(cw=(w, "sum"), cwy=("wy", "sum")).reset_index()
    c = c.merge(tot[keys + ["p"]], on=keys)
    c["u2"] = (c.cwy - c.p * c.cw) ** 2
    v = c.groupby(keys, observed=True).u2.sum().rename("U").reset_index()
    tot = tot.merge(v, on=keys)
    C = tot.n_clusters.astype(float)
    tot["se"] = np.sqrt(tot.U / tot.W ** 2 * np.where(C > 1, C / np.maximum(C - 1, 1), np.nan))
    tot["ci_low"] = (tot.p - 1.96 * tot.se).clip(0, 1)
    tot["ci_high"] = (tot.p + 1.96 * tot.se).clip(0, 1)
    return tot[keys + ["n", "n_clusters", "p", "se", "ci_low", "ci_high"]]
