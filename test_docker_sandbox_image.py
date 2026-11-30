"""Build Dockerfile.sandbox and smoke-test it with the network disabled.

Skipped when no Docker daemon is reachable (so laptops without Docker and the
Render deploy are unaffected). On GitHub's ubuntu runners Docker is present, so
the normal `pytest` CI job runs this for real.
"""
import os
import shutil
import subprocess
import threading

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = "ai-agent-sandbox-citest:latest"


def _docker_ok():
    d = shutil.which("docker")
    if not d:
        return False
    try:
        return subprocess.run([d, "version", "--format", "{{.Server.Version}}"],
                              capture_output=True, timeout=10).returncode == 0
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _docker_ok(), reason="Docker daemon not available")

RUN = ["docker", "run", "--rm", "--network=none", "--read-only",
       "--tmpfs", "/tmp:size=64m,mode=1777", "--cap-drop", "ALL",
       "--security-opt", "no-new-privileges:true", "--user", "1000:1000", "-e", "HOME=/tmp"]


@pytest.fixture(scope="module")
def image():
    r = subprocess.run(["docker", "build", "-f", "Dockerfile.sandbox", "-t", IMAGE, "."],
                       cwd=HERE, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    yield IMAGE
    subprocess.run(["docker", "rmi", "-f", IMAGE], capture_output=True)


def _py(image, code, timeout=120):
    return subprocess.run(RUN + [image, "python", "-c", code],
                          capture_output=True, text=True, timeout=timeout)


def test_seeded_imports_and_real_work(image):
    code = (
        "import docx, pptx, openpyxl, pypdf, PyPDF2, pdfplumber, pandas, PIL, bs4, reportlab, requests, io\n"
        "d=docx.Document(); d.add_paragraph('hi'); d.save(io.BytesIO())\n"
        "assert pandas.DataFrame({'x':[1,2]}).x.sum()==3\n"
        "from PIL import Image; Image.new('RGB',(4,4)).save(io.BytesIO(),'PNG')\n"
        "from reportlab.pdfgen import canvas\n"
        "c=canvas.Canvas(io.BytesIO()); c.drawString(10,10,'x'); c.save()\n"
        "import sys; print('imports ok', sys.version.split()[0])\n"
    )
    r = _py(image, code)
    assert r.returncode == 0, r.stderr
    assert "imports ok 3.12" in r.stdout


def test_network_is_off_and_pip_fails(image):
    code = (
        "import urllib.request, sys\n"
        "try:\n urllib.request.urlopen('https://pypi.org', timeout=5)\n"
        "except Exception as e:\n print('blocked', type(e).__name__); sys.exit(0)\n"
        "print('REACHABLE'); sys.exit(1)\n"
    )
    r = _py(image, code)
    assert r.returncode == 0 and "blocked" in r.stdout, r.stdout + r.stderr
    p = subprocess.run(RUN + [image, "pip", "install", "--retries", "0", "--timeout", "3", "notapkg-xyz"],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode != 0


def test_session_sandbox_docker_mode_end_to_end(image, monkeypatch):
    monkeypatch.setenv("AGENT_SANDBOX_MODE", "docker")
    import config
    import sandbox_session
    monkeypatch.setattr(sandbox_session, "DOCKER_SANDBOX_IMAGE", image)
    sb = sandbox_session.SessionSandbox("citest", force_mode="docker")
    try:
        assert sb.mode == "docker"
        r = sb.run_python("import docx, pandas, pdfplumber, PIL; print('ok-in-container')")
        assert r["status"] == "success" and "ok-in-container" in r["output"], r
        r = sb.run_python("import notinstalledpkg")
        assert r["status"] == "error" and "Dockerfile.sandbox" in r["output"], r
        r = sb.install_package("somepkg")
        assert r["status"] == "error" and "no network" in r["output"]
    finally:
        sb.cleanup()
