"""Shared test setup."""
from custom_components.course_bridge import moodle

moodle.ALLOW_HTTP = True  # the fake Moodle runs on http://127.0.0.1
