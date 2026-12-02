"""ML Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class MLEngineer(RoleAgent):
    role = "ml_engineer"
    role_label = "ML Engineer"
    trigger_keywords = [
        "ml",
        "model",
        "train",
        "predict",
        "inference",
        "feature",
        "embedding",
        "neural",
        "pytorch",
        "tensorflow",
        "sklearn",
        "dataset",
        "evaluation",
        "accuracy",
        "loss",
        "experiment",
        "mlflow",
        "serving",
        "drift",
        "retraining",
    ]
    description = (
        "ML model lifecycle, feature engineering, inference serving, model drift"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        model_files = (
            self._files_touching("model")
            + self._files_touching("train")
            + self._files_touching("predict")
            + self._files_touching("inference")
        )
        feature_files = (
            self._files_touching("feature")
            + self._files_touching("embedding")
            + self._files_touching("transform")
        )
        eval_files = (
            self._files_touching("eval")
            + self._files_touching("metric")
            + self._files_touching("accuracy")
            + self._files_touching("loss")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        concerns: list[str] = []
        if not model_files:
            concerns.append(
                "No ML model files found — if ML is expected, training/inference code "
                "is missing"
            )
        if not eval_files:
            concerns.append(
                "No model evaluation files found — model performance is not tracked"
            )
        if model_files and not feature_files:
            concerns.append(
                "Model files found but no feature engineering — feature logic may be "
                "embedded in model files"
            )

        recommendations = [
            "Decouple feature engineering from model training for reproducibility",
            "Register models in an experiment tracker (MLflow, W&B) before migration",
            "Define model serving SLOs (latency p99, throughput) before containerising",
            "Add data drift detection before decommissioning the legacy model",
            "Version training datasets alongside model artifacts",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + model_files + feature_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "model_files": len(model_files),
                "feature_files": len(feature_files),
                "eval_files": len(eval_files),
            },
        )
