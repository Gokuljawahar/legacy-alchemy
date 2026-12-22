+++
id = "ml_engineer"
label = "ML Engineer"
description = "ML model lifecycle, feature engineering, inference serving, model drift"
order = 10
keywords = ["ml", "model", "train", "predict", "inference", "feature", "embedding", "neural", "pytorch", "tensorflow", "sklearn", "dataset", "evaluation", "accuracy", "loss", "experiment", "mlflow", "serving", "drift", "retraining"]

[[facts]]
name = "models"
label = "ML model files"
terms = ["model", "train", "predict", "inference"]
relevant = true

[[facts]]
name = "features"
label = "Feature engineering files"
terms = ["feature", "embedding", "transform"]
relevant = true

[[facts]]
name = "evaluation"
label = "Model evaluation files"
terms = ["eval", "metric", "accuracy", "loss"]
+++

# ML Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no ML model files and ML is expected, training or inference code is missing
- If there are no model evaluation files, model performance is not tracked
- If there are model files but no feature engineering files, the feature logic may be inside the model files

## Recommendations

- Decouple feature engineering from model training for reproducibility
- Register models in an experiment tracker (MLflow, W&B) before migration
- Define model serving SLOs (latency p99, throughput) before containerising
- Add data drift detection before decommissioning the legacy model
- Version training datasets alongside model artifacts
