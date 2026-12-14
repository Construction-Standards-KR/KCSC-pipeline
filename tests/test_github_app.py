import base64
from contextlib import contextmanager
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from github_app import APP_KEY, GitHubApp, GitHubAppError, transport_environment


class GitHubAppTests(unittest.TestCase):
    owner = "Construction-Standards-KR"
    installation = {"id": 7, "account": {"login": owner}, "repository_selection": "selected"}

    def app(self):
        return GitHubApp(self.owner, "Iv1demo", "test-key")

    def test_signs_github_app_claims_using_rs256(self):
        import jwt
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode("ascii")
        signed = GitHubApp(self.owner, "Iv1demo", pem)._jwt()
        claims = jwt.decode(signed, key.public_key(), algorithms=["RS256"], issuer="Iv1demo")
        self.assertLess(claims["iat"], time.time())
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)

    def test_issues_a_scoped_token_and_revokes_it(self):
        app = self.app()
        reply = {"token": "test-token", "permissions": {"contents": "read", "metadata": "read"},
                 "repositories": [{"full_name": f"{self.owner}/KCSC-compiler"}]}
        with patch.object(app, "_jwt", return_value="app-jwt"), patch(
            "github_app.rest", side_effect=[self.installation, reply, None]
        ) as rest:
            with app.token("KCSC-compiler") as token:
                self.assertEqual(token, "test-token")
        self.assertEqual(rest.call_args_list[1].kwargs["json"],
                         {"repositories": ["KCSC-compiler"], "permissions": {"contents": "read"}})
        self.assertEqual(rest.call_args_list[-1].args[1:],
                         ("DELETE", "/installation/token", "test-token", 204))

    def test_rejects_unrestricted_installation_before_issuing_token(self):
        app = self.app()
        with patch.object(app, "_jwt", return_value="app-jwt"), patch(
            "github_app.rest", return_value=self.installation | {"repository_selection": "all"}
        ) as rest:
            with self.assertRaisesRegex(GitHubAppError, "selected repositories"):
                with app.token("KCSC"):
                    self.fail("An unrestricted installation must not issue a token")
        self.assertEqual(rest.call_count, 1)

    def test_sends_no_token_to_the_wrong_archive_remote(self):
        from subprocess import CompletedProcess

        app = self.app()
        with patch.object(app, "token") as mint, patch(
            "github_app.subprocess.run",
            return_value=CompletedProcess("git", 0, stdout="https://github.com/Other/KCSC.git\n"),
        ):
            with self.assertRaisesRegex(GitHubAppError, "remote"):
                app.push(Path("."), {}, dry_run=True)
        mint.assert_not_called()

    def test_push_mints_a_fresh_token_each_time_without_modifying_git_config(self):
        from subprocess import CompletedProcess

        app = self.app()
        issued = []

        @contextmanager
        def one_token(repo):
            issued.append(repo)
            yield f"test-token-{len(issued)}"

        with patch.object(app, "token", side_effect=one_token), patch(
            "github_app.subprocess.run",
            return_value=CompletedProcess("git", 0, stdout=app.remote("KCSC") + "\n"),
        ) as git:
            app.push(Path("."), {APP_KEY: "private", "GIT_TRACE_CURL": "1"}, dry_run=True)
            app.push(Path("."), {APP_KEY: "private", "GIT_TRACE_CURL": "1"})
        self.assertEqual(issued, ["KCSC", "KCSC"])
        self.assertIn("--dry-run", git.call_args_list[1].args[0])
        self.assertNotIn("--dry-run", git.call_args_list[3].args[0])
        for i, call in enumerate(git.call_args_list[1::2], 1):
            self.assertNotIn("test-token", " ".join(call.args[0]))
            self.assertNotIn(APP_KEY, call.kwargs["env"])
            self.assertNotIn("GIT_TRACE_CURL", call.kwargs["env"])
            header = call.kwargs["env"]["GIT_CONFIG_VALUE_3"]
            self.assertEqual(base64.b64decode(header.split()[-1]), f"x-access-token:test-token-{i}".encode())

    def test_public_clone_has_no_authorization_header(self):
        env = transport_environment({"KCSC_API_KEY": "api", "GIT_CONFIG_VALUE_0": "inherited"},
                                    self.app().remote("KCSC"))
        self.assertFalse(any("Authorization" in value for value in env.values()))
        self.assertNotIn("KCSC_API_KEY", env)
        self.assertNotIn("inherited", env.values())
