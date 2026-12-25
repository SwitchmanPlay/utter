import os
import subprocess
import sys


def _threads(env: dict) -> str:
    code = "import utter, os; print(os.environ['OPENBLAS_NUM_THREADS'])"
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.strip()


def test_numpy_does_not_reserve_memory_for_every_cpu_thread():
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    assert _threads(env) == "1"
    assert _threads({**env, "OPENBLAS_NUM_THREADS": "3"}) == "3"  # the user's own value wins
