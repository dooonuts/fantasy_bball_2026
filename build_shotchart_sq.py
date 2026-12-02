"""Fit a simple 5-fold out-of-fold Logistic Regression xFG%/xeFG% model on 2026-27 and 2025-26 shotchartdetail."""

from collections import defaultdict
import json
import os
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score
from sklearn.model_selection import KFold
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = os.path.dirname(os.path.abspath(__file__))
IN_27 = os.path.join(ROOT, "nba_shotchart.json")
IN_26 = os.path.join(ROOT, "nba_shotchart_2526.json")
OUT_PATH = os.path.join(ROOT, "shotchart_sq.json")


def fit_season(path, label):
    """Fit 5-fold OOF Logistic Regression on one season's shotchartdetail JSON."""
    with open(path) as f:
        d = json.load(f)
    rs = d["resultSets"][0]
    idx = {h: i for i, h in enumerate(rs["headers"])}
    rows = rs["rowSet"]

    y = np.array([int(r[idx["SHOT_MADE_FLAG"]]) for r in rows])
    is_3 = np.array([1 if "3PT" in str(r[idx["SHOT_TYPE"]]) else 0 for r in rows])
    dist = np.array([float(r[idx["SHOT_DISTANCE"]] or 0) for r in rows])
    loc_x = np.array([float(r[idx["LOC_X"]] or 0) for r in rows])
    loc_y = np.array([float(r[idx["LOC_Y"]] or 0) for r in rows])
    angle = np.arctan2(loc_x, np.maximum(loc_y, 1.0))
    sec_rem = np.array([int(r[idx["MINUTES_REMAINING"]] or 0) * 60 + int(r[idx["SECONDS_REMAINING"]] or 0) for r in rows])
    eoq3 = (sec_rem <= 3).astype(float)

    zones = np.array([[str(r[idx["SHOT_ZONE_BASIC"]])] for r in rows])
    actions = np.array([[str(r[idx["ACTION_TYPE"]])] for r in rows])
    enc_z = OneHotEncoder(handle_unknown="ignore").fit_transform(zones)
    enc_a = OneHotEncoder(handle_unknown="ignore", min_frequency=25).fit_transform(actions)
    num = StandardScaler().fit_transform(np.column_stack([dist, dist ** 2, np.abs(angle), is_3, eoq3]))
    X = hstack([enc_z, enc_a, csr_matrix(num)]).tocsr()

    oof = np.zeros(len(y))
    for tr, va in KFold(n_splits=5, shuffle=True, random_state=42).split(X):
        clf = LogisticRegression(max_iter=500, C=1.0)
        clf.fit(X[tr], y[tr])
        oof[va] = clf.predict_proba(X[va])[:, 1]

    ll = round(float(log_loss(y, oof)), 5)
    auc = round(float(roc_auc_score(y, oof)), 5)
    print(f"{label} 5-fold OOF Logistic: n={len(y)} | LogLoss={ll} | AUC={auc}")

    p_exp, p_act, p_cnt = defaultdict(float), defaultdict(float), defaultdict(int)
    p_name = {}
    for r, p_make, t3 in zip(rows, oof, is_3):
        nm = str(r[idx["PLAYER_NAME"]]).strip()
        key = nm.lower()
        p_name[key] = nm
        val = 1.5 if t3 else 1.0
        p_exp[key] += float(p_make) * val
        p_act[key] += int(r[idx["SHOT_MADE_FLAG"]]) * val
        p_cnt[key] += 1

    out = {}
    for key, cnt in p_cnt.items():
        if cnt <= 0:
            continue
        sq = round(p_exp[key] / cnt, 4)
        efg = round(p_act[key] / cnt, 4)
        out[key] = {"name": p_name[key], "fga": cnt, "sq": sq, "efg": efg, "sm": round(efg - sq, 4)}
    return out, ll, auc, len(y)


def main():
    cur, ll27, auc27, n27 = fit_season(IN_27, "2026-27")
    prev, ll26, auc26, n26 = fit_season(IN_26, "2025-26") if os.path.exists(IN_26) else ({}, None, None, 0)
    players = []
    for key, row in cur.items():
        p26 = prev.get(key)
        if p26 and p26["fga"] >= 50:
            row["sq_26"] = p26["sq"]
            row["efg_26"] = p26["efg"]
            row["sm_26"] = p26["sm"]
            row["fga_26"] = p26["fga"]
        players.append(row)
    with open(OUT_PATH, "w") as f:
        json.dump({
            "season": "2026-27", "n_shots": n27, "log_loss": ll27, "auc": auc27,
            "baseline_season": "2025-26", "n_shots_26": n26, "log_loss_26": ll26, "auc_26": auc26,
            "players": players,
        }, f, indent=2)
    print(f"Saved shotchart_sq.json ({len(players)} players)")


if __name__ == "__main__":
    main()
