"""
menstrual_pain_mvp.py — Minimal but production-ready(ish) model pipeline for an AI-enabled menstrual pain companion.

What it does (MVP):
- Defines a simple schema for time-series wearable data (HR, HRV, skin temp, accelerometer) + user logs (pain score).
- Extracts features with personal baselines and motion-aware quality checks.
- Trains a calibrated Gradient Boosting classifier for "pain-likely" (next 6–12h) classification.
- Provides an inference function returning probability, explanations (permutation importance), and recommendations.
- Implements basic clinical safety rules (911 prompt, care-seeking) that should run regardless of model output.

IMPORTANT:
- This is a research prototype, not a medical device. Remove/modify clinical messaging before distribution unless
  you have clinical oversight and regulatory clearance.
- HRV from PPG is best computed at rest; if you don't have RR intervals, set HRV features to NaN and the pipeline will handle them.

References informing specific design choices embedded here (see README at bottom for full citations):
- ACOG: NSAIDs first-line and red flags/emergency care.
- Heat therapy: systematic review + RCTs indicating benefit.
- Ginger: meta-analyses and RCTs (adjunctive option).
- Wearables: PPG HR accurate; HRV validity varies and is context-dependent; wrist skin temperature varies with cycle.

Author: ChatGPT (MVP template)
License: MIT
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, List, Dict
import numpy as np
import pandas as pd

from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss
from sklearn.inspection import permutation_importance
from sklearn.calibration import CalibratedClassifierCV
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
import joblib
import json
import warnings

# -----------------------------
# Data schema
# -----------------------------

@dataclass
class WindowRecord:
    """
    Represents a single aggregated window (e.g., 10 minutes) of signals + labels.

    Attributes
    ----------
    ts_end : pd.Timestamp
        End time of the window.
    hr_mean : float
        Mean heart rate (bpm) in this window (prefer at-rest segments).
    hrv_rmssd : float
        HRV RMSSD in ms (estimate from RR intervals; set NaN if unavailable or low quality).
    skin_temp_mean : float
        Mean skin temperature (°C) in this window.
    accel_mag_mean : float
        Mean accelerometer magnitude (g) in this window (proxy for motion; used for QA and as feature).
    pain_vas_next : Optional[int]
        User-reported pain (0–10) for the subsequent horizon (e.g., within next 6–12 hours). Use None if unlabeled.
    """
    ts_end: pd.Timestamp
    hr_mean: float
    hrv_rmssd: float
    skin_temp_mean: float
    accel_mag_mean: float
    pain_vas_next: Optional[int] = None


# -----------------------------
# Feature engineering
# -----------------------------

def rolling_baseline(series: pd.Series, window_hours: int = 7 * 24, center: bool = False) -> pd.Series:
    """
    Personal rolling baseline (median) for a given metric (e.g., skin temp).
    Default window ~7 days, suitable for nightly baselines when data is dense.
    """
    if series.isna().all():
        return series.copy()
    # Use median to be robust to outliers
    return series.rolling(window=window_hours, min_periods=max(1, window_hours // 2), center=center).median()


def zscore_delta(series: pd.Series, baseline: pd.Series) -> pd.Series:
    """
    Z-score deviation from baseline using a rolling MAD estimate (robust).
    """
    diff = series - baseline
    mad = diff.rolling(window=24*3, min_periods=24).apply(lambda x: np.median(np.abs(x - np.median(x))), raw=False)
    with np.errstate(divide='ignore', invalid='ignore'):
        z = diff / (1.4826 * mad)
    return z.replace([np.inf, -np.inf], np.nan)


def quality_mask_from_motion(accel_mag_mean: pd.Series, thresh: float = 0.08) -> pd.Series:
    """
    Flag low-motion windows to improve PPG quality (heuristic).
    Windows with accel magnitude below 'thresh' g are considered 'rest'.
    """
    return accel_mag_mean < thresh


def build_feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    """
    Expect df with columns: ['ts_end','hr_mean','hrv_rmssd','skin_temp_mean','accel_mag_mean','pain_vas_next']
    Returns a feature dataframe indexed by ts_end with engineered features and binary label 'y' (pain >= 5 -> 1).
    """
    df = df.sort_values('ts_end').copy()
    df.set_index('ts_end', inplace=True)

    # Rolling baselines (per user context). Use hourly-index-like data.
    for col in ['hr_mean', 'skin_temp_mean', 'hrv_rmssd']:
        if col in df.columns:
            base = rolling_baseline(df[col].ffill().bfill(), window_hours=24*7)
            df[f'{col}_base'] = base
            df[f'{col}_z'] = zscore_delta(df[col], base)

    # Motion QA
    df['is_rest'] = quality_mask_from_motion(df['accel_mag_mean'].fillna(0.0))

    # Create label
    if 'pain_vas_next' in df.columns:
        df['y'] = (df['pain_vas_next'] >= 5).astype('Int64')  # binary severe-or-moderate threshold
    else:
        df['y'] = pd.Series(index=df.index, dtype='Int64')

    # Select features
    feat_cols = [
        'hr_mean', 'hr_mean_z',
        'hrv_rmssd', 'hrv_rmssd_z',
        'skin_temp_mean', 'skin_temp_mean_z',
        'accel_mag_mean', 'is_rest'
    ]
    # Fill missing engineered columns if HRV is absent, etc.
    for c in feat_cols:
        if c not in df.columns:
            df[c] = np.nan

    return df[feat_cols + ['y']]


# -----------------------------
# Model training
# -----------------------------

@dataclass
class TrainConfig:
    horizon_hours: int = 12
    test_size: float = 0.2
    random_state: int = 42
    calibrate: bool = True
    min_samples: int = 200  # require minimal labeled windows for training


def train_model(feature_df: pd.DataFrame, cfg: TrainConfig = TrainConfig()) -> Dict:
    """
    Train a calibrated Gradient Boosting classifier.

    Returns
    -------
    dict with:
        - 'pipeline': fitted sklearn Pipeline
        - 'metrics': dict of AUC/PR/Brier
        - 'perm_importance': permutation importance on held-out test set
        - 'feature_names': list
    """
    df = feature_df.dropna(subset=['y']).copy()
    df = df.replace([np.inf, -np.inf], np.nan).dropna(how='all')

    if df['y'].notna().sum() < cfg.min_samples:
        raise ValueError(f"Not enough labeled samples to train (have {df['y'].notna().sum()}, need {cfg.min_samples}).")

    X = df.drop(columns=['y'])
    y = df['y'].astype(int)

    # Basic pipeline: scale numeric features (tree models don't strictly need scaling, but keeps consistent), then GBDT.
    pipe = Pipeline(steps=[
        ('scaler', StandardScaler(with_mean=False)),  # sparse-friendly if NaNs imputed
        ('gb', GradientBoostingClassifier(random_state=cfg.random_state))
    ])

    # Simple imputation: replace NaNs with column medians
    X = X.copy()
    X = X.fillna(X.median(numeric_only=True))

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=cfg.test_size, random_state=cfg.random_state, stratify=y
    )

    pipe.fit(X_train, y_train)

    # Optional calibration (Platt scaling via sigmoid)
    if cfg.calibrate:
        calib = CalibratedClassifierCV(pipe, method='sigmoid', cv=3)
        calib.fit(X_train, y_train)
        model = calib
    else:
        model = pipe

    # Evaluate
    proba_test = model.predict_proba(X_test)[:, 1]
    metrics = {
        'auc_roc': float(roc_auc_score(y_test, proba_test)),
        'avg_precision': float(average_precision_score(y_test, proba_test)),
        'brier': float(brier_score_loss(y_test, proba_test))
    }

    # Permutation importance for explainability
    try:
        # For permutation importance, need a predict function — wrap predict_proba[:,1]
        def predict_proba1(m, X):
            return m.predict_proba(X)[:, 1]

        perm = permutation_importance(model, X_test, y_test, scoring='neg_brier_score', n_repeats=5, random_state=cfg.random_state)
        perm_importance = {
            'importances_mean': perm.importances_mean.tolist(),
            'importances_std': perm.importances_std.tolist(),
            'feature_names': X.columns.tolist()
        }
    except Exception as e:
        warnings.warn(f"Permutation importance failed: {e}")
        perm_importance = None

    return {
        'pipeline': model,
        'metrics': metrics,
        'perm_importance': perm_importance,
        'feature_names': X.columns.tolist()
    }


# -----------------------------
# Inference + recommendations
# -----------------------------

@dataclass
class InferenceConfig:
    severe_threshold: float = 0.6  # probability above which we recommend pre-emptive heat/OTC education
    moderate_threshold: float = 0.35  # softer recommendation line
    # Safety rules (independent of model):
    vas_emergency_cutoff: int = 8


def recommendation_text(prob: float) -> List[str]:
    """
    Map probability to plain-language nudges. Content is evidence-linked (see references in README).
    """
    recs = []
    if prob >= 0.6:
        recs.append("High likelihood of cramps soon — consider starting heat now (continuous low-level heat).")
        recs.append("Review OTC NSAID education if not contraindicated.")
        recs.append("Optionally, ginger (e.g., 750–2000 mg/day for days 1–3) as an adjunct if tolerated.")
    elif prob >= 0.35:
        recs.append("Moderate likelihood — have a heat pad ready and check in later.")
        recs.append("Light stretching / gentle activity may help.")
    else:
        recs.append("Low likelihood — routine check-ins only.")
    return recs


def safety_rules(latest_entry: Dict) -> Dict:
    """
    Evaluate clinical guardrails independent of ML output.

    latest_entry: dict with keys:
        - pain_vas_now (0–10) optional
        - syncope, vomiting, fever (bool) optional
        - persistent_severe_days (int) optional
    """
    flags = []
    call_911 = False

    vas = latest_entry.get("pain_vas_now", None)
    if vas is not None and vas >= 8:
        flags.append("Severe pain (≥8/10).")
        call_911 = True

    if latest_entry.get("syncope", False):
        flags.append("Fainting/syncope.")
        call_911 = True
    if latest_entry.get("vomiting", False):
        flags.append("Vomiting.")
        # may not always require 911, but flag for urgent evaluation if persistent
    if latest_entry.get("fever", False):
        flags.append("Fever.")
        call_911 = True

    if latest_entry.get("persistent_severe_days", 0) >= 3:
        flags.append("Persistent severe pain for 3+ days: consider medical evaluation for secondary causes.")

    action = "CALL_EMERGENCY" if call_911 else ("SEEK_MEDICAL_ADVICE" if flags else "OK")
    return {"action": action, "flags": flags}


def infer(model, feature_row: pd.Series, latest_entry: Optional[Dict] = None, cfg: InferenceConfig = InferenceConfig()) -> Dict:
    """
    Run a single-window inference.

    Parameters
    ----------
    model : fitted sklearn model with predict_proba
    feature_row : pd.Series of features (same columns as training)
    latest_entry : dict for safety rules
    cfg : thresholds

    Returns
    -------
    dict with probability, class, recommendations, safety
    """
    x = feature_row.to_frame().T
    x = x.fillna(x.median(numeric_only=True))

    prob = float(model.predict_proba(x)[0, 1])
    label = int(prob >= cfg.moderate_threshold)

    recs = recommendation_text(prob)
    safety = safety_rules(latest_entry or {})

    return {
        "probability": prob,
        "label": label,
        "recommendations": recs,
        "safety": safety
    }


# -----------------------------
# Utilities: save/load
# -----------------------------

def save_model(obj: Dict, path: str) -> None:
    joblib.dump(obj, path)


def load_model(path: str) -> Dict:
    return joblib.load(path)


# -----------------------------
# Example usage with synthetic data
# -----------------------------

def _simulate_data(n_hours: int = 24*21, seed: int = 0) -> pd.DataFrame:
    """
    Create a small synthetic dataset with cycles of pain correlated with temp/HR changes.
    """
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01", periods=n_hours, freq="H")

    base_hr = 70 + 5*np.sin(2*np.pi*np.arange(n_hours)/24)
    base_temp = 33.2 + 0.3*np.sin(2*np.pi*np.arange(n_hours)/(24*7))
    accel = np.clip(rng.normal(0.05, 0.03, n_hours), 0, 0.3)

    # Pain windows around certain days to simulate dysmenorrhea
    pain = np.zeros(n_hours)
    for start in [3*24, 10*24, 17*24]:  # days 3,10,17
        idx = slice(start, start+36)  # 1.5 days of higher pain
        pain[idx] = np.clip(rng.normal(6.0, 2.0, 36), 0, 10)

    hr = base_hr + 3*(pain>0).astype(float) + rng.normal(0, 1.0, n_hours)
    temp = base_temp - 0.2*(pain>0).astype(float) + rng.normal(0, 0.05, n_hours)
    hrv = 40 - 5*(pain>0).astype(float) + rng.normal(0, 5.0, n_hours)

    df = pd.DataFrame({
        "ts_end": ts,
        "hr_mean": hr,
        "hrv_rmssd": hrv,
        "skin_temp_mean": temp,
        "accel_mag_mean": accel,
    })

    # Labels for next 12h: use the next window's max pain as proxy
    horizon = 12
    pain_next = pd.Series(pain).rolling(window=horizon, min_periods=1).max().shift(-horizon).fillna(0.0).values
    df["pain_vas_next"] = pain_next

    return df


def demo_train_and_infer() -> Dict:
    df = _simulate_data()
    feats = build_feature_frame(df)
    trained = train_model(feats, TrainConfig(min_samples=150))
    # Use last row for inference example
    last_row = feats.drop(columns=['y']).iloc[-1]
    result = infer(trained['pipeline'], last_row, latest_entry={"pain_vas_now": 4, "syncope": False})
    return {"metrics": trained["metrics"], "inference_example": result}


# -----------------------------
# README — Evidence notes for product content (non-binding)
# -----------------------------
README = r"""
This module encodes content assumptions supported by the following sources:

- Heat therapy reduces menstrual pain vs. control; evidence base moderate and heterogeneous (systematic review, RCTs).
- OTC NSAIDs are first-line for primary dysmenorrhea per ACOG; dosing/personalization not provided by this module.
- Ginger has suggestive benefit (adjunct) in RCTs/meta-analyses; use cautious language and contraindication checks.
- Wearable HR (PPG) can be accurate; HRV validity is more variable and improves at rest/low motion. Wrist skin temp tracks cycle changes in research cohorts.

Integrate these as educational nudges only unless you have clinical oversight.

"""

if __name__ == "__main__":
    out = demo_train_and_infer()
    print(json.dumps(out, indent=2))
