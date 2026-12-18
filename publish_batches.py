"""Run and commit bounded KCSC API batches on the publication runner."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from api_fetch import fetch
from github_app import APP_KEY, OCR_KEY, GitHubApp, WORKFLOW_SECRETS


MAX_BATCHES = 50
OCR_CHECKPOINT_SIZE = 36


def git(archive, env, *args, check=True):
    return subprocess.run(["git", *args], cwd=archive, env=env, check=check)


def publish(archive, env, *, app=None, message="Archive KCSC API editions"):
    git(archive, env, "add", "--", "data/")
    diff = git(archive, env, "diff", "--cached", "--quiet", check=False)
    if diff.returncode == 0:
        return
    if diff.returncode != 1:
        raise subprocess.CalledProcessError(diff.returncode, diff.args)
    git(archive, env, "diff", "--cached", "--check")
    git(archive, env, "-c", "user.name=github-actions[bot]", "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "--quiet", "-m", message)
    if app is None:
        git(archive, env, "push", "origin", "HEAD:refs/heads/main")
    else:
        app.push(archive, env)


def run(archive, compiler, work, limit, *,
        full_catalog=False, retry_review=False, refresh_keywords=False, review_only=False, app=None):
    work.mkdir(parents=True, exist_ok=True)
    attempted = set()
    env = {name: value for name, value in os.environ.items()
           if name.upper() not in WORKFLOW_SECRETS}
    compiler_env = {name: value for name, value in os.environ.items()
                    if name.upper() not in {"KCSC_API_KEY", "GIT_SSH_COMMAND", APP_KEY, OCR_KEY}}
    data = archive / "data"
    for batch in range(1, (MAX_BATCHES if full_catalog else 1) + 1):
        print(f"Publication batch {batch}", flush=True)
        with TemporaryDirectory(prefix=f"batch-{batch:02d}-", dir=work) as folder:
            directory = Path(folder)
            spool = directory / "spool"
            result = fetch(data, spool, limit, set(), 0.7, retry_review, attempted=attempted,
                           refresh_keywords=refresh_keywords, review_only=review_only)
            flags = ["--refresh-keywords"] if refresh_keywords else []
            subprocess.run([sys.executable, "-B", str(compiler), "--spool", str(spool),
                            "--output", str(data), "--work", str(directory / "compiler"), *flags],
                           env=compiler_env, check=True)
            publish(archive, env, app=app)
        if result.stopped:
            raise SystemExit("API refused further requests. Earlier publications are retained.")
        if not full_catalog or result.pending <= result.attempted:
            print(f"Collection pass ended after {len(attempted)} edition attempts", flush=True)
            return
    raise SystemExit("Batch limit reached. Resume with another full catalog run.")


def run_formula_ocr(archive, compiler, limit, *, app=None):
    key = os.getenv(OCR_KEY)
    env = {name: value for name, value in os.environ.items() if name.upper() not in WORKFLOW_SECRETS}
    command = [sys.executable, "-B", str(compiler.with_name("formula_ocr.py")),
               "--archive", str(archive / "data")]
    if not key or not limit:
        subprocess.run([*command, "--render-only"], env=env, check=True)
        publish(archive, env, app=app, message="Render archived KCSC formulas in Markdown")
        return
    for offset in range(0, limit, OCR_CHECKPOINT_SIZE):
        chunk = min(OCR_CHECKPOINT_SIZE, limit - offset)
        result = subprocess.run([*command, "--limit", str(chunk)], env=env | {OCR_KEY: key},
                                stdout=subprocess.PIPE, text=True, check=False)
        print(result.stdout, end="", flush=True)
        try:
            report = json.loads(result.stdout)
        except json.JSONDecodeError:
            result.check_returncode()
            raise
        publish(archive, env, app=app, message="Archive KCSC formula transcriptions")
        result.check_returncode()
        if report["submitted"] < chunk:
            break


def run_formula_review(archive, compiler, *, app=None):
    data = archive / "data"
    env = {name: value for name, value in os.environ.items() if name.upper() not in WORKFLOW_SECRETS}
    subprocess.run([sys.executable, "-B", str(compiler.with_name("formula_review.py")),
                    "--archive", str(data), "--output", str(data / "_inventory" / "formula_review.json")],
                   env=env, check=True)
    publish(archive, env, app=app, message="Update archived KCSC formula review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--limit", type=int, choices=range(1, 101), metavar="1-100", default=60)
    parser.add_argument("--full-catalog", action="store_true")
    parser.add_argument("--formula-limit", type=int, default=0,
                        help="Maximum uncached formula images sent to Gemini in this run")
    parser.add_argument("--retry-review", action="store_true")
    parser.add_argument("--github-app", action="store_true", help="Use a fresh App token for each publication")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh-keywords", action="store_true")
    mode.add_argument("--review-only", action="store_true")
    mode.add_argument("--formulas-only", action="store_true", help="Render formulas from archived editions")
    args = parser.parse_args()
    if args.formula_limit < 0:
        parser.error("formula-limit must be nonnegative")
    if args.formulas_only and args.formula_limit and not os.getenv(OCR_KEY):
        parser.error("GEMINI_API_KEY is required for formulas-only")
    app = GitHubApp.from_environment() if args.github_app else None
    if app is not None:
        os.environ.pop(APP_KEY, None)
    archive, compiler = args.archive.resolve(), args.compiler.resolve()
    if not args.formulas_only:
        run(archive, compiler, args.work.resolve(), args.limit,
            full_catalog=args.full_catalog, retry_review=args.retry_review,
            refresh_keywords=args.refresh_keywords, review_only=args.review_only, app=app)
    if not args.refresh_keywords and not args.review_only:
        run_formula_ocr(archive, compiler, args.formula_limit, app=app)
        run_formula_review(archive, compiler, app=app)


if __name__ == "__main__":
    main()
