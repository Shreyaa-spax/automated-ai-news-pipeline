from ml.dataset_loader import group_id_for
from ml.split import grouped_train_test_split


def _synthetic_corpus():
    texts, labels, groups = [], [], []
    for i in range(12):
        texts.append(f"openai launches model number {i} with new ai features")
        labels.append(1)
        groups.append(f"ai-event-{i // 2}")
    for i in range(12):
        texts.append(f"football club wins championship match report {i}")
        labels.append(0)
        groups.append(f"sport-event-{i // 2}")
    return texts, labels, groups


def test_group_split_prevents_event_leakage():
    texts, labels, groups = _synthetic_corpus()
    result = grouped_train_test_split(texts, labels, groups, test_size=0.25, random_state=42)
    assert result["strategy"] == "group_shuffle"
    assert not result["leaked_groups"]
    assert set(result["train"]["groups"]).isdisjoint(set(result["test"]["groups"]))
    assert result["train_class_counts"]["relevant"] >= 1
    assert result["test_class_counts"]["relevant"] >= 1
    assert result["train_class_counts"]["irrelevant"] >= 1
    assert result["test_class_counts"]["irrelevant"] >= 1


def test_split_is_reproducible():
    texts, labels, groups = _synthetic_corpus()
    first = grouped_train_test_split(texts, labels, groups, random_state=7)
    second = grouped_train_test_split(texts, labels, groups, random_state=7)
    assert first["train"]["indices"] == second["train"]["indices"]
    assert first["test"]["indices"] == second["test"]["indices"]


def test_group_id_uses_event_then_title():
    assert group_id_for("Hello", "https://a.com/x", "cluster-9") == "event:cluster-9"
    assert group_id_for("Hello World!!!", "https://a.com/x?utm_source=a", "") == "url:https://a.com/x"
    assert group_id_for("Hello World!!!", "", "") == "title:hello world"


def test_group_split_refuses_article_level_fallback_when_classes_cannot_be_separated():
    texts = ["positive one", "positive two", "negative one", "negative two"]
    labels = [1, 1, 0, 0]
    groups = ["positive-event", "positive-event", "negative-event", "negative-event"]
    try:
        grouped_train_test_split(texts, labels, groups, test_size=0.5, random_state=42)
        raise AssertionError("expected a leakage-safe split failure")
    except ValueError as exc:
        assert "article-level fallback is disabled" in str(exc)
