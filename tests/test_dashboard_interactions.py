from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dashboard_data import get_model_states, load_valid_evaluation_report

def test_all_dashboard_pages_render_without_streamlit_exceptions():
    dashboard = Path(__file__).resolve().parents[1] / "src" / "dashboard.py"
    app = AppTest.from_file(str(dashboard), default_timeout=60).run()
    assert not app.exception
    assert app.sidebar.radio(key="active_page").label == "Project pages"
    pages = list(app.sidebar.radio(key="active_page").options)
    assert {"Home", "Dataset Explorer", "Article Verification", "Evaluation Review",
            "Startup Intelligence", "Product Intelligence", "Research Intelligence",
            "Job Intelligence", "Pipeline Monitoring", "ML Intelligence"} <= set(pages)
    for page in pages:
        app.sidebar.radio(key="active_page").set_value(page).run()
        assert not app.exception, f"{page} page raised: {[item.message for item in app.exception]}"
        if page == "Home":
            assert app.get("plotly_chart"), f"{page} page is missing its existing chart"
    app = AppTest.from_file(str(dashboard), default_timeout=60).run()
    app.button(key="home_nav_Dataset Explorer").click().run()
    assert not app.exception
    assert app.sidebar.radio(key="active_page").value == "Dataset Explorer"


def test_model_selector_updates_saved_metrics_and_prediction_runs_real_pipeline():
    dashboard = ROOT / "src" / "dashboard.py"
    if not load_valid_evaluation_report(ROOT) or not all(item["trained"] for item in get_model_states(ROOT)):
        pytest.skip("Saved model artifacts and a valid human evaluation report are not present in this checkout.")
    app = AppTest.from_file(str(dashboard), default_timeout=60).run()
    app.sidebar.radio(key="active_page").set_value("ML Model Lab").run()
    selected = next(item for item in app.selectbox if item.label == "Inspect an algorithm")
    selected.set_value("Decision Tree Classifier").run()
    assert not app.exception
    assert any(metric.label == "Accuracy" and metric.value == "0.950" for metric in app.metric)

    app.sidebar.radio(key="active_page").set_value("Article Prediction").run()
    next(item for item in app.text_input if item.label == "Headline").set_value("AI chip market update").run()
    next(item for item in app.text_area if item.label == "Description").set_value("A company announced new artificial intelligence chips for business data centers.").run()
    next(item for item in app.button if item.label == "Predict relevance").click().run()
    assert not app.exception
    assert any("Prediction:" in item.value for item in app.success)
    assert any(item.key == "prediction_agreement_chart" for item in app.get("plotly_chart"))

