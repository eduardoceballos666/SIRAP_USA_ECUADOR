"""Canadian notebook adapters for the shared diagnostics and API."""
from importlib.metadata import version
from pathlib import Path
import os
import subprocess
import sys
import uuid

from api.deps import get_pipeline
from src import usa_notebook as shared
from src.canada_pipeline import canada_selection
from src.usa_pipeline import validate_detector
from src.utils import ROOT_DIR


def validate_selection():
    return shared.validate_selection(canada_selection())


def load_runtime_pipeline():
    return get_pipeline("canada")


def runtime_profile(pipeline=None):
    pipeline = pipeline or load_runtime_pipeline()
    if pipeline.country != "canada":
        raise ValueError("Canadian diagnostics require the Canadian interpretation profile.")
    selection = validate_selection()
    directory = validate_detector(Path(pipeline.detector.model_path).parent)
    packages = {name: version(name) for name in ("openvino", "fast-plate-ocr", "onnxruntime")}
    return dict(selection, checkpoint=str(directory), threshold=selection["detector_threshold"],
                packages=packages, independent_performance_qualified=False)


class RuntimeSession(shared.RuntimeSession):
    def __init__(self, pipeline=None, clock=None):
        super().__init__(pipeline or load_runtime_pipeline(), clock, country="canada")


def load_pilot_reference(root, reference_path=None):
    return shared.load_pilot_reference(root, reference_path, country="canada")


def evaluate_api_pilot(root, output_dir, reference_path=None, pipeline=None):
    pipeline = pipeline or load_runtime_pipeline()
    return shared.evaluate_api_pilot(root, output_dir, reference_path, pipeline,
                                     country="canada", profile=runtime_profile(pipeline))


def run_access_flow_checks(output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, SIRAP_GITHUB_REQUIRED="0", SIRAP_DATA_GITHUB_TOKEN="",
               SIRAP_JWT_SECRET=uuid.uuid4().hex, FASTAPI_OTEL_AUTO_CONFIGURE="false")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_canada_runtime.py",
                             "tests/test_canada_notebook.py"], cwd=ROOT_DIR, env=env,
                            capture_output=True, text=True, timeout=180)
    (output_dir / "canada_software_flow.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    result.check_returncode()
    return dict(country="canada", scope="synthetic API and notebook checks", passed=True,
                model_accuracy_measured=False, physical_barrier_used=False)
