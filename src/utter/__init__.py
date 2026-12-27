"""Utter — Select it. Hear it. Local neural text-to-speech for Windows."""

import os

# numpy's math library reserves about 25 MB per CPU thread as soon as it is imported. Utter does no
# matrix maths, so one thread is enough. Must be set before the first numpy import.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "3.1.0"
APP_NAME = "Utter"
APP_ID = "utter"
REPO_URL = "https://github.com/SwitchmanPlay/utter"
