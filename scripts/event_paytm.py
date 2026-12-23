"""Phase 2, step 9c: event study - RBI action on Paytm Payments Bank (31 Jan 2024), on Reddit.

Question: after the RBI barred Paytm Payments Bank from taking new deposits (order of
31 Jan 2024), did Reddit talk about Paytm more, more negatively, or about different things,
relative to PhonePe and Google Pay?
Windows: pre = Aug 2023 - Jan 2024, post = Feb - Jul 2024 (six months each).
  volume        Reddit posts naming the brand per month (Phase 1's full counts, n_seen,
                not the sample)
  neg_share     share of posts+comments the sentiment model calls negative
  aspect shares payment, account_kyc, refund; plus an "RBI topic" pattern
  DiD           (Paytm post - pre) - (PhonePe+GPay post - pre), thread-level cluster bootstrap

Caveats stated in the output: city subreddits only (Delhi, Bangalore, Mumbai), ~20-40 Paytm
posts a month, so power is low; PhonePe and GPay are not a clean control (users moved to them
after the order); sentiment comes from a model trained on Play Store star ratings.

Run:  uv run python scripts/event_paytm.py
Writes data/results/event_paytm_monthly.csv, event_paytm_summary.csv
(the figure is drawn by scripts/make_report_figures.py)
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from behaviourlens.nlp.stats import wprop  # noqa: E402

BRANDS = ("paytm", "phonepe", "gpay_in")
PRE = ("2023-08", "2024-01")
POST = ("2024-02", "2024-07")
RBI = r"(?i)\brbi\b|payments? bank|\bppbl\b|fastag|\bbann?ed\b|\bban\b|shut ?down|deposit"
B = 2000  # bootstrap draws
SEED = 42


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    comb, res = (ROOT / "data/combined").as_posix(), (ROOT / "data/results").as_posix()
    inb = ", ".join(f"'{b}'" for b in BRANDS)
    d = duckdb.sql(f"""
        select r.mention_id, r.brand_id, r.month, coalesce(r.sample_weight, 1.0) as w,
               regexp_extract(r.url, '/comments/([a-z0-9]+)/', 1) as cluster,
               r.parent_id is null as is_post,
               coalesce(r.title, '') || '. ' || coalesce(r.text, '') as text,
               s.label, a.asp_payment, a.asp_account_kyc, a.asp_refund
        from '{comb}/reddit.parquet' r
        join '{res}/sentiment_scores.parquet' s using (mention_id)
        join '{res}/aspects.parquet' a using (mention_id)
        where r.brand_id in ({inb}) and r.month between '{PRE[0]}' and '{POST[1]}'
    """).df()
    vol = duckdb.sql(f"""
        select brand_id, month, sum(n_seen) as posts from '{comb}/monthly_counts.parquet'
        where source = 'reddit' and brand_id in ({inb}) and month between '{PRE[0]}' and '{POST[1]}'
        group by 1, 2 order by 1, 2
    """).df()
    d["period"] = np.where(d.month <= PRE[1], "pre", "post")
    d["group"] = np.where(d.brand_id == "paytm", "paytm", "control")
    d["neg"] = d.label == "negative"
    d["rbi"] = d.text.str.contains(RBI)
    return d, vol


def share(g: pd.DataFrame, y: str) -> float:
    return float(np.average(g[y], weights=g.w)) if len(g) else np.nan


def boot(d: pd.DataFrame, y: str, rng) -> dict:
    """Point estimates and thread-cluster bootstrap CIs for Paytm pre->post change and DiD."""
    cells = {(gr, pe): d[(d.group == gr) & (d.period == pe)] for gr in ("paytm", "control") for pe in ("pre", "post")}
    est = {k: share(v, y) for k, v in cells.items()}
    by_c = {k: [g for _, g in v.groupby("cluster")] for k, v in cells.items()}
    draws = []
    for _ in range(B):
        e = {}
        for k, groups in by_c.items():
            pick = rng.integers(0, len(groups), len(groups))
            s = pd.concat([groups[i] for i in pick])
            e[k] = share(s, y)
        draws.append(((e["paytm", "post"] - e["paytm", "pre"]),
                      (e["paytm", "post"] - e["paytm", "pre"]) - (e["control", "post"] - e["control", "pre"])))
    dr = np.array(draws)
    ch = est["paytm", "post"] - est["paytm", "pre"]
    did = ch - (est["control", "post"] - est["control", "pre"])
    return dict(metric=y, paytm_pre=est["paytm", "pre"], paytm_post=est["paytm", "post"],
                control_pre=est["control", "pre"], control_post=est["control", "post"],
                paytm_change=ch, change_ci_low=np.nanpercentile(dr[:, 0], 2.5), change_ci_high=np.nanpercentile(dr[:, 0], 97.5),
                did=did, did_ci_low=np.nanpercentile(dr[:, 1], 2.5), did_ci_high=np.nanpercentile(dr[:, 1], 97.5),
                threads_paytm_pre=len(by_c["paytm", "pre"]), threads_paytm_post=len(by_c["paytm", "post"]))


def main() -> None:
    d, vol = load()
    rng = np.random.default_rng(SEED)
    print("rows:", d.groupby(["brand_id", "period"]).size().unstack().to_dict(),
          "| threads:", d.groupby(["brand_id", "period"]).cluster.nunique().unstack().to_dict())

    monthly = wprop(d.assign(series=np.where(d.group == "paytm", "paytm", "phonepe+gpay")),
                    ["series", "month"], "neg").merge(
        vol.assign(series=np.where(vol.brand_id == "paytm", "paytm", "phonepe+gpay"))
           .groupby(["series", "month"], as_index=False).posts.sum(), on=["series", "month"], how="left")
    pay = wprop(d.assign(series=np.where(d.group == "paytm", "paytm", "phonepe+gpay")),
                ["series", "month"], "asp_payment")[["series", "month", "p", "ci_low", "ci_high"]]
    monthly = monthly.merge(pay.rename(columns={"p": "pay_p", "ci_low": "pay_ci_low", "ci_high": "pay_ci_high"}),
                            on=["series", "month"], how="left")
    out = ROOT / "data/results"
    monthly.round(4).to_csv(out / "event_paytm_monthly.csv", index=False)

    summ = pd.DataFrame([boot(d, y, rng) for y in ("neg", "rbi", "asp_payment", "asp_account_kyc", "asp_refund")])
    vp = vol.assign(period=np.where(vol.month <= PRE[1], "pre", "post")).pivot_table(
        index="brand_id", columns="period", values="posts", aggfunc="sum")
    a, b = vp.loc["paytm", "pre"], vp.loc["paytm", "post"]
    rr, se = b / a, np.sqrt(1 / a + 1 / b)
    ctrl_pre, ctrl_post = vp.drop("paytm")["pre"].sum(), vp.drop("paytm")["post"].sum()
    rr_c = (b / a) / (ctrl_post / ctrl_pre)
    se_c = np.sqrt(1 / a + 1 / b + 1 / ctrl_pre + 1 / ctrl_post)
    vrow = dict(metric="posts_volume", paytm_pre=a, paytm_post=b, control_pre=ctrl_pre, control_post=ctrl_post,
                paytm_change=rr, change_ci_low=rr * np.exp(-1.96 * se), change_ci_high=rr * np.exp(1.96 * se),
                did=rr_c, did_ci_low=rr_c * np.exp(-1.96 * se_c), did_ci_high=rr_c * np.exp(1.96 * se_c))
    summ = pd.concat([summ, pd.DataFrame([vrow])], ignore_index=True)
    summ.round(4).to_csv(out / "event_paytm_summary.csv", index=False)
    pd.set_option("display.width", 220)
    print("(for posts_volume: change = rate ratio post/pre, did = ratio of ratios vs controls)")
    print(summ.round(3).to_string(index=False))
    print(monthly.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
