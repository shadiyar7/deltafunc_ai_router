"""Training pipeline for the Smart TDS conversion prediction model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

GEOS: tuple[str, ...] = ("US", "DE", "BR", "CA", "GB", "KZ", "PL")
DEVICES: tuple[str, ...] = ("Mobile", "Desktop", "Tablet")
TIMES_OF_DAY: tuple[str, ...] = ("Morning", "Afternoon", "Evening", "Night")
OFFERS: tuple[str, ...] = (
    "ecom_nike_sale",
    "finance_chase_cc",
    "igaming_brazil_casino",
    "nutra_latam_balm",
    "dating_tinder_ww",
)


@dataclass(frozen=True)
class ModelArtifacts:
    """Loaded RandomForest model and categorical encoders."""

    model: RandomForestClassifier
    le_geo: LabelEncoder
    le_device: LabelEncoder
    le_time: LabelEncoder
    le_offer: LabelEncoder


def _conversion_probability(geo: str, device: str, time_of_day: str, offer_id: str) -> float:
    """Deterministic domain priors creating realistic learnable conversion patterns."""
    prob = 0.06
    if offer_id == "ecom_nike_sale" and geo in {"US", "DE", "GB"}:
        prob += 0.28
    if offer_id == "finance_chase_cc" and geo == "US" and device == "Desktop":
        prob += 0.58
    if offer_id == "igaming_brazil_casino" and geo == "BR" and time_of_day in {"Evening", "Night"}:
        prob += 0.48
    if offer_id == "nutra_latam_balm" and geo in {"BR", "KZ", "PL"} and device == "Mobile":
        prob += 0.36
    if offer_id == "dating_tinder_ww" and device == "Mobile" and time_of_day == "Night":
        prob += 0.38
    if device == "Tablet":
        prob -= 0.03
    return float(min(max(prob, 0.02), 0.90))


def build_synthetic_dataset(n_samples: int = 4000, seed: int = 42) -> pd.DataFrame:
    """Generate a reproducible click-conversion dataset with realistic segment signals."""
    rng = np.random.default_rng(seed)
    geos = rng.choice(GEOS, size=n_samples)
    devices = rng.choice(DEVICES, size=n_samples, p=[0.6, 0.3, 0.1])
    times = rng.choice(TIMES_OF_DAY, size=n_samples)
    offers = rng.choice(OFFERS, size=n_samples)

    probs = np.array(
        [
            _conversion_probability(str(g), str(d), str(t), str(o))
            for g, d, t, o in zip(geos, devices, times, offers, strict=True)
        ]
    )
    converted = rng.binomial(1, probs)

    return pd.DataFrame(
        {
            "user_geo": geos,
            "device": devices,
            "time_of_day": times,
            "offer_id": offers,
            "converted": converted,
        }
    )


def train_and_save_model(
    model_dir: Path | str = "models", n_samples: int = 4000
) -> dict[str, object]:
    """Train the TDS RandomForest classifier and persist artifacts via joblib."""
    out_dir = Path(model_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = build_synthetic_dataset(n_samples=n_samples)

    le_geo = LabelEncoder()
    le_device = LabelEncoder()
    le_time = LabelEncoder()
    le_offer = LabelEncoder()

    features = pd.DataFrame(
        {
            "user_geo_enc": le_geo.fit_transform(df["user_geo"]),
            "device_enc": le_device.fit_transform(df["device"]),
            "time_enc": le_time.fit_transform(df["time_of_day"]),
            "offer_enc": le_offer.fit_transform(df["offer_id"]),
        }
    )
    target = df["converted"]

    x_train, x_test, y_train, y_test = train_test_split(
        features, target, test_size=0.2, random_state=42, stratify=target
    )

    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=12,
        min_samples_leaf=3,
        random_state=42,
        n_jobs=1,
    )
    model.fit(x_train, y_train)
    accuracy = float(accuracy_score(y_test, model.predict(x_test)))

    joblib.dump(model, out_dir / "tds_model.pkl")
    joblib.dump(le_geo, out_dir / "le_geo.pkl")
    joblib.dump(le_device, out_dir / "le_device.pkl")
    joblib.dump(le_time, out_dir / "le_time.pkl")
    joblib.dump(le_offer, out_dir / "le_offer.pkl")

    return {
        "samples": n_samples,
        "accuracy": round(accuracy, 4),
        "offers": list(le_offer.classes_),
        "model_dir": str(out_dir),
    }


def load_model_artifacts(model_dir: Path | str = "models") -> ModelArtifacts:
    """Load persisted model and encoders from disk."""
    path = Path(model_dir)
    return ModelArtifacts(
        model=joblib.load(path / "tds_model.pkl"),
        le_geo=joblib.load(path / "le_geo.pkl"),
        le_device=joblib.load(path / "le_device.pkl"),
        le_time=joblib.load(path / "le_time.pkl"),
        le_offer=joblib.load(path / "le_offer.pkl"),
    )


if __name__ == "__main__":
    from services.common.config import get_settings

    metrics = train_and_save_model(get_settings().model_dir)
    print(f"Trained TDS model: {metrics}")
