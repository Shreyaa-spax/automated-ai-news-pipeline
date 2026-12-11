"""NewsLens ML: relevance classification for collected news articles."""

POSITIVE_CLASS = 1
POSITIVE_CLASS_NAME = "relevant"
NEGATIVE_CLASS = 0
NEGATIVE_CLASS_NAME = "irrelevant"
UNCERTAIN_LABEL = "uncertain"

MODEL_NAMES = (
    "logistic_regression",
    "multinomial_nb",
    "linear_svc",
    "decision_tree",
    "random_forest",
)
