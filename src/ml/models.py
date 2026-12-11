"""Five scikit-learn TF-IDF + classifier pipelines."""

from __future__ import annotations

from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC
from sklearn.tree import DecisionTreeClassifier

from ml.config import RANDOM_SEED

# Shared vectorizer settings. Fitted only on training folds via Pipeline.
TFIDF_PARAMS = {
    "lowercase": True,
    "strip_accents": "unicode",
    "ngram_range": (1, 2),
    "min_df": 1,
    "max_features": 20000,
    "stop_words": "english",
}

MODEL_CONFIGS = {
    "logistic_regression": {
        "display_name": "Logistic Regression",
        "notes": (
            "L2-regularized linear classifier. class_weight='balanced' up-weights "
            "the rarer class so accuracy is not dominated by the majority label."
        ),
        "params": {
            "C": 1.0,
            "solver": "liblinear",
            "class_weight": "balanced",
            "max_iter": 2000,
            "random_state": RANDOM_SEED,
        },
    },
    "multinomial_nb": {
        "display_name": "Multinomial Naive Bayes",
        "notes": (
            "Generative classifier with Laplace smoothing (alpha=1.0). "
            "No class_weight parameter; imbalance is reported in evaluation."
        ),
        "params": {"alpha": 1.0},
    },
    "linear_svc": {
        "display_name": "Linear Support Vector Machine (LinearSVC)",
        "notes": (
            "Linear SVM. decision_function scores are not calibrated probabilities. "
            "class_weight='balanced' is used for imbalance."
        ),
        "params": {
            "C": 1.0,
            "class_weight": "balanced",
            "max_iter": 4000,
            "random_state": RANDOM_SEED,
            "dual": "auto",
        },
    },
    "decision_tree": {
        "display_name": "Decision Tree Classifier",
        "notes": (
            "max_depth and min_samples_leaf are limited to reduce overfitting "
            "on sparse TF-IDF features."
        ),
        "params": {
            "max_depth": 20,
            "min_samples_leaf": 5,
            "class_weight": "balanced",
            "random_state": RANDOM_SEED,
        },
    },
    "random_forest": {
        "display_name": "Random Forest Classifier",
        "notes": (
            "Bagged trees. n_estimators and max_depth are limited for runtime "
            "and memory. class_weight='balanced'."
        ),
        "params": {
            "n_estimators": 100,
            "max_depth": 20,
            "min_samples_leaf": 2,
            "class_weight": "balanced",
            "random_state": RANDOM_SEED,
            "n_jobs": 1,
        },
    },
}


def _vectorizer() -> TfidfVectorizer:
    return TfidfVectorizer(**TFIDF_PARAMS)


def build_pipeline(model_name: str) -> Pipeline:
    if model_name == "logistic_regression":
        classifier = LogisticRegression(**MODEL_CONFIGS[model_name]["params"])
    elif model_name == "multinomial_nb":
        classifier = MultinomialNB(**MODEL_CONFIGS[model_name]["params"])
    elif model_name == "linear_svc":
        classifier = LinearSVC(**MODEL_CONFIGS[model_name]["params"])
    elif model_name == "decision_tree":
        classifier = DecisionTreeClassifier(**MODEL_CONFIGS[model_name]["params"])
    elif model_name == "random_forest":
        classifier = RandomForestClassifier(**MODEL_CONFIGS[model_name]["params"])
    else:
        raise ValueError(f"Unknown model: {model_name}")
    return Pipeline(
        [
            ("tfidf", _vectorizer()),
            ("clf", classifier),
        ]
    )


def build_all_pipelines() -> dict[str, Pipeline]:
    from ml import MODEL_NAMES

    return {name: build_pipeline(name) for name in MODEL_NAMES}


def has_predict_proba(pipeline: Pipeline) -> bool:
    classifier = pipeline.named_steps["clf"]
    return hasattr(classifier, "predict_proba")
