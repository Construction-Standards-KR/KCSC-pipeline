"""GitHub App authentication for KCSC compiler checkout and archive publication."""

import argparse
import base64
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import time

import requests


API = "https://api.github.com"
CLI_BRANCH = "main"
APP_KEY = "KCSC_GITHUB_APP_PRIVATE_KEY"
APP_ID = "KCSC_GITHUB_APP_CLIENT_ID"
APP_OWNER = "KCSC_GITHUB_OWNER"
OCR_KEY = "GEMINI_API_KEY"
WORKFLOW_SECRETS = {APP_KEY, OCR_KEY, "KCSC_API_KEY", "BAREUN_API_KEY"}
REPOSITORY_ACCESS = {"KCSC-compiler": "read", "KCSC": "write"}


class GitHubAppError(RuntimeError):
    pass


def git_environment(env):
    clean = {}
    for name, value in env.items():
        key = name.upper()
        if key in WORKFLOW_SECRETS | {
            "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CURL_VERBOSE", "GIT_ASKPASS",
            "SSH_ASKPASS", "GIT_SSL_NO_VERIFY", "GIT_SSL_CAINFO", "GIT_SSL_CAPATH",
        } or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_", "GIT_TRACE")):
            continue
        clean[name] = value
    clean.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return clean


def transport_environment(env, remote, token=None):
    clean = git_environment(env)
    config = [("credential.helper", ""), ("http.followRedirects", "false"), ("http.sslVerify", "true")]
    if token is not None:
        basic = base64.b64encode(("x-access-token:" + token).encode("ascii")).decode("ascii")
        config.append((f"http.{remote}.extraHeader", "Authorization: Basic " + basic))
    clean["GIT_CONFIG_COUNT"] = str(len(config))
    for index, (key, value) in enumerate(config):
        clean[f"GIT_CONFIG_KEY_{index}"] = key
        clean[f"GIT_CONFIG_VALUE_{index}"] = value
    return clean


def rest(session, method, path, bearer, expected, **kwargs):
    headers = {
        "Authorization": "Bearer " + bearer,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
    }
    try:
        response = session.request(method, API + path, headers=headers, timeout=(8, 20),
                                   allow_redirects=False, **kwargs)
        if response.status_code != expected:
            raise GitHubAppError(f"GitHub App {method} {path} returned HTTP {response.status_code}")
        return response.json() if expected != 204 else None
    except requests.RequestException as exc:
        raise GitHubAppError(f"GitHub App request failed ({type(exc).__name__})") from None


class GitHubApp:
    def __init__(self, owner, client_id, private_key):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", owner):
            raise GitHubAppError("Missing or invalid GitHub repository owner")
        if not re.fullmatch(r"[A-Za-z0-9_]+", client_id) or not private_key.strip():
            raise GitHubAppError("GitHub App client ID and private key are required")
        self.owner = owner
        self.client_id = client_id
        self._private_key = private_key

    @classmethod
    def from_environment(cls):
        return cls(os.getenv(APP_OWNER, ""), os.getenv(APP_ID, ""), os.getenv(APP_KEY, ""))

    def _jwt(self):
        import jwt

        now = int(time.time())
        try:
            return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.client_id},
                              self._private_key, algorithm="RS256")
        except (ValueError, TypeError, jwt.InvalidKeyError):
            raise GitHubAppError("GitHub App private key could not sign a JWT") from None

    def remote(self, name):
        if name not in REPOSITORY_ACCESS:
            raise GitHubAppError("Repository is outside the KCSC App scope")
        return f"https://github.com/{self.owner}/{name}.git"

    @contextmanager
    def token(self, name):
        self.remote(name)
        scope = REPOSITORY_ACCESS[name]
        repo = f"{self.owner}/{name}"
        with requests.Session() as session:
            proof = self._jwt()
            installation = rest(session, "GET", f"/repos/{repo}/installation", proof, 200)
            if (installation.get("account", {}).get("login", "").casefold() != self.owner.casefold()
                    or installation.get("repository_selection") != "selected"
                    or type(installation.get("id")) is not int or installation["id"] <= 0):
                raise GitHubAppError("Install the App on selected repositories in the intended organization")
            result = rest(session, "POST", f"/app/installations/{installation['id']}/access_tokens",
                          proof, 201, json={"repositories": [name], "permissions": {"contents": scope}})
            token = result.get("token", "")
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", token):
                raise GitHubAppError("Invalid GitHub App installation token response")
            try:
                permissions = result.get("permissions") or {}
                if permissions.get("contents") != scope or any(
                    permission not in {"contents", "metadata"} or (permission == "metadata" and level != "read")
                    for permission, level in permissions.items()
                ):
                    raise GitHubAppError("GitHub App token did not match the requested Contents permission")
                repos = result.get("repositories")
                if repos is None:
                    repos = rest(session, "GET", "/installation/repositories", token, 200,
                                 params={"per_page": 2}).get("repositories", [])
                if [item.get("full_name", "").casefold() for item in repos] != [repo.casefold()]:
                    raise GitHubAppError("GitHub App token did not match the requested repository scope")
                yield token
            finally:
                try:
                    rest(session, "DELETE", "/installation/token", token, 204)
                except GitHubAppError:
                    print("GitHub App could not confirm token revocation; the token will expire.", flush=True)

    def checkout(self, compiler, archive):
        base = git_environment(os.environ)
        compiler_remote = self.remote("KCSC-compiler")
        with self.token("KCSC-compiler") as token:
            clone(compiler_remote, compiler, transport_environment(base, compiler_remote, token))
        archive_remote = self.remote("KCSC")
        clone(archive_remote, archive, transport_environment(base, archive_remote))

    def push(self, archive, env, *, dry_run=False):
        expected = self.remote("KCSC")
        command = ["git", "remote", "get-url", "--push", "origin"]
        actual = subprocess.run(command, cwd=archive, env=git_environment(env),
                                check=True, text=True, stdout=subprocess.PIPE).stdout.strip()
        if actual.casefold() != expected.casefold():
            raise GitHubAppError("Archive remote does not match the GitHub App owner")
        flags = ["--dry-run"] if dry_run else []
        with self.token("KCSC") as token:
            subprocess.run(["git", "push", *flags, "origin", "HEAD:refs/heads/" + CLI_BRANCH], cwd=archive,
                           env=transport_environment(env, expected, token), check=True)


def clone(url, path, env):
    subprocess.run(["git", "clone", "--depth", "1", "--branch", CLI_BRANCH, "--", url, str(path)],
                   env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    checkout = modes.add_parser("checkout")
    checkout.add_argument("--compiler", type=Path, required=True)
    checkout.add_argument("--archive", type=Path, required=True)
    verify = modes.add_parser("verify")
    verify.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        app = GitHubApp.from_environment()
        if args.mode == "checkout":
            app.checkout(args.compiler.resolve(), args.archive.resolve())
        else:
            app.push(args.archive.resolve(), os.environ, dry_run=True)
            print("GitHub App publication credential verified without writing.")
    except (GitHubAppError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
