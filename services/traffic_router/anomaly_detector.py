"""Isolation Forest anomaly detection for affiliate click/conversion fraud."""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel, Field
from sklearn.ensemble import IsolationForest


class AffiliateTrafficRecord(BaseModel):
    """Aggregated traffic metrics for a single affiliate partner."""

    affiliate_id: int = Field(gt=0)
    clicks: int = Field(ge=0)
    conversions: int = Field(ge=0)


class AnomalyAlert(BaseModel):
    """Flagged affiliate traffic record with anomaly score and human-readable reason."""

    affiliate_id: int
    clicks: int
    conversions: int
    conversion_rate: float
    anomaly_score: float
    reason: str


class AnomalyDetectionResponse(BaseModel):
    """Response summarizing anomaly detection over an affiliate traffic batch."""

    evaluated_count: int
    flagged_count: int
    anomalies: list[AnomalyAlert]


class TrafficAnomalyDetector:
    """Detects abnormal click-to-conversion ratios using Isolation Forest."""

    def __init__(self, contamination: float = 0.2, random_state: int = 42) -> None:
        self._contamination = contamination
        self._random_state = random_state

    def detect(self, records: list[AffiliateTrafficRecord]) -> AnomalyDetectionResponse:
        if len(records) < 3:
            return AnomalyDetectionResponse(
                evaluated_count=len(records),
                flagged_count=0,
                anomalies=[],
            )

        rows = [
            {
                "affiliate_id": r.affiliate_id,
                "clicks": r.clicks,
                "conversions": r.conversions,
                "conversion_rate": (r.conversions / r.clicks) if r.clicks > 0 else 0.0,
            }
            for r in records
        ]
        df = pd.DataFrame(rows)
        features = df[["clicks", "conversion_rate"]]

        median_cvr = float(df["conversion_rate"].median())
        median_clicks = float(df["clicks"].median())

        detector = IsolationForest(
            contamination=min(self._contamination, 0.49),
            random_state=self._random_state,
        )
        df["prediction"] = detector.fit_predict(features)
        df["score"] = detector.decision_function(features)

        anomalies: list[AnomalyAlert] = []
        flagged = df[df["prediction"] == -1].sort_values(by="score", ascending=True)
        for _, row in flagged.iterrows():
            cvr = float(row["conversion_rate"])
            clicks = int(row["clicks"])
            if clicks > median_clicks and cvr < median_cvr * 0.25:
                reason = (
                    "High click volume with abnormally low conversion rate (possible bot traffic)"
                )
            elif cvr > max(median_cvr * 3.0, 0.25):
                reason = "Suspiciously high conversion rate (possible conversion stuffing)"
            else:
                reason = "Statistical outlier across click volume and conversion rate"

            anomalies.append(
                AnomalyAlert(
                    affiliate_id=int(row["affiliate_id"]),
                    clicks=clicks,
                    conversions=int(row["conversions"]),
                    conversion_rate=round(cvr, 6),
                    anomaly_score=round(float(row["score"]), 4),
                    reason=reason,
                )
            )

        return AnomalyDetectionResponse(
            evaluated_count=len(records),
            flagged_count=len(anomalies),
            anomalies=anomalies,
        )
