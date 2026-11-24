import os

from wabot.app import create_app
from wabot.logconfig import configure_logging

configure_logging(os.environ)

app = create_app()
