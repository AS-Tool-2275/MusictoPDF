"""Streamlit Community Cloud entrypoint.

Execute the UI script on every Streamlit rerun. Importing streamlit_app with
"from streamlit_app import *" caches the module in sys.modules, so subsequent
widget interactions may not execute the UI again.
"""
from pathlib import Path
import runpy

APP_SCRIPT = Path(__file__).resolve().with_name("streamlit_app.py")
runpy.run_path(str(APP_SCRIPT), run_name="__main__")
