"""Session-wide safety net for the test suite.

Many fixtures build the app with create_app() and only afterwards point
app.config at ":memory:". The engine is already bound by then, so those apps
really run on Config's default database, and their teardown drops every
table in it. Point that default at a throwaway file before app.config is
first imported, so the suite can never reach ./billsonline.db or whatever
DATABASE_URL the developer has exported.
"""
import os
import tempfile

_TEST_DB_DIR = tempfile.mkdtemp(prefix="billsonline-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_TEST_DB_DIR, 'default.db')}"
