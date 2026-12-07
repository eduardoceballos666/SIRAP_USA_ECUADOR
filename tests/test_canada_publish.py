"""Publishing a Canadian training run: aggregate metrics to GitHub, the candidate to a private Hugging Face repo."""

import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import canada_publish as publish

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks" / "canada" / "sirap_backend_canada.ipynb"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_only_aggregate_reports_are_published_and_local_folders_are_hidden(tmp_path):
    metrics = tmp_path / "repo" / "results" / "canada" / "metrics"
    report = write(metrics / "rtdetr_canada_three_seed_validation.json",
                   json.dumps({"run_dir": "/content/SIRAP_workspace/canada/research_runs/seed_0", "map50": 0.5}))
    last_seed = write(metrics / "entrenamiento_rtdetr.json", "{}")
    rows = write(metrics / "readings.txt", "row-level")
    huge = write(metrics / "huge.csv", "x" * (publish.MAX_PUBLISHED_BYTES + 1))
    files = publish.publishable_reports([report, last_seed, rows, huge, metrics / "missing.json"],
                                        {"/content/SIRAP_workspace/canada": "<colab-workspace>"})
    assert list(files) == ["results/canada/metrics/rtdetr_canada_three_seed_validation.json"]
    text = files["results/canada/metrics/rtdetr_canada_three_seed_validation.json"].decode()
    assert "<colab-workspace>/research_runs/seed_0" in text and "/content/" not in text


class FakeGitHub:
    def __init__(self, existing=None, refuse=None, races=0):
        self.existing = existing or {}  # path -> content already on main
        self.refuse = refuse
        self.races = races
        self.calls = []

    def __call__(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        if self.refuse:
            return self.refuse, {"message": "Resource not accessible by personal access token"}
        if url.endswith("/git/ref/heads/main"):
            return 200, {"object": {"sha": "head1"}}
        if "/git/commits/" in url and method == "GET":
            return 200, {"tree": {"sha": "tree1"}}
        if "/contents/" in url:
            path = url.split("/contents/")[1].split("?")[0]
            if path in self.existing:
                return 200, {"sha": publish._blob_sha(self.existing[path])}
            return 404, {}
        if url.endswith("/git/trees"):
            return 201, {"sha": "tree2"}
        if url.endswith("/git/commits"):
            return 201, {"sha": "commit2"}
        if url.endswith("/git/refs/heads/main"):
            if self.races:
                self.races -= 1
                return 422, {"message": "Update is not a fast forward"}
            return 200, {"object": {"sha": payload["sha"]}}
        raise AssertionError(url)


def test_changed_files_go_in_one_commit_on_top_of_main_and_unchanged_ones_are_skipped():
    same = b'{"a": 1}\n'
    github = FakeGitHub(existing={"results/canada/metrics/same.json": same})
    committed = publish.publish_to_github({"results/canada/metrics/same.json": same,
                                           "results/canada/metrics/new.json": b'{"b": 2}\n'},
                                          "Canada run", request=github)
    assert committed == ["results/canada/metrics/new.json"]
    tree = next(p for m, u, p in github.calls if u.endswith("/git/trees"))
    assert tree["base_tree"] == "tree1" and [e["path"] for e in tree["tree"]] == ["results/canada/metrics/new.json"]
    assert tree["tree"][0]["content"] == '{"b": 2}\n'
    commit = next(p for m, u, p in github.calls if u.endswith("/git/commits") and m == "POST")
    assert commit == {"message": "Canada run", "tree": "tree2", "parents": ["head1"]}
    update = next(p for m, u, p in github.calls if m == "PATCH")
    assert update == {"sha": "commit2", "force": False}


def test_nothing_is_committed_when_github_already_has_the_same_content():
    same = b"x,y\n1,2\n"
    github = FakeGitHub(existing={"results/canada/metrics/a.csv": same})
    assert publish.publish_to_github({"results/canada/metrics/a.csv": same}, "m", request=github) == []
    assert not [c for c in github.calls if c[0] in ("POST", "PATCH")]


def test_a_commit_is_made_again_on_top_of_main_when_main_moved_meanwhile():
    github = FakeGitHub(races=1)
    assert publish.publish_to_github({"results/canada/metrics/n.json": b"{}"}, "m", request=github) == [
        "results/canada/metrics/n.json"]
    assert sum(1 for m, u, p in github.calls if m == "PATCH") == 2


def test_a_token_without_permission_says_which_permission_is_missing():
    with pytest.raises(publish.PublishError, match="Contents: Read and write"):
        publish.publish_to_github({"results/canada/metrics/n.json": b"{}"}, "m", request=FakeGitHub(refuse=403))


class FakeHub:
    def __init__(self, private=True, has_readme=False):
        self.private, self.has_readme, self.calls = private, has_readme, []

    def whoami(self):
        return {"name": "someone"}

    def create_repo(self, **kwargs):
        self.calls.append(("create_repo", kwargs))

    def model_info(self, repo_id):
        return SimpleNamespace(private=self.private)

    def file_exists(self, **kwargs):
        return self.has_readme

    def upload_file(self, **kwargs):
        self.calls.append(("upload_file", kwargs))

    def upload_folder(self, **kwargs):
        self.calls.append(("upload_folder", kwargs))


def test_the_candidate_goes_to_a_private_repository_one_folder_per_run(tmp_path):
    hub = FakeHub()
    url = publish.upload_candidate(tmp_path, stamp="20261206_120000", frozen_repo="eduardoceballos/SIRAP_USA_seed2",
                                   api=hub)
    assert url == "https://huggingface.co/someone/SIRAP_CANADA_candidates/tree/main/experiments/20261206_120000"
    create = dict(hub.calls)["create_repo"]
    assert create["private"] is True and create["repo_id"] == "someone/SIRAP_CANADA_candidates"
    assert dict(hub.calls)["upload_file"]["path_in_repo"] == "README.md"
    folder = dict(hub.calls)["upload_folder"]
    assert folder["path_in_repo"] == "experiments/20261206_120000" and folder["folder_path"] == str(tmp_path)


def test_the_root_card_is_written_once(tmp_path):
    hub = FakeHub(has_readme=True)
    publish.upload_candidate(tmp_path, stamp="s", frozen_repo="x/y", api=hub)
    assert [name for name, _ in hub.calls] == ["create_repo", "upload_folder"]


def test_nothing_is_uploaded_to_a_public_repository_or_to_the_application_model(tmp_path):
    with pytest.raises(publish.PublishError, match="public"):
        publish.upload_candidate(tmp_path, stamp="s", frozen_repo="x/y", api=FakeHub(private=False))
    hub = FakeHub()
    with pytest.raises(publish.PublishError, match="application loads"):
        publish.upload_candidate(tmp_path, stamp="s", frozen_repo="eduardoceballos/SIRAP_USA_seed2",
                                 repo_id="EduardoCeballos/SIRAP_USA_seed2", api=hub)
    assert hub.calls == []
    assert publish.frozen_runtime_repository(ROOT) == "eduardoceballos/SIRAP_USA_seed2"


def test_the_hub_calls_match_the_installed_huggingface_hub():
    hub = pytest.importorskip("huggingface_hub")
    used = {"create_repo": {"repo_id", "repo_type", "private", "exist_ok"}, "model_info": {"repo_id"},
            "file_exists": {"repo_id", "filename", "repo_type"},
            "upload_file": {"path_or_fileobj", "path_in_repo", "repo_id", "repo_type", "commit_message"},
            "upload_folder": {"folder_path", "path_in_repo", "repo_id", "repo_type", "commit_message"}}
    for name, keywords in used.items():
        parameters = set(inspect.signature(getattr(hub.HfApi, name)).parameters)
        assert keywords <= parameters, (name, keywords - parameters)


def test_the_run_card_names_the_selected_seed_and_says_it_is_not_the_application_model():
    card = publish.run_card(stamp="20261206_120000", best_run={"seed": 1},
                            candidates=[{"seed": 0, "map50_95": 0.41, "map50": 0.8, "precision": 0.9, "recall": 0.7},
                                        {"seed": 1, "map50_95": 0.44, "map50": 0.82, "precision": 0.91, "recall": 0.72}],
                            manifest={"train_images": 83, "base_checkpoint": "/content/x/base"},
                            frozen_repo="eduardoceballos/SIRAP_USA_seed2", placeholders={"/content/x": "<colab-workspace>"})
    assert "| 1 (selected) | 0.440 |" in card and "not the model the application uses" in card
    assert "<colab-workspace>/base" in card and "/content/" not in card


def test_the_notebook_publishes_after_training_and_at_the_end():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    ids = [cell.get("id") or cell["metadata"].get("id") for cell in cells]
    sources = {cid: "".join(cell["source"]) for cid, cell in zip(ids, cells)}
    assert ids.index("canada-publish-candidate-run") == ids.index("usa-seed2-026") + 2
    assert ids.index("canada-publish-metrics-run") > ids.index("canada-save-metrics")
    assert "PUBLISH_RESULTS = os.environ.get('SIRAP_CANADA_PUBLISH', '1') == '1'" in sources["usa-seed2-003"]
    # The helper lives in section 2, so the last cell also works when sections 3-12 were skipped.
    paths = sources["usa-seed2-007"]
    assert "get_secret('HF_TOKEN')" in paths and "get_secret('GITHUB_TOKEN')" in paths
    assert "def publish_metrics_to_github(paths, message):" in paths
    assert "def publish_metrics_to_github" not in sources["canada-publish-candidate-run"]
    for code in (paths, sources["canada-publish-candidate-run"]):
        assert "print(HF_PUBLISH_TOKEN" not in code and "print(GITHUB_PUBLISH_TOKEN" not in code
    assert "publish.upload_candidate(EXPERIMENT_OUTPUT, HF_PUBLISH_TOKEN" in sources["canada-publish-candidate-run"]
    assert "publish_metrics_to_github(written_this_run" in sources["canada-publish-metrics-run"]
