"""CLI environment: a single .venv, at the root, with the dependencies of requirements.txt."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from core import environment
from core.errors import YTMovieError


class ProjectLayoutTests(unittest.TestCase):
    def test_the_project_root_is_the_folder_with_manage_py(self):
        self.assertTrue((environment.PROJECT_ROOT / "manage.py").is_file())
        self.assertTrue((environment.PROJECT_ROOT / "core").is_dir())

    def test_the_venv_is_at_the_root_and_not_in_core(self):
        self.assertEqual(environment.VENV_DIR, environment.PROJECT_ROOT / ".venv")
        self.assertNotIn("core", environment.VENV_DIR.relative_to(environment.PROJECT_ROOT).parts)
        self.assertEqual(environment.REQUIREMENTS, environment.PROJECT_ROOT / "requirements.txt")

    def test_the_interpreter_path_follows_the_operating_system(self):
        expected = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        self.assertEqual(environment.venv_python(), environment.VENV_DIR / expected)


class RequirementsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "requirements.txt"

    def test_names_are_extracted_without_versions_extras_or_comments(self):
        self.path.write_text(
            "# dépendances\nDjango>=6.1,<6.2\nyt-dlp[default]>=2026.1  # extras\n\n"
            "django_environ==0.12\n-r autre.txt\ngit+https://example.com/x.git\ncurl_cffi\n",
            encoding="utf-8",
        )
        self.assertEqual(environment.required_packages(self.path), ["Django", "yt-dlp", "django_environ", "curl_cffi"])

    def test_the_real_requirements_file_lists_what_the_application_needs(self):
        names = {n.lower().replace("_", "-") for n in environment.required_packages()}
        self.assertTrue({"django", "yt-dlp"} <= names, names)

    def test_a_missing_file_falls_back_to_the_minimum(self):
        self.assertEqual(environment.required_packages(Path(self.tmp.name) / "absent.txt"), ["yt-dlp", "curl_cffi"])

    def test_missing_packages_are_detected_in_a_given_interpreter(self):
        with mock.patch.object(environment, "required_packages", return_value=["Django", "paquet-qui-n-existe-pas"]):
            self.assertEqual(environment.missing_dependencies(Path(sys.executable)), ["paquet-qui-n-existe-pas"])

    def test_an_unusable_interpreter_counts_as_missing_everything(self):
        with mock.patch.object(environment, "required_packages", return_value=["a", "b"]):
            with mock.patch.object(environment.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")):
                self.assertEqual(environment.missing_dependencies(Path("/introuvable/python")), ["a", "b"])


class EnsureEnvironmentTests(unittest.TestCase):
    """Decision table: which interpreter is used, and what gets installed?"""

    VENV_PY = Path("/projet/.venv/bin/python")

    def run_case(self, *, inside_venv, venv_exists, missing_current=(), missing_venv=()):
        calls = mock.Mock()
        venv_py = mock.Mock(spec=Path)
        venv_py.exists.return_value = venv_exists
        venv_py.__str__ = lambda self: str(EnsureEnvironmentTests.VENV_PY)  # pyright: ignore[reportAttributeAccessIssue]

        def missing(py=None):
            return list(missing_venv if py is venv_py or str(py) == str(self.VENV_PY) else missing_current)

        patches = [
            mock.patch.object(environment, "in_project_venv", return_value=inside_venv),
            mock.patch.object(environment, "venv_python", return_value=venv_py),
            mock.patch.object(environment, "missing_dependencies", side_effect=missing),
            mock.patch.object(environment, "create_environment", side_effect=lambda: (calls.create(), venv_py)[1]),
            mock.patch.object(environment, "pip_install", side_effect=lambda py: calls.pip(str(py))),
            mock.patch.object(environment.os, "execv", side_effect=lambda exe, argv: calls.execv(exe, argv)),
            mock.patch.object(environment.os, "name", "posix"),
            mock.patch.object(sys, "argv", ["ytmovie.py", "URL", "-y"]),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        with redirect_stdout(io.StringIO()):
            environment.ensure_environment(Path(__file__))
        return calls

    def test_inside_the_project_venv_with_everything_installed_nothing_happens(self):
        calls = self.run_case(inside_venv=True, venv_exists=True)
        self.assertEqual(calls.mock_calls, [])

    def test_inside_the_project_venv_missing_packages_are_installed_there(self):
        calls = self.run_case(inside_venv=True, venv_exists=True, missing_current=["yt-dlp"])
        calls.pip.assert_called_once_with(sys.executable)
        calls.execv.assert_not_called()

    def test_an_existing_venv_wins_over_the_current_interpreter(self):
        calls = self.run_case(
            inside_venv=False, venv_exists=True
        )  # the current interpreter has everything, but .venv exists
        calls.create.assert_not_called()
        calls.pip.assert_not_called()
        exe, argv = calls.execv.call_args.args
        self.assertEqual(exe, str(self.VENV_PY))
        self.assertEqual(argv, [str(self.VENV_PY), str(Path(__file__).resolve()), "URL", "-y"])

    def test_an_existing_venv_with_missing_packages_is_completed_then_used(self):
        calls = self.run_case(inside_venv=False, venv_exists=True, missing_venv=["Django"])
        calls.pip.assert_called_once_with(str(self.VENV_PY))
        calls.execv.assert_called_once()

    def test_without_venv_a_complete_interpreter_is_used_as_is(self):
        calls = self.run_case(inside_venv=False, venv_exists=False)
        self.assertEqual(calls.mock_calls, [])  # nothing created, nothing relaunched

    def test_without_venv_and_without_packages_the_venv_is_created_and_used(self):
        calls = self.run_case(
            inside_venv=False,
            venv_exists=False,
            missing_current=["Django", "yt-dlp"],
            missing_venv=["Django", "yt-dlp"],
        )
        calls.create.assert_called_once()
        calls.pip.assert_called_once_with(str(self.VENV_PY))
        self.assertEqual(calls.execv.call_args.args[0], str(self.VENV_PY))


class CreateEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.venv = Path(self.tmp.name) / ".venv"
        patch = mock.patch.object(environment, "VENV_DIR", self.venv)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_foreign_venv_is_never_erased(self):
        (self.venv / "Scripts").mkdir(parents=True)  # created on Windows, read from Linux
        (self.venv / "Scripts" / "python.exe").write_text("x")
        with mock.patch.object(environment.os, "name", "posix"), self.assertRaises(YTMovieError) as ctx:
            environment.create_environment()
        self.assertNotIn("--reset", str(ctx.exception), "--reset refuserait : ce n'est pas un venv")
        self.assertIn("vous-même", str(ctx.exception))
        self.assertTrue((self.venv / "Scripts" / "python.exe").exists())

    def test_a_venv_of_another_system_can_be_reset(self):
        (self.venv / "Scripts").mkdir(parents=True)
        (self.venv / "pyvenv.cfg").write_text("home = C:\\Python312")
        with mock.patch.object(environment.os, "name", "posix"), self.assertRaises(YTMovieError) as ctx:
            environment.create_environment()
        self.assertIn("--reset", str(ctx.exception))
        with redirect_stdout(io.StringIO()):
            environment.reset_environment()  # and --reset can delete it
        self.assertFalse(self.venv.exists())

    def test_missing_ensurepip_is_explained_and_creates_nothing(self):
        with (
            mock.patch.object(environment.importlib.util, "find_spec", return_value=None),
            self.assertRaises(YTMovieError) as ctx,
        ):
            environment.create_environment()
        self.assertIn("python3-venv", str(ctx.exception))
        self.assertFalse(self.venv.exists())

    def test_a_failed_creation_leaves_no_half_built_venv(self):
        def broken(path):
            Path(path).mkdir()
            raise RuntimeError("ensurepip a échoué")

        with mock.patch.object(environment.venv, "EnvBuilder") as builder, redirect_stdout(io.StringIO()):
            builder.return_value.create.side_effect = broken
            with self.assertRaises(YTMovieError) as ctx:
                environment.create_environment()
        self.assertIn("ensurepip a échoué", str(ctx.exception))
        self.assertFalse(self.venv.exists())

    def test_an_existing_interpreter_is_returned_without_touching_anything(self):
        python = environment.venv_python()
        python.parent.mkdir(parents=True)
        python.write_text("x")
        self.assertEqual(environment.create_environment(), python)


class ResetEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.venv = Path(self.tmp.name) / ".venv"
        patch = mock.patch.object(environment, "VENV_DIR", self.venv)
        patch.start()
        self.addCleanup(patch.stop)

    def reset(self):
        with redirect_stdout(io.StringIO()) as out:
            environment.reset_environment()
        return out.getvalue()

    def test_nothing_to_delete(self):
        self.assertIn("Aucun environnement", self.reset())

    def test_a_directory_that_is_not_a_venv_is_refused(self):
        self.venv.mkdir()
        (self.venv / "precieux.txt").write_text("à garder")
        with self.assertRaises(YTMovieError):
            self.reset()
        self.assertTrue((self.venv / "precieux.txt").exists())

    def test_a_venv_is_deleted(self):
        self.venv.mkdir()
        (self.venv / "pyvenv.cfg").write_text("home = /usr/bin")
        self.assertIn("supprimé", self.reset())
        self.assertFalse(self.venv.exists())

    def test_it_cannot_delete_the_venv_it_runs_in(self):
        self.venv.mkdir()
        (self.venv / "pyvenv.cfg").write_text("home = /usr/bin")
        with (
            mock.patch.object(environment, "in_project_venv", return_value=True),
            self.assertRaises(YTMovieError) as ctx,
        ):
            self.reset()
        self.assertIn("deactivate", str(ctx.exception))
        self.assertTrue(self.venv.exists())

    def test_it_reminds_to_deactivate_an_active_venv(self):
        self.venv.mkdir()
        (self.venv / "pyvenv.cfg").write_text("home = /usr/bin")
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": str(self.venv)}):
            self.assertIn("deactivate", self.reset())


class PythonVersionTests(unittest.TestCase):
    def test_too_old_python_is_refused_with_the_common_error(self):
        with mock.patch.object(environment.sys, "version_info", (3, 9, 0)), self.assertRaises(YTMovieError) as ctx:
            environment.check_python_version()
        self.assertIn("3.12", str(ctx.exception))

    def test_current_python_is_accepted(self):
        environment.check_python_version()


if __name__ == "__main__":
    unittest.main()
