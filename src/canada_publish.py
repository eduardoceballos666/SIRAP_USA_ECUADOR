"""Publish a Canadian training run from the notebook.

- Aggregate metrics (JSON/CSV, no photographs and no row-level readings) go to ``results/canada/metrics/`` on GitHub in
  one commit, made through the GitHub API on top of the current ``main``. A shallow or outdated Colab clone does not
  matter, and the commit is retried if ``main`` moves meanwhile. The deploy workflow watches that folder, so the
  Hugging Face Space receives the same files.
- The selected detector candidate goes to a **private** Hugging Face model repository, one folder per run
  (``experiments/<UTC time>/``). It is never the model the application loads: that one is pinned in
  ``models/canada/selected_checkpoint.json`` and this module refuses to write to its repository.

Tokens come from the caller (Colab secrets) and are sent only to GitHub or Hugging Face; they are never printed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Mapping

GITHUB_REPO = "eduardoceballos666/SIRAP_USA_ECUADOR"
GITHUB_API = "https://api.github.com"
METRICS_PATH = "results/canada/metrics"
DEFAULT_HF_REPO_NAME = "SIRAP_CANADA_candidates"
# Written by train_detector for whichever seed ran last, not for the selected one: misleading once published.
NOT_PUBLISHED = frozenset({"entrenamiento_rtdetr.json"})
PUBLISHABLE_SUFFIXES = frozenset({".json", ".csv"})
MAX_PUBLISHED_BYTES = 512 * 1024  # aggregate reports are small; anything bigger is not one

# request(method, url, payload) -> (HTTP status, decoded JSON body or {})
Request = Callable[[str, str, dict | None], tuple]


class PublishError(RuntimeError):
    """Something the person must fix (token, permissions, repository visibility); the message says what."""


def frozen_runtime_repository(repo_root: str | Path) -> str:
    record = json.loads((Path(repo_root) / "models/canada/selected_checkpoint.json").read_text(encoding="utf-8"))
    return str(record.get("artifact_repository", ""))


def anonymise(text: str, placeholders: Mapping[str, str]) -> str:
    """Replace local folders (the Colab workspace, the Drive root, the clone) with short placeholders."""
    for root, placeholder in sorted(placeholders.items(), key=lambda item: len(item[0]), reverse=True):
        if root:
            text = text.replace(str(root).rstrip("/"), placeholder)
    return text


def publishable_reports(paths, placeholders: Mapping[str, str]) -> dict[str, bytes]:
    """{repository path: anonymised content} for the aggregate reports among ``paths``; others are skipped."""
    files = {}
    for item in paths:
        path = Path(item)
        if (not path.is_file() or path.name in NOT_PUBLISHED or path.name.startswith(".")
                or path.suffix.lower() not in PUBLISHABLE_SUFFIXES or path.stat().st_size > MAX_PUBLISHED_BYTES):
            continue
        text = anonymise(path.read_text(encoding="utf-8"), placeholders)
        files[f"{METRICS_PATH}/{path.name}"] = text.encode("utf-8")
    return files


def _blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def github_request(token: str) -> Request:
    import requests  # already a dependency of the application

    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2022-11-28"})

    def request(method: str, url: str, payload: dict | None = None) -> tuple:
        response = session.request(method, url, json=payload, timeout=30)
        try:
            body = response.json() if response.content else {}
        except ValueError:
            body = {}
        return response.status_code, body

    return request


def _check(status: int, body: dict, what: str) -> dict:
    if status in (401, 403):
        raise PublishError(f"GitHub refused to {what} (HTTP {status}): the GITHUB_TOKEN secret needs "
                           f"Contents: Read and write on {GITHUB_REPO}.")
    if status == 404:
        raise PublishError(f"GitHub answered 404 to {what}: check that GITHUB_TOKEN can see {GITHUB_REPO}.")
    if status >= 300:
        raise PublishError(f"GitHub could not {what} (HTTP {status}): {str(body.get('message', ''))[:200]}")
    return body


def publish_to_github(files: Mapping[str, bytes], message: str, token: str = "", *, repo: str = GITHUB_REPO,
                      branch: str = "main", request: Request | None = None, attempts: int = 3) -> list[str]:
    """Commit the files that changed on top of ``branch`` in one commit; returns the paths committed."""
    if not files:
        return []
    request = request or github_request(token)
    base = f"{GITHUB_API}/repos/{repo}"
    for attempt in range(attempts):
        head = _check(*request("GET", f"{base}/git/ref/heads/{branch}", None), f"read {branch}")["object"]["sha"]
        tree = _check(*request("GET", f"{base}/git/commits/{head}", None), "read the latest commit")["tree"]["sha"]
        changed = {}
        for path, content in files.items():
            status, body = request("GET", f"{base}/contents/{path}?ref={head}", None)
            if status == 200 and body.get("sha") == _blob_sha(content):
                continue  # already published with this content
            if status not in (200, 404):
                _check(status, body, f"read {path}")
            changed[path] = content
        if not changed:
            return []
        entries = [{"path": path, "mode": "100644", "type": "blob", "content": content.decode("utf-8")}
                   for path, content in sorted(changed.items())]
        new_tree = _check(*request("POST", f"{base}/git/trees", {"base_tree": tree, "tree": entries}),
                          "prepare the files")["sha"]
        commit = _check(*request("POST", f"{base}/git/commits",
                                 {"message": message, "tree": new_tree, "parents": [head]}), "create the commit")["sha"]
        status, body = request("PATCH", f"{base}/git/refs/heads/{branch}", {"sha": commit, "force": False})
        if status == 422 and attempt + 1 < attempts:
            continue  # main moved while we were committing: start again on top of it
        _check(status, body, f"update {branch}")
        return sorted(changed)
    raise PublishError(f"{branch} kept moving; nothing was published. Run the cell again.")


def run_card(*, stamp: str, best_run: Mapping, candidates: list, manifest: Mapping, frozen_repo: str,
             placeholders: Mapping[str, str] | None = None) -> str:
    """A short Markdown description of one training run, saved next to the model."""
    def number(value):
        return "–" if value is None else f"{value:.3f}"

    rows = "\n".join(
        f"| {item['seed']}{' (selected)' if item['seed'] == best_run['seed'] else ''} | {number(item.get('map50_95'))} | "
        f"{number(item.get('map50'))} | {number(item.get('precision'))} | {number(item.get('recall'))} |"
        for item in candidates)
    facts = {key: manifest.get(key) for key in ("architecture", "backbone", "base_checkpoint", "train_images",
                                                  "validation_images", "epochs_requested", "early_stopping_patience",
                                                  "batch_size", "learning_rate", "weight_decay")}
    text = (f"# SIRAP Canada detector candidate, run {stamp}\n\n"
            f"A detector **candidate** trained by the Canada notebook. It is not the model the application uses "
            f"(`{frozen_repo}`, pinned in `models/canada/selected_checkpoint.json`), and adopting it is a separate, "
            f"deliberate step after an independent evaluation.\n\n"
            f"## Validation of each seed\n\n| Seed | mAP50-95 | mAP50 | Precision | Recall |\n|---|---|---|---|---|\n{rows}\n\n"
            "These scores come from the validation split that also chose the seed, so they are optimistic; with a "
            "small split one photograph moves them noticeably. The test split was not used.\n\n"
            "## Training\n\n" + "\n".join(f"- {key}: {value}" for key, value in facts.items() if value is not None) +
            "\n\n## Files\n\n- `transformers/`: the trainable checkpoint\n- `openvino/`: the OpenVINO model "
            "(`openvino_model.xml`, `openvino_model.bin`)\n- `metrics/`: validation reports\n\n"
            "The training photographs are not included; their licences have not been verified.\n")
    return anonymise(text, placeholders or {})


ROOT_CARD = """---
license: apache-2.0
tags: [object-detection, license-plate, rt-detr, openvino]
---

# SIRAP Canada detector candidates (private)

RT-DETRv2-S licence-plate detectors trained by the SIRAP Canada notebook, one folder per training run under
`experiments/<UTC time>/`, each with a `RUN.md` describing it. They are **candidates**: the SIRAP application does not
load them. Its detector is pinned in `models/canada/selected_checkpoint.json` of the SIRAP repository.

Keep this repository private: the training photographs come from the web and their licences have not been verified.
"""


def upload_candidate(experiment_dir: str | Path, token: str = "", *, stamp: str, frozen_repo: str,
                     repo_id: str = "", api=None) -> str:
    """Upload one run folder to the private candidates repository; returns its URL."""
    if api is None:
        from huggingface_hub import HfApi
        api = HfApi(token=token)
    if not repo_id:
        repo_id = f"{api.whoami()['name']}/{DEFAULT_HF_REPO_NAME}"
    if frozen_repo and repo_id.casefold() == frozen_repo.casefold():
        raise PublishError(f"{repo_id} holds the model the application loads; candidates never go there.")
    api.create_repo(repo_id=repo_id, repo_type="model", private=True, exist_ok=True)
    if not getattr(api.model_info(repo_id), "private", False):
        raise PublishError(f"{repo_id} is public; nothing was uploaded. Make it private on Hugging Face first.")
    if not api.file_exists(repo_id=repo_id, filename="README.md", repo_type="model"):
        api.upload_file(path_or_fileobj=ROOT_CARD.encode("utf-8"), path_in_repo="README.md", repo_id=repo_id,
                        repo_type="model", commit_message="Describe the SIRAP Canada candidates repository")
    api.upload_folder(folder_path=str(experiment_dir), path_in_repo=f"experiments/{stamp}", repo_id=repo_id,
                      repo_type="model", commit_message=f"Canada detector candidate {stamp}")
    return f"https://huggingface.co/{repo_id}/tree/main/experiments/{stamp}"

