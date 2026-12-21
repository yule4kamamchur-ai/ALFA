import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from ops import alfa_source_receipt as m

ROOT = Path(__file__).resolve().parent
OLD, NEW, HEAD, T = "a"*40, "b"*40, "d"*40, 2_000_000
ACK = f"To {m.ORIGIN}\n \tHEAD:{m.REF}\t{OLD}..{NEW}\nDone\n".encode()


class NoCredentialLookups(dict):
    def get(self, key, *args):
        if key in {"GH_TOKEN", "GITHUB_TOKEN", "GIT_ASKPASS"}:
            raise AssertionError("credential values must not be requested")
        return super().get(key, *args)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="native-adapter-fixture-", dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "alfa-transport"
        self.gitdir = self.repo / ".git"
        self.gitdir.mkdir(parents=True)
        self.cfg = self.gitdir / "config"
        self.cfg.write_bytes(m.EXPECTED_CONFIG)
        self.ctx = NoCredentialLookups(
            RUNNER_TEMP=str(self.root), GITHUB_REPOSITORY=m.REPO,
            GITHUB_REPOSITORY_ID=m.REPO_ID, GITHUB_REF="refs/heads/main",
            GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_JOB="paper",
            GITHUB_RUN_NUMBER="74", GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID="123",
            GITHUB_WORKFLOW_SHA=HEAD, GITHUB_SHA=HEAD, ALFA_SOURCE_CHECK_RUN_ID="456",
            GITHUB_WORKFLOW_REF=m.REPO+"/.github/workflows/alfa-paper.yml@refs/heads/main",
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
            GIT_TERMINAL_PROMPT="0",
        )
        self.read = Mock(side_effect=self.do_read)
        self.push = Mock(side_effect=self.do_push)
        self.fallback = Mock(return_value=34)
        self.record = Mock()
        self.clock = Mock(return_value=T)
        self.base = [m.GIT, "-C", str(self.repo), "push", "--atomic", "origin", "HEAD:"+m.REF]
        self.positive = [m.GIT, "-C", str(self.repo), "-c", "core.abbrev=40", "push",
                         "--atomic", "--porcelain", "origin", "HEAD:"+m.REF]
        self.out, self.code = ACK, 0

    def do_read(self, repo, *args):
        self.assertEqual(repo, self.repo)
        if args == ("remote", "get-url", "--push", "--all", "origin"):
            return (m.ORIGIN+"\n").encode()
        if args == ("for-each-ref", "--format=%(refname)", "refs/replace"):
            return b""
        if args == ("rev-list", "--parents", "-n", "1", "HEAD"):
            return (NEW+" "+OLD+"\n").encode()
        raise AssertionError(args)

    def do_push(self, args, stdout, check):
        self.assertEqual(args, self.positive)
        self.assertFalse(check)
        self.assertEqual(os.fstat(stdout.fileno()).st_nlink, 0)
        os.write(stdout.fileno(), self.out)
        return SimpleNamespace(returncode=self.code)

    def launch(self, **changes):
        options = dict(env=self.ctx, clock=self.clock, run_number=74, expiry=T+10,
                       git_read=self.read, spawn=self.push, fallback=self.fallback, writer=self.record)
        return m.run(str(self.repo), m.REF, **(options | changes))

    def stock_only(self):
        self.fallback.assert_called_once_with(self.base)
        self.push.assert_not_called()
        self.record.assert_not_called()

    def test_stock_disabled_has_no_preflight(self):
        self.assertEqual(self.launch(run_number=0, expiry=0), 34)
        self.stock_only()
        self.read.assert_not_called()

    def test_normalizes_neither_config_nor_credentials(self):
        self.assertEqual(self.launch(), 0)
        self.push.assert_called_once()
        self.fallback.assert_not_called()
        self.assertEqual(self.record.call_args.args, (
            self.root, {"run_id":"123","attempt":1,"check_run_id":"456","workflow_sha":HEAD}, OLD, NEW))

    def test_other_attempt_is_before_push_fallback(self):
        self.ctx["GITHUB_RUN_ATTEMPT"] = "2"
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_late_accepted_pin_is_not_a_credential_and_denies(self):
        self.assertEqual(self.launch(expiry=T), 34)
        self.stock_only()

    def test_context_needs_current_same_workflow_and_check(self):
        for key, value in [("GITHUB_WORKFLOW_SHA","b"*40),("ALFA_SOURCE_CHECK_RUN_ID",""),
                           ("GITHUB_JOB","other"),("GITHUB_RUN_ID","+123")]:
            with self.subTest(key):
                context=NoCredentialLookups(self.ctx)
                context[key]=value
                self.assertIsNone(m.held_context(context,74,T+10,T))

    def test_proxy_or_vcs_environment_override_left_to_original_path(self):
        self.ctx["https_proxy"] = "synthetic unused"
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_effective_multi_destination_declines_observation(self):
        self.read.side_effect = lambda *_: (m.ORIGIN+"\n"+m.ORIGIN+"\n").encode()
        self.assertEqual(self.launch(), 34)
        self.stock_only()
        self.assertEqual(self.read.call_count, 1)

    def test_alternative_origin_declines_without_second_push(self):
        self.read.side_effect = lambda *_: b"https://example.invalid/synthetic.git\n"
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_altered_mirror_config_declines_before_reading_git(self):
        self.cfg.write_bytes(m.EXPECTED_CONFIG + b"\tmirror = true\n")
        self.assertEqual(self.launch(), 34)
        self.stock_only()
        self.read.assert_not_called()

    def test_noncanonical_same_length_config_declines(self):
        self.cfg.write_bytes(m.EXPECTED_CONFIG.replace(b"filemode", b"fileMode"))
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_other_metadata_indirection_declines(self):
        (self.gitdir / "commondir").write_text(".\n")
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_temp_setup_failure_falls_to_unchanged_push_once(self):
        self.assertEqual(self.launch(temp_file=Mock(side_effect=OSError("fixture"))), 34)
        self.stock_only()

    def test_native_rc_error_not_retried(self):
        self.code = 16
        self.assertEqual(self.launch(), 16)
        self.push.assert_called_once()
        self.fallback.assert_not_called()
        self.record.assert_not_called()

    def test_ambiguous_spawn_never_invokes_stock(self):
        self.push.side_effect=OSError("fixture")
        self.assertEqual(self.launch(), 126)
        self.push.assert_called_once()
        self.fallback.assert_not_called()
        self.record.assert_not_called()

    def test_refusal_noop_or_extra_output_never_gets_receipt(self):
        for change in [ACK.replace(b" \t",b"=\t"), ACK.replace(b" \t",b"!\t"),
                       ACK.replace(OLD.encode(),NEW.encode()), ACK+b"unexpected\n", b"x"*5000]:
            with self.subTest(change=change[:15]):
                self.out=change
                self.assertEqual(self.launch(),0)
                self.record.assert_not_called()
                self.fallback.assert_not_called()
        self.assertEqual(self.push.call_count,5)

    def test_after_spawn_changed_provenance_not_credited(self):
        def moving(*args, **kwargs):
            ret=self.do_push(*args, **kwargs)
            self.cfg.write_bytes(m.EXPECTED_CONFIG+b" ")
            return ret
        self.push.side_effect=moving
        self.assertEqual(self.launch(),0)
        self.push.assert_called_once()
        self.record.assert_not_called()
        self.fallback.assert_not_called()

    def test_expired_by_receipt_gate_no_result_change(self):
        self.clock.side_effect=[T,T+1,T+11]
        self.assertEqual(self.launch(),0)
        self.push.assert_called_once()
        self.record.assert_not_called()

    def test_reporter_failed_but_no_retry(self):
        self.record.side_effect=OSError("fixture")
        self.assertEqual(self.launch(),0)
        self.record.assert_called_once()
        self.push.assert_called_once()
        self.fallback.assert_not_called()

    def test_existing_local_receipt_no_overwrite(self):
        target=self.root/"alfa-source-ack-123-1.json"
        target.write_text("existing\n")
        self.assertEqual(self.launch(writer=m.save_receipt),0)
        self.assertEqual(target.read_text(),"existing\n")
        self.push.assert_called_once()
        self.assertEqual(list(self.root.glob("alfa-source-ack-*")),[target])

    def test_signaled_git_preserves_shell_status_no_second_push(self):
        self.code = -15
        self.assertEqual(self.launch(), 143)
        self.push.assert_called_once()
        self.fallback.assert_not_called()
        self.record.assert_not_called()

    def test_synthetic_stdout_fd_closed_on_success_failure_and_unknown(self):
        opened=[]
        def make_file(**options):
            result=tempfile.TemporaryFile(**options)
            opened.append(result)
            return result
        for status, payload in [(0,ACK),(0,b"unexpected"),(3,b"")]:
            self.code,self.out=status,payload
            self.assertEqual(self.launch(temp_file=make_file),status)
            self.assertTrue(opened[-1].closed)
        self.assertEqual(self.push.call_count,3)
        self.assertEqual(self.record.call_count,1)
        self.fallback.assert_not_called()

    def test_private_local_fixture_receipt_has_only_strict_public_source_identity(self):
        self.assertEqual(self.launch(writer=m.save_receipt),0)
        path=self.root/"alfa-source-ack-123-1.json"
        expected={"kind":"SOURCE_PUSH_ACK_LOCAL_ONLY","before":OLD,"after":NEW,
                  "ref":m.REF,"run_id":"123","attempt":1,"check_run_id":"456","workflow_sha":HEAD}
        self.assertEqual(json.loads(path.read_text()),expected)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)

    def test_fixture_preflight_timeout_is_provably_before_stock_only(self):
        self.read.side_effect = subprocess.TimeoutExpired("fixture", 0.2)
        self.assertEqual(self.launch(), 34)
        self.stock_only()

    def test_offline_native_init_and_effective_read_only_config(self):
        # Real native Git creates repository/remote as stock does, but no network/push.
        empty=self.root/"native"
        self.ctx["RUNNER_TEMP"]=str(empty)
        empty.mkdir()
        repo=empty/"alfa-transport"
        fixed={"PATH":"/usr/bin:/bin","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null",
               "GIT_TERMINAL_PROMPT":"0","HOME":str(empty),"LC_ALL":"C"}
        def local(*args):
            return subprocess.run([m.GIT,*args],check=True,env=fixed,timeout=2,
                                  capture_output=True).stdout
        local("init","--quiet","--initial-branch=alfa-runtime",str(repo))
        local("-C",str(repo),"remote","add","origin",m.ORIGIN)
        for _ in range(2):
            local("-C",str(repo),"-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                  "commit","--allow-empty","-qm","fixture")
        actual=m.guard_repo(str(repo),self.ctx,lambda directory,*args:local("-C",str(directory),*args))
        self.assertEqual(actual[0],repo)
        self.assertEqual((repo/".git"/"config").read_bytes(),m.EXPECTED_CONFIG)
        self.assertEqual(actual[3],local("-C",str(repo),"rev-parse","HEAD").decode().strip())

    def test_exact_off_shell_exercises_native_persist_status_once(self):
        # Executes candidate's real Bash persist case with fake local commands only.
        bin_dir=self.root/"bin"
        bin_dir.mkdir()
        (self.root/"ops").mkdir()
        (self.root/"ops"/"alfa_state_branch.py").write_text("# inert fixture\n")
        (self.root/"ops"/"alfa_source_receipt.py").write_text("raise SystemExit(99)\n")
        fake_gh=bin_dir/"gh"
        fake_gh.write_text(f"#!/bin/sh\nprintf '%s\\n' '{m.REPO}|{m.REPO_ID}|public|false'\n")
        fake_git=bin_dir/"git"
        fake_git.write_text("#!/bin/sh\ncase \"$*\" in\n"
                            "*' remote get-url origin') printf '%s\\n' '"+m.ORIGIN+"';;\n"
                            "*' push '*) printf '%s\\n' \"$*\" >> \"$COUNT_FILE\"; exit 17;;\n"
                            "esac\n")
        for x in (fake_gh,fake_git):
            x.chmod(0o700)
        log=self.root/"calls"
        env={k:v for k,v in self.ctx.items()} | {
            "PATH":str(bin_dir)+":/usr/bin:/bin","GH_TOKEN":"synthetic-no-real-data",
            "ALFA_PERSIST":"true","COUNT_FILE":str(log),
        }
        result=subprocess.run(["/bin/bash",str(ROOT/"ops/alfa_private_git.sh"),"persist"],
                              cwd=self.root,env=env,timeout=2,capture_output=True)
        self.assertEqual(result.returncode,17,result.stderr)
        self.assertEqual(log.read_text().splitlines(),[
            "-C "+str(self.repo)+" push --atomic origin HEAD:"+m.REF])
        self.assertFalse(list(self.root.glob("alfa-git-auth.*")))


if __name__ == "__main__":
    unittest.main()
