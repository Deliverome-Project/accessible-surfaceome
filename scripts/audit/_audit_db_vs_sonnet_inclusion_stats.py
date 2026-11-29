"""Per-source enrichment statistics for ``audit_db_vs_sonnet_inclusion.py``."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, mannwhitneyu

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _audit_db_vs_sonnet_inclusion_features import (  # noqa: E402  # ty: ignore[import-not-found]
    BINARY_FEATURES,
    CONTINUOUS_FEATURES,
    INCLUSION_SOURCES,
)


def _cliffs_delta_continuous(in_vals: np.ndarray, out_vals: np.ndarray) -> float:
    """Cliff's delta from a Mann-Whitney U on the larger group.

    Range [-1, 1]. Positive = included > excluded; negative = included < excluded.
    Returns NaN if either group has fewer than 2 finite values.
    """
    if in_vals.size < 2 or out_vals.size < 2:
        return float("nan")
    u_stat, _ = mannwhitneyu(in_vals, out_vals, alternative="two-sided")
    return 2.0 * (u_stat / (in_vals.size * out_vals.size)) - 1.0


def _log_or_haldane(a: int, b: int, c: int, d: int) -> tuple[float, float, float]:
    """Haldane-Anscombe corrected log OR with 95% CI.

    a = in & feature_positive, b = in & feature_negative,
    c = out & feature_positive, d = out & feature_negative.
    """
    aa, bb, cc, dd = a + 0.5, b + 0.5, c + 0.5, d + 0.5
    log_or = float(np.log((aa * dd) / (bb * cc)))
    se = float(np.sqrt(1 / aa + 1 / bb + 1 / cc + 1 / dd))
    return log_or, log_or - 1.96 * se, log_or + 1.96 * se


def _binary_enrichment(
    feature: str, in_vals: pd.Series, out_vals: pd.Series
) -> dict[str, float | str]:
    in_vals = in_vals.dropna().astype(int)
    out_vals = out_vals.dropna().astype(int)
    a = int(in_vals.sum())
    b = int(in_vals.size - a)
    c = int(out_vals.sum())
    d = int(out_vals.size - c)
    if (a + b) == 0 or (c + d) == 0:
        return {
            "in_n": int(a + b),
            "out_n": int(c + d),
            "in_summary": float("nan"),
            "out_summary": float("nan"),
            "effect": float("nan"),
            "effect_kind": "prop_diff",
            "effect_ci_lo": float("nan"),
            "effect_ci_hi": float("nan"),
            "aux_effect": float("nan"),
            "aux_effect_kind": "log_or",
            "p_value": float("nan"),
        }
    p_in = a / (a + b)
    p_out = c / (c + d)
    prop_diff = p_in - p_out  # Cliff's-delta equivalent for binary; range [-1, 1].
    log_or, lo, hi = _log_or_haldane(a, b, c, d)
    _, pval = fisher_exact([[a, b], [c, d]])
    return {
        "in_n": int(a + b),
        "out_n": int(c + d),
        "in_summary": float(p_in),
        "out_summary": float(p_out),
        "effect": float(prop_diff),
        "effect_kind": "prop_diff",
        "effect_ci_lo": float("nan"),
        "effect_ci_hi": float("nan"),
        "aux_effect": float(log_or),
        "aux_effect_kind": "log_or",
        "aux_effect_ci_lo": float(lo),
        "aux_effect_ci_hi": float(hi),
        "p_value": float(pval),
    }


def _continuous_enrichment(
    feature: str, in_vals: pd.Series, out_vals: pd.Series
) -> dict[str, float | str]:
    in_arr = pd.to_numeric(in_vals, errors="coerce").dropna().to_numpy()
    out_arr = pd.to_numeric(out_vals, errors="coerce").dropna().to_numpy()
    if in_arr.size < 2 or out_arr.size < 2:
        return {
            "in_n": int(in_arr.size),
            "out_n": int(out_arr.size),
            "in_summary": float("nan"),
            "out_summary": float("nan"),
            "effect": float("nan"),
            "effect_kind": "cliffs_delta",
            "effect_ci_lo": float("nan"),
            "effect_ci_hi": float("nan"),
            "aux_effect": float("nan"),
            "aux_effect_kind": "mean_diff",
            "p_value": float("nan"),
        }
    _, pval = mannwhitneyu(in_arr, out_arr, alternative="two-sided")
    delta = _cliffs_delta_continuous(in_arr, out_arr)
    return {
        "in_n": int(in_arr.size),
        "out_n": int(out_arr.size),
        "in_summary": float(np.median(in_arr)),
        "out_summary": float(np.median(out_arr)),
        "effect": float(delta),
        "effect_kind": "cliffs_delta",
        "effect_ci_lo": float("nan"),
        "effect_ci_hi": float("nan"),
        "aux_effect": float(np.mean(in_arr) - np.mean(out_arr)),
        "aux_effect_kind": "mean_diff",
        "p_value": float(pval),
    }


def _bh_qvalue(pvals: pd.Series) -> pd.Series:
    """Benjamini-Hochberg q-values. NaN p-values stay NaN."""
    p = pvals.to_numpy(dtype=float)
    n = np.isfinite(p).sum()
    order = np.argsort(np.where(np.isfinite(p), p, np.inf))
    ranked = np.arange(1, p.size + 1)
    q = np.full_like(p, np.nan)
    if n == 0:
        return pd.Series(q, index=pvals.index)
    q_ordered = p[order] * n / ranked
    # Step-down: cumulative min from the end.
    q_ordered = np.minimum.accumulate(q_ordered[::-1])[::-1]
    q_ordered = np.minimum(q_ordered, 1.0)
    q[order] = q_ordered
    # Mask out positions where the original p was NaN.
    q = np.where(np.isfinite(p), q, np.nan)
    return pd.Series(q, index=pvals.index)


def compute_enrichment(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for source_name, source_col in INCLUSION_SOURCES:
        in_mask = df[source_col] == 1
        out_mask = ~in_mask  # complement = "rest of the v2 universe"
        for feat in BINARY_FEATURES:
            stats = _binary_enrichment(
                feat, df.loc[in_mask, feat], df.loc[out_mask, feat]
            )
            rows.append(
                {
                    "source": source_name,
                    "feature": feat,
                    "feature_type": "binary",
                    **stats,
                }
            )
        for feat in CONTINUOUS_FEATURES:
            stats = _continuous_enrichment(
                feat, df.loc[in_mask, feat], df.loc[out_mask, feat]
            )
            rows.append(
                {
                    "source": source_name,
                    "feature": feat,
                    "feature_type": "continuous",
                    **stats,
                }
            )
    out = pd.DataFrame(rows)
    out["q_value"] = _bh_qvalue(out["p_value"])
    return out


def _db_vs_sonnet_enrichment(df: pd.DataFrame) -> pd.DataFrame:
    """For each (DB source, feature) pair, compute the signed effect with
    SONNET'S INCLUDED SET as the comparator instead of the universe
    complement.

      - in  group = rows where the DB source's flag is 1 (e.g. uniprot's
                    3,015)
      - out group = rows where src_sonnet == 1 (Sonnet's 4,249)

    The two groups overlap on genes both DB and Sonnet include — that's
    expected; what we're asking is "is feature X distributed differently
    across DB's call set than Sonnet's call set?", which is a valid
    two-sample test even with overlap (Fisher's exact on the 2×2 sample
    counts, Mann-Whitney U on the continuous values).

    Sonnet itself is excluded as an "in" source — comparing Sonnet to
    Sonnet would produce a row of zeros and clutter the figure.
    """
    out_rows: list[dict] = []
    sonnet_mask = df["src_sonnet"] == 1
    for source_name, source_col in INCLUSION_SOURCES:
        if source_name == "sonnet":
            continue
        in_mask = df[source_col] == 1
        for feat in BINARY_FEATURES:
            stats = _binary_enrichment(
                feat, df.loc[in_mask, feat], df.loc[sonnet_mask, feat]
            )
            out_rows.append(
                {
                    "source": source_name,
                    "feature": feat,
                    "feature_type": "binary",
                    **stats,
                }
            )
        for feat in CONTINUOUS_FEATURES:
            stats = _continuous_enrichment(
                feat, df.loc[in_mask, feat], df.loc[sonnet_mask, feat]
            )
            out_rows.append(
                {
                    "source": source_name,
                    "feature": feat,
                    "feature_type": "continuous",
                    **stats,
                }
            )
    out = pd.DataFrame(out_rows)
    out["q_value"] = _bh_qvalue(out["p_value"])
    return out
