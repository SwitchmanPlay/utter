import re
import shutil
import sys
from pathlib import Path

import pytest

import utter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_package  # noqa: E402


def test_versions_agree():
    def version(path, pattern):
        return re.search(pattern, (ROOT / path).read_text(encoding="utf-8"), re.M).group(1)

    assert version("pyproject.toml", r'^version = "(.+)"') == utter.__version__
    assert version("packaging/installer.iss", r'#define MyAppVersion "(.+)"') == utter.__version__
    assert version("CHANGELOG.md", r"^## (\S+)") == utter.__version__


def test_dependencies_agree_and_leave_out_sherpa_2():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    required = {line.replace('"', "'") for line in lines if line and not line.startswith("#")}
    block = re.search(r"^dependencies = \[\n(.*?)^\]", (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M | re.S)
    declared = {re.search(r"""["'](.+)["'],""", line).group(1) for line in block.group(1).splitlines()}
    assert declared == required
    assert "sherpa-onnx>=1.12,<2" in required


@pytest.mark.skipif(not (ROOT / ".git").exists() or not shutil.which("git"), reason="no git checkout")
def test_every_module_is_in_git():
    assert check_package.untracked() == set()


def test_module_names():
    assert check_package.module_name("utter/__init__.py") == "utter"
    assert check_package.module_name("utter/tts/__init__.py") == "utter.tts"
    assert check_package.module_name("utter/tts/text.py") == "utter.tts.text"
