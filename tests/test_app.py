import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "agent" / "streamlit_app.py"


class DashboardTests(unittest.TestCase):
    def test_navigate_validate_and_draft_without_a_model(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {
                "DELIVERY_DB": str(Path(directory) / "app.sqlite3"),
                "DELIVERY_OLLAMA_MODEL": "",
            }):
                app = AppTest.from_file(str(APP)).run()
                self.assertFalse(app.exception, list(app.exception))
                self.assertEqual(len(app.dataframe[0].value), 10)
                app.sidebar.radio[0].set_value("New Case").run()
                next(button for button in app.button if button.label == "Create Case").click().run()
                self.assertIn("Order Number is required", app.error[0].value)
                app.sidebar.radio[0].set_value("Case Dashboard").run()
                next(button for button in app.button if button.label == "Generate Summary").click().run()
                self.assertFalse(app.exception, list(app.exception))
                self.assertTrue(any("Failure Reason:" in box.value for box in app.text_area))
                next(button for button in app.button if button.label == "Save to Audit Trail").click().run()
                self.assertFalse(app.exception, list(app.exception))
                self.assertTrue(any("AI Summary Saved" in expander.label for expander in app.expander))
