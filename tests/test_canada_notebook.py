from pathlib import Path
import ast
import json
import pytest
from src import canada_notebook as notebook

ROOT = Path(__file__).resolve().parents[1]


def test_canada_notebook_keeps_provenance_and_outputs_separate():
    selection = notebook.validate_selection()
    assert selection["country"] == "canada" and selection["training_country"] == "usa"
    path = ROOT / "notebooks/canada/sirap_backend_canada.ipynb"
    cells = json.loads(path.read_text())["cells"]
    sources = []
    for cell in cells:
        if cell["cell_type"] == "code":
            source = "".join(cell["source"])
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and any(
                    getattr(t, "id", "") in ("BRIDGE_SCRIPT", "EDGE_RUNNER_SCRIPT") for t in node.targets
                ):
                    compile(node.value.value, "generated-camera-script", "exec")
            sources.append(source)
    code = "\n".join(sources)
    assert "src.canada_notebook" in code and "results/canada/metrics" in code
    assert "datasets/usa" not in code and "models/usa/" not in code and "jdpower.com" not in code


def test_canadian_pilot_rejects_an_unlabelled_usa_reference(tmp_path):
    path = tmp_path / "reference.json"
    path.write_text(json.dumps({"country": "usa", "frames": []}))
    with pytest.raises(ValueError, match="country=canada"):
        notebook.load_pilot_reference(tmp_path, path)
