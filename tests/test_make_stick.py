#!/usr/bin/env python3
"""Tests for make-stick.py. Never touches a real disk and downloads nothing.

Most tests import make-stick.py and give it a fake command runner (records every command, answers with
canned exit codes and a fake `lsblk`), so the flow, the questions and the safety rules are checked without
running anything. The practice test (root only, with gdisk, exfatprogs, dosfstools, mtools, e2fsprogs)
runs the real `make-stick.py --practice` on a sparse image: real make-usb.sh, rsync, write-tail.sh and
self_test.py, with tiny sample content and a fake boot system build (steps 2 to 5 marked done).

    python3 -m unittest discover -s tests -p 'test_make_stick.py' -v
    sudo venv/bin/python -m unittest discover -s tests -p 'test_make_stick.py' -v   # also the practice run
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("make_stick", REPO / "make-stick.py")
ms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ms)
sys.path.insert(0, str(REPO / "content"))
import stage  # noqa: E402  pylint: disable=wrong-import-position
import progress_log  # noqa: E402  pylint: disable=wrong-import-position

GB = 1000 ** 3
MIB = 1024 ** 2
FOLDERS = ["00-apps", "01-medical", "02-maps", "03-repair", "04-food", "05-wikipedia"]


def disk(name, size_gb, tran="usb", rm=True, model="SanDisk Ultra", serial="S1", children=()):
    return {"name": name, "path": f"/dev/{name}", "size": int(size_gb * GB), "type": "disk", "tran": tran,
            "rm": rm, "vendor": "", "model": model, "serial": serial, "label": None, "partlabel": None,
            "mountpoint": None, "children": list(children)}


def part(name, label=None, partlabel=None, mountpoint=None):
    return {"name": name, "path": f"/dev/{name}", "size": GB, "type": "part", "tran": None, "rm": True,
            "vendor": None, "model": None, "serial": None, "label": label, "partlabel": partlabel,
            "mountpoint": mountpoint}


class FakeRunner:
    """Records commands instead of running them. fail = {regex matching the command: exit code}."""

    def __init__(self, drives=(), fail=None):
        self.root_user = False
        self.cmds = []
        self.inputs = []
        self.drives = list(drives)
        self.fail = fail or {}
        self.blkid = "DEVNAME=/dev/loop7p1\nTYPE=exfat\nPART_ENTRY_NAME=info_partition\n"
        self.background = []
        self.jobs = []
        self.ticket = False

    def sudo(self):
        return ["sudo"]

    @contextlib.contextmanager
    def host_podman(self, log):
        """Step 3's podman service (ContainerRunner.host_podman): recorded as "PODMAN-SERVICE" / "-END"."""
        self.cmds.append("PODMAN-SERVICE")
        try:
            yield
        finally:
            self.cmds.append("PODMAN-SERVICE-END")

    def start_sudo(self, why=""):
        """The password question: recorded in cmds as "ASK-SUDO" (once per run, like Runner)."""
        if not self.ticket:
            self.ticket = True
            self.cmds.append("ASK-SUDO")

    def stop_sudo(self):
        if self.ticket:
            self.ticket = False
            self.cmds.append("FORGET-SUDO")

    def call(self, cmd, root=False, input_text=None, capture=False):
        line = " ".join((["sudo"] if root else []) + [str(c) for c in cmd])
        self.cmds.append(line)
        self.inputs.append(input_text)
        for pattern, rc in self.fail.items():
            if re.search(pattern, line):
                return rc, ""
        if " plan " in line:
            return 0, "Profile total: 70.0 GB of about 93.0 GB usable on the USB.\nStill to download: 25.0 GB (...)\n"
        if "losetup -fP" in line:
            return 0, "/dev/loop7\n"
        if "blkid -p -o export" in line:
            return 0, self.blkid
        return 0, ""

    def start(self, cmd, log, root=False):
        """A background command (the step 5 build): recorded like call(); wait() gives the canned exit code."""
        line = " ".join((["sudo"] if root else []) + [str(c) for c in cmd])
        self.cmds.append(line)
        self.inputs.append(None)
        self.background.append((line, str(log)))
        rc = next((code for pattern, code in self.fail.items() if re.search(pattern, line)), 0)
        job = FakeJob(rc, self, line)
        self.jobs.append(job)
        return job

    def query(self, cmd):
        if cmd[0] == "lsblk":
            return json.dumps({"blockdevices": self.drives})
        return ""


class FakeJob:
    """What FakeRunner.start returns: finished at once with a canned exit code. Records in the runner's
    command list when it was waited for ("wait: <command>") or stopped ("terminate: <command>")."""

    def __init__(self, rc, runner, line):
        self.rc, self.runner, self.line = rc, runner, line
        self.done = False

    def poll(self):
        return self.rc if self.done else None

    def wait(self, timeout=None):
        if not self.done:
            self.runner.cmds.append("wait: " + self.line)
        self.done = True
        return self.rc

    def terminate(self):
        self.runner.cmds.append("terminate: " + self.line)
        self.done = True

    def kill(self):
        self.terminate()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"XDG_CONFIG_HOME": str(self.tmp / "config"), "HOME": str(self.tmp / "home")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("INFO_PREPPER_ROOT", None)
        os.environ.pop("INFO_PREPPER_OUT", None)
        self.root = self.tmp / "build"

    def staging(self, profile="usb128", size=1000):
        content = self.root / "staging" / profile / "info_partition"
        for d in FOLDERS:
            (content / d).mkdir(parents=True, exist_ok=True)
        (content / "01-medical" / "book.pdf").write_bytes(b"x" * size)

    def build(self, argv, runner, answers=""):
        args = ms.parse_args(argv)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(answers)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ms.Build(args, runner).main()
        return rc, out.getvalue() + err.getvalue()

    def state(self):
        return json.loads((self.root / "work" / "make-stick" / "state.json").read_text())

    def mark_done(self, *keys, profile="usb128"):
        f = self.root / "work" / "make-stick" / "state.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"done": {k.format(p=profile): "2026-12-07 01:00" for k in keys}}))


class Basics(Base):
    def test_profiles_match_manifest(self):
        data = stage.load_manifest(REPO / "content" / "manifest.yaml")
        self.assertEqual(list(ms.PROFILES), list(data["profiles"]))

    def test_profile_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ms.parse_args([])

    def test_runner_start_runs_in_the_background_with_a_log(self):
        log = self.tmp / "logs" / "build.log"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            job = ms.Runner().start([sys.executable, "-c", "print('building'); raise SystemExit(3)"], log)
        self.assertEqual(job.wait(), 3)
        self.assertIn("in the background; messages go to", out.getvalue())
        self.assertEqual(log.read_text().strip(), "building")

    def test_build_log_is_outside_the_folder_build_mint_empties(self):
        """DEV's run 2026-12-13: the log was in <out>/phase2/work, which build-mint.sh (as root) empties and
        remakes, so the log was deleted mid-build and the next run got "Permission denied"."""
        text = (REPO / "phase2" / "build-mint.sh").read_text()
        work = re.search(r'^WORK="\$OUT_ROOT/(.+)"$', text, re.M).group(1)
        self.assertIn('clean_dir "$WORK"', text)
        out = self.tmp / "out"
        b = ms.Build.__new__(ms.Build)
        b.out = out
        log = b.build_log()
        self.assertNotIn(out / work, [log, *log.parents])
        # A root-owned phase2/work left by an earlier run (read-only to us) does not stop the log.
        (out / work).mkdir(parents=True)
        (out / work).chmod(0o555)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                job = ms.Runner().start([sys.executable, "-c", "print('built')"], log)
            self.assertEqual(job.wait(), 0)
            self.assertEqual(log.read_text().strip(), "built")
        finally:
            (out / work).chmod(0o755)

    @unittest.skipIf(os.geteuid() == 0, "root can write any folder")
    def test_unwritable_log_folder_names_the_chown_fix(self):
        logs = self.tmp / "logs"
        logs.mkdir()
        logs.chmod(0o555)
        try:
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ms.Failed) as e:
                ms.Runner().start([sys.executable, "-c", "pass"], logs / "build.log")
        finally:
            logs.chmod(0o755)
        self.assertIn("sudo chown -R", str(e.exception))
        self.assertIn(str(logs), str(e.exception))

    def test_tail_rule_matches_stage(self):
        for size in (60, 114, 115, 256, 399, 400, 1000):
            self.assertEqual(ms.reserve_gb(size), stage.phase2_reserve_gb(size), size)

    def test_refuses_root(self):
        with mock.patch.object(ms.os, "geteuid", return_value=0), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("INFO_PREPPER_ALLOW_ROOT", None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(ms.main(["--profile", "usb64", "--dry-run"]), 2)
            self.assertIn("not with sudo", err.getvalue())

    def test_part_path(self):
        self.assertEqual(ms.part_path("/dev/sdb", 1), "/dev/sdb1")
        self.assertEqual(ms.part_path("/dev/loop3", 1), "/dev/loop3p1")
        self.assertEqual(ms.part_path("/dev/nvme0n1", 1), "/dev/nvme0n1p1")


class Root(Base):
    def test_first_run_asks_and_saves_root(self):
        r = FakeRunner(fail={"setup-dev.sh": 1})
        rc, out = self.build(["--profile", "usb128"], r, answers=f"{self.root}\n")
        self.assertEqual(rc, 1)
        self.assertIn(f"Build folder in use (INFO_PREPPER_ROOT): {self.root}", out)
        self.assertIn(f"INFO_PREPPER_ROOT={self.root}", ms.config_file().read_text())

    def test_empty_answer_uses_default(self):
        r = FakeRunner(fail={"setup-dev.sh": 1})
        rc, out = self.build(["--profile", "usb128"], r, answers="\n")
        self.assertIn(str(Path(self.tmp / "home" / "emergency-info-data")), out)
        self.assertEqual(rc, 1)

    def test_saved_root_is_printed_every_run(self):
        ms.write_config(self.root)
        rc, out = self.build(["--profile", "usb128"], FakeRunner(fail={"setup-dev.sh": 1}))
        self.assertEqual(rc, 1)
        self.assertIn(f"Build folder in use (INFO_PREPPER_ROOT): {self.root}   (from {ms.config_file()})", out)

    def test_dry_run_saves_nothing(self):
        rc, out = self.build(["--profile", "usb128", "--dry-run"], FakeRunner(), answers=f"{self.root}\n")
        self.assertEqual(rc, 0, out)
        self.assertFalse(ms.config_file().exists())
        self.assertFalse(self.root.exists())


class DryRun(Base):
    def test_prints_every_step_and_the_drive(self):
        ms.write_config(self.root)
        r = FakeRunner(drives=[disk("sdb", 128), disk("sda", 500, tran="sata", rm=False, serial="X")])
        rc, out = self.build(["--profile", "usb128", "--dry-run"], r)
        self.assertEqual(rc, 0, out)
        for n in range(1, 12):
            self.assertIn(f"Step {n} of 11", out)
        self.assertIn("A real run would ERASE /dev/sdb", out)
        self.assertNotIn("sda", out)                     # internal disks are not even listed
        img = self.root / "images" / f"usb128-{128 * GB}.img"
        self.assertIn(f"truncate -s {128 * GB} {img}", out)          # sized to the drive, to the byte
        self.assertIn("make-usb.sh --yes --allow-loop --staging", out)
        self.assertIn("write-tail.sh", out)
        self.assertIn(f"write_image.py --yes {img} /dev/sdb", out)
        self.assertIn(f"probe_drive.py --yes /dev/sdb   (answers its question with /dev/sdb)", out)
        self.assertIn("--device /dev/sdb --quick", out)
        self.assertNotIn("make-usb.sh --yes --staging", out)         # the drive itself is never formatted
        self.assertFalse(img.exists())
        # Only the read-only workstation check ran; no command that changes anything.
        self.assertEqual([c for c in r.cmds], [f"bash {REPO}/setup-dev.sh"])
        self.assertFalse((self.root / "work").exists())

    def test_missing_tools_do_not_stop_a_dry_run(self):
        ms.write_config(self.root)
        rc, out = self.build(["--profile", "usb128", "--dry-run"], FakeRunner(fail={"setup-dev": 1}))
        self.assertEqual(rc, 0)
        self.assertIn("A real run would stop here: tools are missing", out)
        self.assertIn("Step 11 of 11", out)

    def test_no_drive_plugged_in(self):
        ms.write_config(self.root)
        rc, out = self.build(["--profile", "usb128", "--dry-run"], FakeRunner())
        self.assertEqual(rc, 0)
        self.assertIn("A real run would stop here: no USB drive big enough", out)


class Flow(Base):
    def setUp(self):
        super().setUp()
        ms.write_config(self.root)

    def test_download_asks_first_and_no_means_nothing_downloaded(self):
        r = FakeRunner()
        rc, out = self.build(["--profile", "usb128"], r, answers="n\n")
        self.assertEqual(rc, 1)
        self.assertIn("To download: 28.0 GB (content plus the 3 GB Linux Mint ISO)", out)
        self.assertIn("at 50 Mbit/s", out)
        self.assertIn("stopped at your answer", out)
        self.assertFalse(any(" download --profile" in c or "--download-only" in c for c in r.cmds), r.cmds)

    def test_small_download_does_not_ask(self):
        """DEV 2026-12-16: "To download: 87 MB ... Continue? y/n" was one question too many. At or under
        --ask-above (default 20 GB) step 3 shows the size and goes on; 0 always asks."""
        def plan(gb):
            return lambda self: (0, f"Still to download: {gb}")
        (self.root / "phase2" / "cache").mkdir(parents=True)
        (self.root / "phase2" / "cache" / "linuxmint-22.3-xfce-64bit.iso.done").touch()
        r = FakeRunner(drives=[disk("sdb", 128)], fail={"stage.py .* download": 1})
        with mock.patch.object(ms.Build, "download_plan", plan("87 MB")):
            rc, out = self.build(["--profile", "usb128"], r, answers="sdb\n")
        self.assertIn("To download: 87 MB (content). Time: under 1 min at 50 Mbit/s, under 1 min at 200 Mbit/s", out)
        self.assertIn("Stopping is safe", out)
        self.assertNotIn("Continue? y/n", out)
        self.assertIn("Not asking: 20 GB or less", out)
        self.assertEqual(sum(" download --profile" in c for c in r.cmds), 1, r.cmds)   # went on to download
        for argv, size, asked in ((["--ask-above", "0"], "87 MB", True), ([], "20.0 GB", False),
                                  ([], "20.1 GB", True), (["--ask-above", "50"], "30.0 GB", False)):
            with mock.patch.object(ms.Build, "download_plan", plan(size)):
                rc, out = self.build(["--profile", "usb128", *argv], FakeRunner(), answers="n\n")
            self.assertEqual("Continue? y/n" in out, asked, (argv, size, out))
            if asked:
                self.assertIn("stopped at your answer", out)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            ms.parse_args(["--profile", "usb128", "--ask-above", "-1"])

    def test_time_estimate_never_says_0_min(self):
        self.assertEqual(ms.hours(87e6, 200), "under 1 min")
        self.assertEqual(ms.hours(87e6, 50), "under 1 min")
        self.assertEqual(ms.hours(1e9, 50), "about 3 min")
        self.assertEqual(ms.hours(28 * ms.GB, 50), "about 1.2 h")

    def test_refused_lookup_offers_guide_then_plans_again(self):
        # ncvec.org refused stage.py at DEV's home (2026-12-07): make-stick stopped and he had to know to run
        # `guide` by hand. Now it offers guide, plans again, and goes on once the files are in place.
        class Refused(FakeRunner):
            def call(self, cmd, root=False, input_text=None, capture=False):
                line = " ".join(str(c) for c in cmd)
                if " plan " in line and not any(" guide " in c for c in self.cmds):
                    self.cmds.append(line)
                    return 1, "  FAIL rep-ncvec-pools: could not fetch x (curl exit 22, HTTP 403)\n"
                return super().call(cmd, root, input_text, capture)
        r = Refused()
        rc, out = self.build(["--profile", "usb128"], r, answers="y\nn\n")
        self.assertIn("FAIL rep-ncvec-pools", out)
        self.assertIn("Fetch them in your browser now? y/n", out)
        self.assertTrue(any(" guide --profile usb128" in c for c in r.cmds), r.cmds)
        self.assertEqual(sum(" plan " in c for c in r.cmds), 2)
        self.assertIn("To download: 28.0 GB", out)          # planned again and reached the y/n question
        self.assertIn("stopped at your answer", out)
        r2 = Refused()                                       # "n": stops as before, with the guide command
        rc, out = self.build(["--profile", "usb128"], r2, answers="n\n")
        self.assertEqual(rc, 1)
        self.assertIn("some files could not be looked up", out)
        self.assertFalse(any(" guide " in c for c in r2.cmds))

    def test_failure_prints_resume_and_rerun_skips_done_steps(self):
        self.staging()
        r = FakeRunner(drives=[disk("sdb", 128)], fail={r"build-mint.sh --root \S+$": 1})
        rc, out = self.build(["--profile", "usb128"], r, answers="y\nsdb\n")
        self.assertEqual(rc, 1)
        self.assertIn("FAILED at step 5 (Boot system)", out)
        self.assertIn("To carry on (finished steps are skipped):  ./make-stick.py --profile usb128", out)
        build = [line for line, _log in r.background if "build-mint.sh" in line]
        self.assertEqual(len(build), 1, r.cmds)
        self.assertTrue(build[0].startswith("sudo bash ") and "build-mint.sh" in build[0])   # runs as root
        self.assertIn("wait: " + build[0], r.cmds)           # step 8 waited for the background build
        self.assertFalse(any("write-tail.sh" in c or "write_image.py" in c for c in r.cmds), r.cmds)
        self.assertEqual(r.cmds[-1], "FORGET-SUDO")      # the ticket is dropped on a failure too
        done = self.state()["done"]
        self.assertEqual(sorted(done), ["download:usb128", "stage:usb128", "tools"])   # build not marked done
        # DEV A1 2026-12-11: step 4 no longer re-reads every download (step 9 checks the copied files).
        self.assertTrue(any(" link --profile usb128" in c for c in r.cmds))
        self.assertFalse(any(" verify " in c for c in r.cmds), r.cmds)
        # Second run: steps 2 to 4 are skipped; it stops at the drive question (no drive plugged in).
        r2 = FakeRunner()
        rc, out = self.build(["--profile", "usb128"], r2)
        self.assertEqual(rc, 1)
        for n in (2, 3):
            self.assertRegex(out, rf"Step {n} of 11: .*skipped")
        self.assertFalse(any("setup-dev" in c or "stage.py" in c for c in r2.cmds), r2.cmds)
        self.assertIn("FAILED at step 6", out)          # the drive question now comes before step 4
        self.assertIn("no USB drive big enough", out)

    def test_wrong_name_cancels_and_nothing_is_erased(self):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=[disk("sdb", 128)])
        rc, out = self.build(["--profile", "usb128"], r, answers="sdc\n")
        self.assertEqual(rc, 1)
        self.assertIn("cancelled. Nothing was changed.", out)
        self.assertFalse(any("make-usb" in c for c in r.cmds))

    def backup_disk(self):
        p = part("sdb1", label="Backup", mountpoint="/media/dev/Backup")
        p.update(fstype="ext4", fsused=str(812 * GB))
        return disk("sdb", 1000, model="WD Elements 25A3", serial="wd", children=[p])

    def test_drive_with_data_needs_its_model_name_typed(self):
        """DEV A1 2026-12-21: a drive that is not empty and not an EMERGENCY drive (a backup disk plugged in by
        mistake) shows what is on it, and typing just its name (sdb) cancels."""
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=[self.backup_disk()])
        rc, out = self.build(["--profile", "usb128"], r, answers="sdb\n")
        self.assertEqual(rc, 1)
        self.assertIn("sdb is not empty and not an EMERGENCY drive", out)
        self.assertIn('sdb1: ext4 "Backup", 1.0 GB, 812.0 GB used, mounted at /media/dev/Backup', out)
        self.assertIn("Type the drive's model name (WD Elements 25A3)", out)
        self.assertIn("cancelled. Nothing was changed.", out)
        self.assertFalse(any("probe_drive" in c or "udisksctl" in c or "umount" in c for c in r.cmds), r.cmds)

    def test_drive_with_data_goes_on_with_its_model_name(self):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=[self.backup_disk()])
        rc, out = self.build(["--profile", "usb128"], r, answers="wd elements  25a3\n")
        self.assertNotIn("cancelled", out)
        self.assertTrue(any("probe_drive" in c for c in r.cmds), out)

    def test_holds_data_rules(self):
        self.assertFalse(ms.holds_data({"labels": [], "partlabels": [], "parts": [], "fstype": ""}))
        self.assertTrue(ms.holds_data({"labels": [], "partlabels": [], "parts": [], "fstype": "vfat"}))
        self.assertTrue(ms.holds_data({"labels": ["Backup"], "partlabels": [], "parts": [{"name": "sdb1"}],
                                       "fstype": ""}))
        self.assertFalse(ms.holds_data({"labels": ["EMERGENCY"], "partlabels": ["info_partition"],
                                        "parts": [{"name": "sdb1"}], "fstype": ""}))

    def test_drive_list_rules(self):
        self.staging(size=10)
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        drives = [disk("sda", 500, tran="sata", rm=False, serial="int"),
                  disk("sdb", 32, serial="small"),
                  disk("sdc", 128, serial="sys", children=[part("sdc1", mountpoint="/")]),
                  disk("sdd", 128, serial="good", children=[part("sdd1", label="EMERGENCY",
                                                                partlabel="info_partition")]),
                  disk("sde", 256, serial="good2", tran="", rm=True)]
        r = FakeRunner(drives=drives)
        rc, out = self.build(["--profile", "usb128"], r, answers="1\nnope\n")
        self.assertEqual(rc, 1)
        self.assertNotIn("sda", out)
        self.assertIn("not offered: sdb", out)
        self.assertIn("not offered: sdc", out)
        self.assertIn("holds /", out)
        self.assertIn("1) sdd", out)
        self.assertIn("2) sde", out)
        self.assertIn("sdd is ALREADY an emergency-info EMERGENCY drive", out)

    def test_profile_too_big_for_drive(self):
        self.staging(profile="usb256")
        self.mark_done("tools", "download:{p}", "stage:{p}", "build", profile="usb256")
        with mock.patch.object(ms, "tree_bytes", return_value=200 * GB):
            rc, out = self.build(["--profile", "usb256"], FakeRunner(drives=[disk("sdb", 128)]))
        self.assertEqual(rc, 1)
        self.assertIn("too small for this profile", out)

    def run_to_end(self, fail=None, answers="sdb\n"):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=[disk("sdb", 128)], fail=fail)
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128"], r, answers=answers)
        return rc, out, r

    def test_desktop_mounted_partitions_are_unmounted_before_probe_and_write(self):
        """DEV 2026-12-20: the desktop had mounted the stick's partitions and step 6 stopped ("could not test
        /dev/sdf"). The picked drive's mounted partitions are unmounted first (umount as root; never Eject)."""
        with mock.patch.object(ms, "mounted_parts", lambda dev: ["/dev/sdb1", "/dev/sdb3"] if dev == "/dev/sdb" else []):
            rc, out, r = self.run_to_end()
        self.assertEqual(rc, 0, out)
        self.assertIn("/dev/sdb3 is mounted (the desktop does that", out)
        probe = next(i for i, c in enumerate(r.cmds) if "probe_drive.py" in c)
        write = next(i for i, c in enumerate(r.cmds) if "write_image.py" in c)
        um = [i for i, c in enumerate(r.cmds) if c in ("sudo umount /dev/sdb1", "sudo umount /dev/sdb3")]
        self.assertEqual(len(um), 4, r.cmds)                  # before the probe and again before the write
        self.assertLess(um[1], probe)
        self.assertLess(um[3], write)
        self.assertLess(probe, um[2])

    def test_mounted_parts_reads_the_mount_table(self):
        mounts = Path(self.root) / "mounts"
        mounts.parent.mkdir(parents=True, exist_ok=True)
        mounts.write_text("/dev/sdb1 /media/u/EMERGENCY exfat rw 0 0\n/dev/sdb3 /media/u/prepper_live ext4 rw 0 0\n"
                          "/dev/sdb10 /x ext4 rw 0 0\n/dev/sdbb1 /y ext4 rw 0 0\n/dev/sda1 / ext4 rw 0 0\n"
                          "/dev/sdb /z ext4 rw 0 0\n/dev/nvme0n1p2 /n ext4 rw 0 0\n")
        self.assertEqual(ms.mounted_parts("/dev/sdb", str(mounts)), ["/dev/sdb1", "/dev/sdb3", "/dev/sdb10"])
        self.assertEqual(ms.mounted_parts("/dev/nvme0n1", str(mounts)), ["/dev/nvme0n1p2"])
        self.assertEqual(ms.mounted_parts("/dev/sdb", str(mounts) + ".missing"), [])

    def test_unmount_failure_stops_with_the_command_to_run(self):
        with mock.patch.object(ms, "mounted_parts", lambda dev: ["/dev/sdb1"] if dev == "/dev/sdb" else []):
            rc, out, r = self.run_to_end(fail={r"umount /dev/sdb1": 32})
        self.assertNotEqual(rc, 0)
        self.assertIn("could not unmount /dev/sdb1", out)
        self.assertIn("udisksctl unmount -b /dev/sdb1", out)
        self.assertFalse(any("probe_drive.py" in c for c in r.cmds), r.cmds)

    def test_whole_drive_flow_and_pass(self):
        """DEV A1 2026-12-11: the image (exactly the drive's size) is made and checked first; the drive is
        written once, from the image, and then checked."""
        rc, out, r = self.run_to_end()
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS: drive sdb (SanDisk Ultra, 128 GB) is ready (profile usb128).", out)
        img = self.root / "images" / f"usb128-{128 * GB}.img"
        joined = "\n".join(r.cmds)
        order = [f"losetup -fP --show {img}", "make-usb.sh --yes --allow-loop --staging", "rsync -rtL --delete",
                 "write-tail.sh --root " + str(self.root) + " --yes --allow-loop /dev/loop7",
                 "self_test.py --staging", "--device /dev/loop7",
                 "write-tail.sh --root " + str(self.root) + " --check --allow-loop /dev/loop7",
                 "losetup -d /dev/loop7", f"write_image.py --yes {img} /dev/sdb",
                 "partx -u /dev/sdb", "--device /dev/sdb --quick",
                 "write-tail.sh --root " + str(self.root) + " --check /dev/sdb"]
        pos = [joined.find(o) for o in order]
        self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), (pos, joined))
        probe = [c for c in r.cmds if "probe_drive.py" in c]
        self.assertEqual(probe, [f"sudo {sys.executable} {ms.REPO / 'usb' / 'probe_drive.py'} --yes /dev/sdb"])
        self.assertLess(r.cmds.index(probe[0]), next(i for i, c in enumerate(r.cmds) if "losetup" in c))
        writes_to_sdb = [c for c in r.cmds if "/dev/sdb" in c and "--check" not in c and "--device" not in c
                         and "partx" not in c and c not in probe]   # the probe puts back what it wrote
        self.assertEqual(len(writes_to_sdb), 1, writes_to_sdb)          # only write_image.py writes the drive
        self.assertTrue(writes_to_sdb[0].startswith("sudo "))
        self.assertIn("/dev/sdb\n", r.inputs)          # the typed name is passed on to write_image.py's question
        self.assertNotIn("--replace", joined)
        self.assertEqual(img.stat().st_size, 128 * GB)                  # to the byte
        self.assertLess(img.stat().st_blocks * 512, 10 ** 6)            # sparse
        self.assertTrue(img.with_suffix(".json").exists())              # kept for the next drive of this size
        self.assertIn("Drive image kept for the next usb128 drive of exactly this size", out)
        self.assertEqual(self.state(), {"done": {}})    # the next run starts fresh

    def test_failed_image_check_never_writes_the_drive(self):
        rc, out, r = self.run_to_end(fail={"--device /dev/loop7": 1})
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: the drive image did NOT pass the checks above. /dev/sdb was not written.", out)
        self.assertFalse(any("write_image.py" in c or ("/dev/sdb" in c and "probe_drive.py" not in c)
                             for c in r.cmds), r.cmds)
        self.assertFalse((self.root / "images" / f"usb128-{128 * GB}.json").exists())   # next run: new image
        self.assertNotIn("stick", self.state())

    def test_failed_tail_in_image_leaves_the_drive_alone_and_resumes(self):
        rc, out, r = self.run_to_end(fail={r"write-tail.sh --root \S+ --yes": 1})
        self.assertEqual(rc, 1)
        self.assertIn("FAILED at step 8", out)
        self.assertIn("The USB drive was not changed", out)
        self.assertFalse(any("/dev/sdb" in c and "probe_drive.py" not in c for c in r.cmds), r.cmds)
        rc, out, r = self.run_to_end()
        self.assertEqual(rc, 0, out)
        joined = "\n".join(r.cmds)
        self.assertNotIn("make-usb.sh", joined)         # the image is kept, not formatted again
        self.assertIn("--replace", joined)

    def test_fake_drive_stops_before_the_long_part(self):
        """DEV A33 2026-12-13: usb/probe_drive.py runs right after the drive is picked; a fake drive (exit 1)
        stops the run at step 6, before the image is made, and the next run asks for a drive again."""
        self.staging()
        self.mark_done("tools", "stage:{p}")
        r = FakeRunner(drives=[disk("sdb", 128)], fail={"probe_drive.py": 1})
        rc, out = self.build(["--profile", "usb128"], r, answers="y\nsdb\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("FAILED at step 6 (Choose the USB drive)", out)
        self.assertIn("did not keep what was written to it: it is fake (smaller than it says) or damaged", out)
        self.assertIn("To carry on (finished steps are skipped):  ./make-stick.py --profile usb128", out)
        self.assertIn("/dev/sdb\n", r.inputs)                  # the typed name answers the probe's question
        for never in (" download --profile", "build-mint.sh", "losetup", "make-usb", "write_image"):
            self.assertFalse(any(never in c for c in r.cmds), (never, r.cmds))
        self.assertNotIn("stick", self.state())
        self.assertEqual(r.cmds[-1], "FORGET-SUDO")
        rc, out = self.build(["--profile", "usb128"], FakeRunner(drives=[disk("sdb", 128)], fail={"probe_drive.py": 2}),
                             answers="y\nsdb\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("the fake-drive check could not test /dev/sdb (exit code 2)", out)

    def test_failed_write_is_not_finished_and_is_written_again(self):
        rc, out, _r = self.run_to_end(fail={"write_image.py": 1})
        self.assertEqual(rc, 1)
        self.assertIn("FAILED at step 10", out)
        self.assertIn("do not use it yet", out)
        self.assertEqual(self.state()["stick"]["done"], [])
        rc, out, r = self.run_to_end()
        self.assertEqual(rc, 0, out)
        self.assertFalse(any("make-usb.sh" in c for c in r.cmds), r.cmds)   # same image, only changes copied
        self.assertTrue(any("write_image.py" in c for c in r.cmds))

    def test_written_drive_carries_on_at_step_11(self):
        self.staging()
        f = self.root / "work" / "make-stick" / "state.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"done": {k: "x" for k in ("tools", "download:usb128", "stage:usb128", "build")},
                                 "stick": {"profile": "usb128", "dev": "/dev/sdb", "serial": "S1", "size": 128 * GB,
                                           "model": "SanDisk Ultra", "done": ["written"]}}))
        r = FakeRunner(drives=[disk("sdb", 128)])
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128"], r, answers="y\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("only step 11 is left", out)
        self.assertFalse(any("probe_drive.py" in c for c in r.cmds), r.cmds)   # not probed again once written
        joined = "\n".join(r.cmds)
        for step_cmd in ("make-usb.sh", "rsync", "--yes", "write_image.py", "losetup"):
            self.assertNotIn(step_cmd, joined)
        self.assertIn("--device /dev/sdb --quick", joined)

    def test_failed_drive_check_is_fail_with_drive_name(self):
        rc, out, _r = self.run_to_end(fail={"--device /dev/sdb": 1})
        self.assertEqual(rc, 1)
        self.assertIn("FAIL: drive sdb (SanDisk Ultra, 128 GB) did NOT pass", out)
        self.assertNotIn("stick", self.state())

    def test_second_drive_of_the_same_size_reuses_the_image_another_size_gets_its_own(self):
        _rc, _out, r = self.run_to_end()
        img = self.root / "images" / f"usb128-{128 * GB}.img"
        self.assertTrue(any(f"write_image.py --yes {img} /dev/sdb" in c for c in r.cmds), r.cmds)   # a full write
        self.assertEqual(json.loads(img.with_suffix(".json").read_text())["written_to"], ["S1"])
        rc, out, r = self.run_to_end()
        self.assertEqual(rc, 0, out)
        self.assertFalse(any("make-usb.sh" in c for c in r.cmds), r.cmds)
        self.assertIn("image kept: not erased; copying only what changed", out)
        # DEV A1 2026-12-11: the same drive (serial S1) again: only the pieces that differ are written.
        self.assertTrue(any(f"write_image.py --yes --compare {img} /dev/sdb" in c for c in r.cmds), r.cmds)
        self.assertIn("only the pieces that\nchanged are written", out)
        self.assertEqual(json.loads(img.with_suffix(".json").read_text())["written_to"], ["S1"])
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=[disk("sdc", 123.6, serial="S2")])
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128"], r, answers="sdc\n")
        self.assertEqual(rc, 0, out)
        other = self.root / "images" / "usb128-123600000000.img"
        self.assertEqual(other.stat().st_size, 123600000000)
        self.assertFalse(any("--compare" in c for c in r.cmds), r.cmds)    # another drive: a plain write
        self.assertTrue(any("make-usb.sh" in c for c in r.cmds), r.cmds)
        self.assertIn(f"Also kept, for another drive size: usb128-{128 * GB}.img", out)

    def test_drive_with_4k_sectors_is_refused(self):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        d = disk("sdb", 128)
        d["log-sec"] = 4096
        r = FakeRunner(drives=[d])
        rc, out = self.build(["--profile", "usb128"], r, answers="sdb\n")
        self.assertEqual(rc, 1)
        self.assertIn("uses 4096-byte sectors", out)
        self.assertFalse(any("losetup" in c for c in r.cmds))

    def test_output_folder_without_sparse_files_is_refused(self):
        with mock.patch.object(ms, "fs_type", lambda path: "exfat"):
            rc, out, r = self.run_to_end()
        self.assertEqual(rc, 1)
        self.assertIn("cannot hold sparse files", out)
        self.assertFalse(any("losetup" in c for c in r.cmds))
        self.assertFalse((self.root / "images" / f"usb128-{128 * GB}.img").exists())

    def test_practice_uses_loop_and_allow_loop(self):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner()
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128", "--practice"], r)
        self.assertEqual(rc, 0, out)
        joined = "\n".join(r.cmds)
        self.assertIn("losetup -fP --show", joined)
        self.assertIn("make-usb.sh --yes --allow-loop", joined)
        self.assertIn("--allow-loop /dev/loop7", joined)
        self.assertIn("losetup -d /dev/loop7", joined)
        self.assertTrue((self.root / "work" / "make-stick" / "practice-usb128.img").exists())   # kept (DEV A2)


class Overnight(Base):
    """DEV A1 2026-12-11 (overnight runs): every question (download y/n, drive, sudo password) comes before the downloads; the
    password is asked once, sudo's ticket is renewed by the run and forgotten when it ends; steps 1 to 4 run
    nothing as root."""

    def setUp(self):
        super().setUp()
        ms.write_config(self.root)
        self.staging()

    def run_all(self, runner, answers="y\nsdb\n"):
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            return self.build(["--profile", "usb128"], runner, answers=answers)

    def test_questions_first_then_no_root_until_step_5_then_ticket_forgotten(self):
        r = FakeRunner(drives=[disk("sdb", 128)])
        rc, out = self.run_all(r)
        self.assertEqual(rc, 0, out)
        cmds = r.cmds
        self.assertEqual(cmds.count("ASK-SUDO"), 1, cmds)
        ask, dl = cmds.index("ASK-SUDO"), next(i for i, c in enumerate(cmds) if " download --profile" in c)
        self.assertLess(ask, dl)                                   # password before the long part
        self.assertLess(out.index("Type the drive's name"), out.index("=== Step 3 of 11: Downloads (downloading)"))
        first_root = next(i for i, c in enumerate(cmds) if c.startswith("sudo ") and "probe_drive.py" not in c)
        self.assertIn("build-mint.sh", cmds[first_root])           # steps 1 to 4: nothing as root
        probe = next(i for i, c in enumerate(cmds) if c.startswith("sudo ") and "probe_drive.py" in c)
        self.assertTrue(ask < probe < dl)                          # but step 6's fake-drive check, asked early
        self.assertGreater(first_root, max(i for i, c in enumerate(cmds) if "stage.py" in c and not c.startswith("wait: ")))
        self.assertFalse(any("--download-only" in c for c in cmds), cmds)
        self.assertEqual(cmds[-1], "FORGET-SUDO")
        self.assertIn("checking it is still the same drive", out)
        self.assertIn("PASS: drive sdb", out)

    def test_cancel_at_the_drive_question_downloads_nothing(self):
        r = FakeRunner(drives=[disk("sdb", 128)])
        rc, out = self.run_all(r, answers="y\nsdc\n")
        self.assertEqual(rc, 1)
        self.assertIn("cancelled. Nothing was changed.", out)
        self.assertFalse(any(" download --profile" in c for c in r.cmds), r.cmds)
        self.assertNotIn("ASK-SUDO", r.cmds)

    def unplug_during_download(self, replacement):
        class Unplug(FakeRunner):
            def call(self, cmd, root=False, input_text=None, capture=False):
                if " download --profile" in " ".join(str(c) for c in cmd):
                    self.drives = list(replacement)
                return super().call(cmd, root, input_text, capture)
        return Unplug(drives=[disk("sdb", 128)])

    def test_drive_gone_after_downloads_erases_nothing(self):
        # Another stick in the same place (other serial number) is not the one that was confirmed.
        r = self.unplug_during_download([disk("sdb", 128, serial="OTHER")])
        rc, out = self.run_all(r)
        self.assertEqual(rc, 1)
        self.assertIn("FAILED at step 6", out)
        self.assertIn("is not plugged in now", out)
        self.assertFalse(any("make-usb" in c or "losetup" in c or "write_image" in c for c in r.cmds), r.cmds)
        self.assertNotIn("stick", self.state())                    # the next run asks for the drive again
        self.assertEqual(r.cmds[-1], "FORGET-SUDO")

    def test_same_drive_with_a_new_name_is_used(self):
        r = self.unplug_during_download([disk("sdc", 128)])
        rc, out = self.run_all(r)
        self.assertEqual(rc, 0, out)
        self.assertIn("It is now /dev/sdc (was /dev/sdb)", out)
        wr = [c for c in r.cmds if "write_image.py" in c]
        self.assertTrue(wr and wr[0].endswith(" /dev/sdc"), wr)
        self.assertIn("/dev/sdc\n", r.inputs)
        self.assertFalse(any(" /dev/sdb" in c and "probe_drive.py" not in c for c in r.cmds), r.cmds)

    def test_drive_now_holding_a_system_folder_is_refused(self):
        r = self.unplug_during_download([disk("sdb", 128, children=[part("sdb1", mountpoint="/home")])])
        rc, out = self.run_all(r)
        self.assertEqual(rc, 1)
        self.assertIn("can no longer be used: holds /home", out)
        self.assertFalse(any("make-usb" in c or "write_image" in c for c in r.cmds), r.cmds)

    def test_stopped_with_ctrl_c_forgets_the_ticket(self):
        class Interrupt(FakeRunner):
            def call(self, cmd, root=False, input_text=None, capture=False):
                if " download --profile" in " ".join(str(c) for c in cmd):
                    raise KeyboardInterrupt
                return super().call(cmd, root, input_text, capture)
        r = Interrupt(drives=[disk("sdb", 128)])
        rc, out = self.run_all(r)
        self.assertEqual(rc, 130)
        self.assertEqual(r.cmds[-1], "FORGET-SUDO")

    def test_practice_asks_no_drive_question(self):
        r = FakeRunner()
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128", "--practice"], r, answers="y\n")
        self.assertEqual(rc, 0, out)
        self.assertLess(r.cmds.index("ASK-SUDO"), next(i for i, c in enumerate(r.cmds) if " download --profile" in c))
        self.assertNotIn("asked now", out)


class SudoTicket(unittest.TestCase):
    """The real Runner's ticket keeper, with subprocess.run replaced (no real sudo)."""

    def runner(self, rc_v=0):
        calls = []

        def fake_run(cmd, **_kw):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, rc_v if cmd == ["sudo", "-v"] else 0)
        r = ms.Runner()
        r.root_user = False
        return r, calls, fake_run

    def test_asks_once_renews_without_asking_then_forgets(self):
        r, calls, fake_run = self.runner()
        with mock.patch.object(ms.subprocess, "run", fake_run), mock.patch.object(ms, "KEEPALIVE_SECONDS", 0.02), \
                contextlib.redirect_stdout(io.StringIO()):
            r.start_sudo()
            r.start_sudo()                                       # a second ask does nothing
            deadline = ms.time.time() + 5
            while sum(c == ["sudo", "-n", "-v"] for c in calls) < 3 and ms.time.time() < deadline:
                ms.time.sleep(0.01)
            r.stop_sudo()
            n = len(calls)
            ms.time.sleep(0.1)
        self.assertEqual(calls[0], ["sudo", "-v"])
        self.assertEqual(calls.count(["sudo", "-v"]), 1)
        self.assertGreaterEqual(calls.count(["sudo", "-n", "-v"]), 3)   # -n: renewing never asks
        self.assertEqual(calls[-1], ["sudo", "-k"])                       # forgotten at the end
        self.assertEqual(len(calls), n)                                   # and no renewing after that
        self.assertIsNone(r.keepalive)

    def test_wrong_password_fails_and_keeps_nothing_running(self):
        r, calls, fake_run = self.runner(rc_v=1)
        with mock.patch.object(ms.subprocess, "run", fake_run), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(ms.Failed):
            r.start_sudo()
        self.assertIsNone(r.keepalive)
        self.assertEqual(calls, [["sudo", "-v"]])

    def test_root_user_is_never_asked(self):
        r, calls, fake_run = self.runner()
        r.root_user = True
        with mock.patch.object(ms.subprocess, "run", fake_run):
            r.start_sudo()
            r.stop_sudo()
        self.assertEqual(calls, [])


class OutFolder(Base):
    """--out / INFO_PREPPER_OUT: boot system build and practice image in another folder (DEV 2026-12-09)."""

    def setUp(self):
        super().setUp()
        ms.write_config(self.root)
        self.out = self.tmp / "other-disk" / "out"

    def practice(self, argv=(), fail=None, done=("tools", "download:{p}", "stage:{p}", "build")):
        if not getattr(self, "keep_env", False):      # step 1 exports both folders; a new run starts clean
            os.environ.pop("INFO_PREPPER_ROOT", None)
            os.environ.pop("INFO_PREPPER_OUT", None)
        self.staging()
        self.mark_done(*done)
        r = FakeRunner(fail=fail)
        seen = {}

        def fake_mount(build, dev, readonly=False):
            seen["img"] = build.image
            seen["img_exists"] = build.image.exists()
            return "/mnt/x"
        with mock.patch.object(ms.Build, "mount_p1", fake_mount), \
                mock.patch.object(ms.Build, "check_boot_tools", lambda self: None):
            rc, out = self.build(["--profile", "usb128", "--practice", *argv], r)
        return rc, out, r, seen

    def test_default_is_the_build_folder_and_no_out_flag(self):
        rc, out, r, seen = self.practice(done=("tools", "download:{p}", "stage:{p}"))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"Output folder in use (INFO_PREPPER_OUT): {self.root}   (from same as the build folder)", out)
        self.assertFalse(any("--out" in c for c in r.cmds), r.cmds)
        self.assertEqual(seen["img"], self.root / "work" / "make-stick" / "practice-usb128.img")

    def test_out_gets_build_tail_check_and_practice_image(self):
        rc, out, r, seen = self.practice(["--out", str(self.out), "--boot"],
                                         done=("tools", "download:{p}", "stage:{p}"))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"Output folder in use (INFO_PREPPER_OUT): {self.out}   (from --out", out)
        o = f"--root {self.root} --out {self.out}"
        build = [c for c in r.cmds if "build-mint.sh" in c and not c.startswith("wait: ")]
        self.assertEqual(len(build), 1, r.cmds)
        self.assertIn(o, build[0])
        tail = [c for c in r.cmds if "write-tail.sh" in c]
        self.assertEqual(len(tail), 2, r.cmds)
        self.assertTrue(all(o in c for c in tail), tail)
        img = self.out / "work" / "make-stick" / "practice-usb128.img"
        self.assertEqual(seen["img"], img)
        self.assertTrue(seen["img_exists"])
        self.assertFalse((self.root / "work" / "make-stick" / "practice-usb128.img").exists())
        self.assertTrue(any(f"losetup -fP --show {img}" in c for c in r.cmds), r.cmds)
        self.assertTrue(any(f"vm-test.sh --image {img}" in c for c in r.cmds), r.cmds)
        self.assertTrue(img.exists())                            # kept for the next practice run (DEV A2)
        self.assertTrue((self.root / "work" / "make-stick" / "state.json").exists())   # state stays in root

    def test_build_runs_in_the_background_and_step_8_waits_for_it(self):
        """DEV A1 2026-12-11: the Mint build (step 5) runs while the image is made and filled (step 7)."""
        rc, out, r, _seen = self.practice(["--out", str(self.out)], done=("tools", "download:{p}", "stage:{p}"))
        self.assertEqual(rc, 0, out)
        (line, log), = r.background
        self.assertIn("build-mint.sh", line)
        self.assertEqual(log, str(self.out / "work" / "make-stick" / "build-mint.log"))
        joined = "\n".join(r.cmds)
        order = [line, "make-usb.sh --yes --allow-loop", "sudo rsync", "wait: " + line, "write-tail.sh --root"]
        pos = [joined.find(o) for o in order]
        self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), (pos, joined))
        self.assertIn("Step 5 of 11: Boot system (in the background)", out)
        self.assertIn("Boot system build (step 5) finished", out)

    def test_index_on_a_spinning_disk_runs_few_at_a_time_and_gives_way_to_the_copy(self):
        """2026-12-15, DEV's usb512 run: 25 index readers on the build folder's laptop hard disk, 63% waiting on
        the disk, the step 7 copy at 10.7 MB/s. On a spinning disk the index runs 2 at a time, idle disk class."""
        for spinning in (True, False):
            with mock.patch.object(ms, "spinning_disk", lambda path, s=spinning: s):
                rc, out, r, _seen = self.practice(done=("tools", "download:{p}"))
            self.assertEqual(rc, 0, out)
            line = [ln for ln, _log in r.background if " index --profile usb128" in ln][0]
            if spinning:
                self.assertTrue(line.startswith("ionice -c3 -t nice -n 10 "), line)
                self.assertTrue(line.endswith(" index --profile usb128 --jobs 2"), line)
                self.assertIn("spinning hard disk", out)
            else:
                self.assertNotIn("ionice", line)
                self.assertNotIn("--jobs", line)
                self.assertNotIn("spinning hard disk", out)

    def test_bfq_hint_only_when_the_disk_could_use_bfq_but_does_not(self):
        """2026-12-15: DEV's hard disk used mq-deadline, which ignores ionice -c3; with bfq the copy went from
        10.7 to 72 MB/s. make-stick prints the switch command; it never runs it."""
        q = self.tmp / "sys" / "queue"
        q.mkdir(parents=True)
        (q / "rotational").write_text("1\n")
        with mock.patch.object(ms, "disk_queue", lambda path: str(q)):
            for line, want in (("none [mq-deadline] bfq\n", f"echo bfq | sudo tee {q / 'scheduler'}"),
                               ("mq-deadline kyber [bfq] none\n", ""), ("[mq-deadline] none\n", "")):
                (q / "scheduler").write_text(line)
                self.assertEqual(ms.bfq_hint("/x"), want, line)
            (q / "scheduler").write_text("none [mq-deadline] bfq\n")
            rc, out, r, _seen = self.practice(done=("tools", "download:{p}"))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"echo bfq | sudo tee {q / 'scheduler'}", out)
        self.assertFalse(any("tee" in c for c in r.cmds), r.cmds)              # printed, never run

    def test_spinning_disk_reads_the_kernels_flag(self):
        self.assertIsInstance(ms.spinning_disk(self.tmp), bool)
        self.assertFalse(ms.spinning_disk(self.tmp / "no-such-folder"))

    def test_index_runs_in_the_background_while_the_image_is_filled(self):
        """DEV A1 2026-12-13: step 4's index runs while steps 5 to 7 go on; the first copy leaves out what index
        writes, then step 7 waits for it and makes the same full copy as before."""
        rc, out, r, _seen = self.practice(["--out", str(self.out)], done=("tools", "download:{p}"))
        self.assertEqual(rc, 0, out)
        index = [(line, log) for line, log in r.background if " index --profile usb128" in line]
        self.assertEqual(len(index), 1, r.background)
        line, log = index[0]
        self.assertFalse(line.startswith("sudo"), line)                 # as you, like the downloads
        self.assertEqual(log, str(self.root / "work" / "make-stick" / "index-usb128.log"))
        rsyncs = [c for c in r.cmds if c.startswith("sudo rsync")]
        self.assertEqual(len(rsyncs), 2, rsyncs)
        for ex in ms.INDEX_EXCLUDES:
            self.assertIn(ex, rsyncs[0])
        self.assertNotIn("--exclude", rsyncs[1])                         # the last copy is the full rsync
        self.assertTrue(rsyncs[1].endswith("/staging/usb128/info_partition/ /mnt/x/"), rsyncs[1])
        joined = "\n".join(r.cmds)
        order = [" link --profile usb128", line, "build-mint.sh", "make-usb.sh --yes", rsyncs[0], "wait: " + line,
                 rsyncs[1], "write-tail.sh --root", "self_test.py"]
        pos = [joined.find(o) for o in order]
        self.assertTrue(all(p >= 0 for p in pos) and pos == sorted(pos), (pos, joined))
        self.assertIn("PDF and street map search (step 4) finished", out)

    def test_index_already_finished_means_one_full_copy(self):
        orig = FakeJob.__init__

        def finished(job, rc, runner, line):
            orig(job, rc, runner, line)
            job.done = " index " in line                     # index ends before step 7 starts copying
        with mock.patch.object(FakeJob, "__init__", finished):
            rc, out, r, _seen = self.practice(done=("tools", "download:{p}"))
        self.assertEqual(rc, 0, out)
        rsyncs = [c for c in r.cmds if c.startswith("sudo rsync")]
        self.assertEqual(len(rsyncs), 1, rsyncs)
        self.assertNotIn("--exclude", rsyncs[0])

    def test_failed_background_index_stops_before_the_full_copy(self):
        rc, out, r, _seen = self.practice(fail={" index --profile": 1}, done=("tools", "download:{p}"))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAILED at step 4 (Staging)", out)
        self.assertIn("index-usb128.log", out)
        rsyncs = [c for c in r.cmds if c.startswith("sudo rsync")]
        self.assertEqual(len(rsyncs), 1, rsyncs)                         # only the first copy, without the index
        self.assertFalse(any("write-tail.sh" in c for c in r.cmds), r.cmds)
        self.assertTrue(any(c.startswith("terminate: ") and "build-mint.sh" in c for c in r.cmds), r.cmds)
        self.assertNotIn("stage:usb128", self.state()["done"])           # the next run links and indexes again

    def test_failed_background_build_stops_before_the_boot_system_is_written(self):
        rc, out, r, _seen = self.practice(fail={"build-mint.sh": 1}, done=("tools", "download:{p}", "stage:{p}"))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAILED at step 5 (Boot system)", out)
        self.assertIn("build-mint.log", out)
        self.assertFalse(any("write-tail.sh" in c for c in r.cmds), r.cmds)
        self.assertNotIn("build", self.state()["done"])                 # the next run builds again
        self.assertIn("practice-usb128", out)                           # the kept image is still reported

    def test_full_check_reads_every_file_on_a_kept_image(self):
        log = self.root / "work" / "make-stick" / "practice-usb128.copied.log"
        self.practice()
        log.write_text("2026/12/11 [1] >f+++++++++ 01-medical/book.pdf\n")
        rc, out, r, _seen = self.practice(["--full-check"])
        self.assertEqual(rc, 0, out)
        test = [c for c in r.cmds if "self_test.py" in c][0]
        self.assertNotIn("--only-copied", test)
        self.assertIn("--full-check: every file's checksum is read", out)
        self.assertFalse(log.exists())                                  # all checked: list cleared

    def test_downloads_stay_in_the_build_folder(self):
        self.mark_done("tools")
        r = FakeRunner(drives=[disk("sdb", 128)], fail={"stage.py .* download": 1})
        with mock.patch.object(ms.Build, "download_plan", lambda self: (0, "Still to download: 1.0 GB")):
            rc, out = self.build(["--profile", "usb128", "--out", str(self.out)], r, answers="sdb\n")
        self.assertEqual(rc, 1)
        dl = [c for c in r.cmds if " download --profile" in c]
        self.assertEqual(len(dl), 1, r.cmds)
        self.assertNotIn("--out", dl[0])
        self.assertIn(f"--root {self.root}", dl[0])
        self.assertFalse(dl[0].startswith("sudo"), dl[0])

    def test_resume_command_keeps_out(self):
        rc, out, _r, _seen = self.practice(["--out", str(self.out)], fail={"self_test.py": 1})
        self.assertEqual(rc, 1)
        self.assertIn(f"--out {self.out} --practice", out)

    def test_env_and_config(self):
        self.keep_env = True
        with mock.patch.dict(os.environ, {"INFO_PREPPER_OUT": str(self.out)}):
            rc, out, r, seen = self.practice()
        self.keep_env = False
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{self.out}   (from INFO_PREPPER_OUT)", out)
        self.assertTrue(any(f"--out {self.out}" in c for c in r.cmds if "write-tail.sh" in c), r.cmds)
        ms.write_config(self.root, self.out)
        self.assertIn(f"INFO_PREPPER_OUT={self.out}", ms.config_file().read_text())
        rc, out, r, seen = self.practice()
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{self.out}   (from {ms.config_file()})", out)
        self.assertEqual(seen["img"].parent, self.out / "work" / "make-stick")

    def test_new_output_folder_builds_again(self):
        """A build marked done for the build folder does not count for another output folder."""
        rc, out, r, _seen = self.practice(["--out", str(self.out)])
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("build-mint.sh" in c for c in r.cmds), r.cmds)

    def test_out_is_saved_and_a_new_out_replaces_it(self):
        """DEV A2 2026-12-09: saved the first time it is given, shown every run, replaced by a new --out."""
        rc, out, _r, _seen = self.practice(["--out", str(self.out)])
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{self.out}   (from --out, saved in {ms.config_file()})", out)
        text = ms.config_file().read_text()
        self.assertIn(f"INFO_PREPPER_OUT={self.out}", text)
        self.assertIn(f"INFO_PREPPER_ROOT={self.root}", text)          # the build folder is kept
        rc, out, r, seen = self.practice()                             # no --out: the saved one
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{self.out}   (from {ms.config_file()})", out)
        self.assertEqual(seen["img"].parent, self.out / "work" / "make-stick")
        other = self.tmp / "third"
        rc, out, _r, _seen = self.practice(["--out", str(other)])
        self.assertEqual(rc, 0, out)
        text = ms.config_file().read_text()
        self.assertIn(f"INFO_PREPPER_OUT={other}", text)
        self.assertEqual(text.count("INFO_PREPPER_OUT="), 1, text)

    def test_first_run_with_out_saves_both(self):
        ms.config_file().unlink()
        r = FakeRunner(fail={"setup-dev.sh": 1})
        rc, out = self.build(["--profile", "usb128", "--out", str(self.out)], r, answers=f"{self.root}\n")
        self.assertEqual(rc, 1)
        text = ms.config_file().read_text()
        self.assertIn(f"INFO_PREPPER_ROOT={self.root}", text)
        self.assertIn(f"INFO_PREPPER_OUT={self.out}", text)

    def test_dry_run_does_not_save_out(self):
        rc, out = self.build(["--profile", "usb128", "--dry-run", "--out", str(self.out)], FakeRunner())
        self.assertEqual(rc, 0, out)
        self.assertNotIn(f"INFO_PREPPER_OUT={self.out}", ms.config_file().read_text())
        self.assertIn("(Dry run: not saving the output folder", out)

    def test_out_cannot_be_slash(self):
        rc, out = self.build(["--profile", "usb128", "--out", "/", "--dry-run"], FakeRunner())
        self.assertEqual(rc, 1)
        self.assertIn("output folder cannot be /", out)

    def test_dry_run_shows_out(self):
        self.staging()
        rc, out = self.build(["--profile", "usb128", "--practice", "--dry-run", "--out", str(self.out)], FakeRunner())
        self.assertEqual(rc, 0, out)
        self.assertIn(f"build-mint.sh --root {self.root} --out {self.out}", out)
        self.assertIn(str(self.out / "work" / "make-stick" / "practice-usb128.img"), out)
        self.assertFalse(self.out.exists())


class Boot(Base):
    """--practice --boot: after a PASS, the practice image is started in a VM (phase2/vm-test.sh)."""

    def setUp(self):
        super().setUp()
        ms.write_config(self.root)

    def practice(self, argv=(), fail=None):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(fail=fail)
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"), \
                mock.patch.object(ms.Build, "check_boot_tools", lambda self: None):
            rc, out = self.build(["--profile", "usb128", "--practice", "--boot", *argv], r)
        return rc, out, r

    def test_boot_needs_practice_and_firmware_needs_boot(self):
        for argv in (["--boot"], ["--practice", "--firmware", "bios"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                ms.parse_args(["--profile", "usb64", *argv])
        self.assertEqual(ms.parse_args(["--profile", "usb64", "--practice", "--boot"]).firmware, "uefi")

    def test_pass_then_vm_on_the_image_as_the_user_then_image_kept(self):
        rc, out, r = self.practice()
        self.assertEqual(rc, 0, out)
        img = self.root / "work" / "make-stick" / "practice-usb128.img"
        vm = [i for i, c in enumerate(r.cmds) if "vm-test.sh" in c]
        self.assertEqual(len(vm), 1, r.cmds)
        cmd = r.cmds[vm[0]]
        self.assertFalse(cmd.startswith("sudo"), cmd)          # the window opens on the user's desktop
        self.assertIn(f"--image {img} --interactive --wifi --firmware uefi", cmd)
        detach = r.cmds.index("sudo losetup -d /dev/loop7")
        self.assertLess(detach, vm[0])                          # the VM reads the file, not the loop device
        self.assertLess(r.cmds.index(next(c for c in r.cmds if "write-tail.sh" in c and "--check" in c)), vm[0])
        self.assertEqual(sum("losetup -d" in c for c in r.cmds), 1)
        self.assertTrue(img.exists())                           # kept for the next practice run (DEV A2)
        self.assertIn("PASS: drive loop7", out)
        self.assertIn("Boot the practice drive in a virtual machine (UEFI)", out)

    def test_firmware_bios(self):
        rc, out, r = self.practice(["--firmware", "bios"])
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("vm-test.sh" in c and "--firmware bios" in c for c in r.cmds), r.cmds)
        self.assertIn("(legacy BIOS)", out)

    def test_failed_check_is_not_booted(self):
        rc, out, r = self.practice(fail={"self_test.py": 1})
        self.assertEqual(rc, 1)
        self.assertFalse(any("vm-test.sh" in c for c in r.cmds), r.cmds)
        self.assertIn("not started in a virtual machine", out)

    def test_vm_error_is_a_warning_not_a_fail(self):
        rc, out, _r = self.practice(fail={"vm-test.sh": 1})
        self.assertEqual(rc, 0, out)
        self.assertIn("WARNING: the virtual machine did not start", out)

    def test_dry_run_prints_the_vm_command(self):
        self.staging()
        r = FakeRunner()
        with mock.patch.object(ms.Build, "check_boot_tools", lambda self: None):
            rc, out = self.build(["--profile", "usb128", "--practice", "--boot", "--dry-run", "--root",
                                  str(self.root)], r)
        self.assertEqual(rc, 0, out)
        self.assertIn("vm-test.sh --image", out)
        self.assertFalse(any("vm-test.sh" in c for c in r.cmds))

    def test_missing_qemu_stops_before_the_build(self):
        self.staging()
        r = FakeRunner()
        with mock.patch.object(ms.shutil, "which", lambda name: None), \
                mock.patch.object(ms, "OVMF_CODE", str(self.tmp / "no-ovmf.fd")):
            rc, out = self.build(["--profile", "usb128", "--practice", "--boot", "--root", str(self.root)], r)
        self.assertEqual(rc, 1)
        self.assertIn("sudo apt install qemu-system-x86 ovmf", out)
        self.assertEqual(r.cmds, [])                            # nothing ran

    def test_resume_command_keeps_boot(self):
        rc, out, _r = self.practice(fail={"write-tail.sh --root .* --yes": 1})
        self.assertEqual(rc, 1)
        self.assertIn("--practice --boot --firmware uefi", out)


class KeptPracticeImage(Base):
    """--practice keeps its image; the next run copies only changes; --fresh-image starts over (DEV A2/A3 2026-12-09)."""

    img_rel = Path("work") / "make-stick" / "practice-usb128.img"

    def setUp(self):
        super().setUp()
        ms.write_config(self.root)

    def practice(self, argv=(), runner=None):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = runner or FakeRunner()
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128", "--practice", *argv], r)
        return rc, out, r

    def makes(self, r):
        return [c for c in r.cmds if "make-usb.sh" in c]

    def tail(self, r):
        return [c for c in r.cmds if "write-tail.sh" in c and "--yes" in c][0]

    def test_second_run_keeps_the_image_and_copies_only_changes(self):
        rc, out, r = self.practice()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.makes(r)), 1)
        self.assertNotIn("--replace", self.tail(r))
        img = self.root / self.img_rel
        self.assertTrue(img.exists())
        self.assertIn("Drive image kept for the next practice run", out)
        mark = json.loads(img.with_suffix(".json").read_text())
        self.assertEqual(mark, {"profile": "usb128", "size": 128 * GB, "formatted": True})
        with open(img, "r+b") as f:                  # something only the kept image has
            f.write(b"KEPT")
        rc, out, r = self.practice()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.makes(r), [], r.cmds)                      # not erased again
        self.assertIn("image kept: not erased; copying only what changed", out)
        self.assertIn("--replace", self.tail(r))                         # boot system written over the old one
        rsync = [c for c in r.cmds if c.startswith("sudo rsync")]
        self.assertEqual(len(rsync), 1, r.cmds)
        self.assertIn("--delete", rsync[0])                              # files gone from staging are deleted
        self.assertTrue(any("blkid -p -o export /dev/loop7p1" in c for c in r.cmds), r.cmds)
        with open(img, "rb") as f:
            self.assertEqual(f.read(4), b"KEPT")
        self.assertEqual(img.stat().st_size, 128 * GB)

    def self_test(self, r):
        return [c for c in r.cmds if "self_test.py" in c][0]

    def test_step_9_checks_only_copied_files_on_a_kept_image(self):
        """DEV A1 2026-12-09: rsync logs what it copied; self_test.py reads only those; a new image is ALL."""
        log = self.root / "work" / "make-stick" / "practice-usb128.copied.log"
        seen = {}
        real_call = FakeRunner.call

        def spy(runner, cmd, **kw):
            if "self_test.py" in " ".join(map(str, cmd)):
                seen.setdefault("log", []).append(log.read_text() if log.exists() else None)
            return real_call(runner, cmd, **kw)
        with mock.patch.object(FakeRunner, "call", spy):
            rc, out, r = self.practice()
            self.assertEqual(rc, 0, out)
            self.assertEqual(seen["log"][0], "ALL\n")                 # a new image: every file
            rsync = [c for c in r.cmds if c.startswith("sudo rsync")][0]
            self.assertIn(f"--log-file={log} --log-file-format=%i %n", rsync)
            self.assertIn(f"--only-copied {log}", self.self_test(r))
            self.assertFalse(log.exists())                             # PASS: all checked, list cleared
            rc, out, r = self.practice()
            self.assertEqual(rc, 0, out)
            self.assertIsNone(seen["log"][1])                          # (the fake rsync copied nothing)
            self.assertNotIn("--only-copied", self.self_test(r))
            log.write_text("2026/12/09 [1] >f+++++++++ 01-medical/book.pdf\n")   # as rsync appends it
            rc, out, r = self.practice()
            self.assertEqual(rc, 0, out)
            self.assertEqual(seen["log"][2], "2026/12/09 [1] >f+++++++++ 01-medical/book.pdf\n")
            self.assertIn(f"--only-copied {log}", self.self_test(r))

    def test_failed_check_makes_the_next_run_fresh(self):
        self.practice()
        img = self.root / self.img_rel
        rc, out, r = self.practice(runner=FakeRunner(fail={"self_test.py": 1}))
        self.assertEqual(rc, 1)
        self.assertIn("The next run makes a new image and checks every file.", out)
        self.assertFalse(img.with_suffix(".json").exists())
        rc, out, r = self.practice()
        self.assertEqual(len(self.makes(r)), 1, r.cmds)

    def test_fresh_image_starts_over(self):
        self.practice()
        img = self.root / self.img_rel
        with open(img, "r+b") as f:
            f.write(b"KEPT")
        rc, out, r = self.practice(["--fresh-image"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.makes(r)), 1, r.cmds)
        self.assertNotIn("--replace", self.tail(r))
        self.assertIn("replaced by a new one (--fresh-image)", out)
        with open(img, "rb") as f:
            self.assertNotEqual(f.read(4), b"KEPT")

    def test_unfinished_image_is_replaced(self):
        """make-usb.sh failed last time: no marker, so the image is made again."""
        rc, out, r = self.practice(runner=FakeRunner(fail={"make-usb.sh": 1}))
        self.assertEqual(rc, 1)
        img = self.root / self.img_rel
        self.assertTrue(img.exists())
        self.assertFalse(img.with_suffix(".json").exists())
        rc, out, r = self.practice()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.makes(r)), 1, r.cmds)
        self.assertIn("the last run did not finish making it", out)

    def test_wrong_size_or_bad_partition_is_replaced(self):
        self.practice()
        img = self.root / self.img_rel
        r = FakeRunner()
        r.blkid = "TYPE=ext4\nPART_ENTRY_NAME=something\n"
        rc, out, r = self.practice(runner=r)
        self.assertEqual(rc, 0, out)
        self.assertIn("no longer has an exFAT info_partition", out)
        self.assertEqual(len(self.makes(r)), 1, r.cmds)
        self.assertEqual(sum("losetup -fP" in c for c in r.cmds), 2)
        os.truncate(img, 64 * GB)
        rc, out, r = self.practice()
        self.assertEqual(len(self.makes(r)), 1, r.cmds)
        self.assertEqual(img.stat().st_size, 128 * GB)

    def test_fresh_image_for_any_run_and_dry_run_says_kept(self):
        self.assertTrue(ms.parse_args(["--profile", "usb64", "--fresh-image"]).fresh_image)   # real drives too
        self.practice()
        rc, out = self.build(["--profile", "usb128", "--practice", "--dry-run"], FakeRunner())
        self.assertEqual(rc, 0, out)
        self.assertIn("It is kept from an earlier run", out)
        self.assertNotIn("truncate -s", out)


class PracticeAtStickSize(Base):
    """--practice --size: the practice image at the stick's exact size, which the real run then writes without
    copying everything again (DEV 2026-12-15: practice image, iterate, then one real stick)."""

    SIZE = 123600000000                          # a "128 GB" stick that is not 128,000,000,000 bytes

    def setUp(self):
        super().setUp()
        ms.write_config(self.root)
        self.img = self.root / "work" / "make-stick" / "practice-usb128.img"

    def go(self, argv, drives=(), answers="", fail=None):
        self.staging()
        self.mark_done("tools", "download:{p}", "stage:{p}", "build")
        r = FakeRunner(drives=list(drives), fail=fail)
        with mock.patch.object(ms.Build, "mount_p1", lambda self, dev, readonly=False: "/mnt/x"):
            rc, out = self.build(["--profile", "usb128", *argv], r, answers=answers)
        return rc, out, r

    def test_practice_at_the_sticks_size_then_the_real_run_writes_that_image(self):
        stick = disk("sdb", self.SIZE / GB)
        rc, out, r = self.go(["--practice", "--size", "/dev/sdb"], drives=[stick])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.img.stat().st_size, self.SIZE)                   # to the byte
        self.assertIn(f"exactly the size of sdb ({self.SIZE:,} bytes; nothing is written to it)", out)
        self.assertFalse(any("/dev/sdb" in c for c in r.cmds if not c.startswith("lsblk")), r.cmds)
        rc, out, r = self.go(["--practice"])                                   # size kept without --size
        self.assertEqual(rc, 0, out)
        self.assertEqual([c for c in r.cmds if "make-usb.sh" in c], [], r.cmds)
        self.assertIn("the kept practice image's size", out)
        self.assertIn(f"practice run or usb128 drive of exactly {self.SIZE:,} bytes", out)
        rc, out, r = self.go([], drives=[stick], answers="sdb\n")             # the real stick
        self.assertEqual(rc, 0, out)
        self.assertEqual([c for c in r.cmds if "make-usb.sh" in c], [], r.cmds)   # nothing formatted or recopied
        self.assertIn("It is your practice image", out)
        self.assertTrue(any(f"write_image.py --yes {self.img} /dev/sdb" in c for c in r.cmds), r.cmds)
        self.assertTrue(any("write-tail.sh" in c and "--replace" in c for c in r.cmds), r.cmds)  # undoes --boot's menu
        self.assertFalse((self.root / "images").exists())
        self.assertEqual(json.loads(self.img.with_suffix(".json").read_text())["written_to"], ["S1"])

    def test_size_in_bytes_and_resume_command_keeps_it(self):
        rc, out, r = self.go(["--practice", "--size", str(self.SIZE)], fail={"self_test.py": 1})
        self.assertEqual(rc, 1)
        self.assertEqual(self.img.stat().st_size, self.SIZE)
        self.assertIn(f"--practice --size {self.SIZE}", out)

    def test_real_stick_of_another_size_gets_a_new_image_and_says_why(self):
        self.go(["--practice"])                                                # nominal 128 GB
        rc, out, r = self.go([], drives=[disk("sdb", self.SIZE / GB)], answers="sdb\n")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([c for c in r.cmds if "make-usb.sh" in c]), 1, r.cmds)
        self.assertIn(f"is {128 * GB:,} bytes, not this drive's {self.SIZE:,}", out)
        self.assertIn("--practice --size /dev/sdX", out)
        self.assertTrue((self.root / "images" / f"usb128-{self.SIZE}.img").exists())

    def test_size_standard_is_the_archive_size(self):
        """--size standard: the profile's archive size (usb/archive_image.py), which fits any "128 GB" stick."""
        rc, out, r = self.go(["--practice", "--size", "standard"], fail={"self_test.py": 1})
        self.assertEqual(rc, 1)
        self.assertEqual(self.img.stat().st_size, 120 * GB)
        self.assertIn("the usb128 standard size, 120,000,000,000 bytes (--size standard", out)
        self.assertIn("--practice --size standard", out)                    # the resume command keeps it

    def test_refusals(self):
        rc, out, r = self.go(["--practice", "--size", "/dev/sdz"], drives=[disk("sdb", 128)])
        self.assertEqual(rc, 1)
        self.assertIn("--size /dev/sdz: no such drive", out)
        self.assertIn("--practice --size /dev/sdX", out)
        self.assertFalse(self.img.exists())
        rc, out, r = self.go(["--practice", "--size", str(50 * GB)])
        self.assertEqual(rc, 1)
        self.assertIn("the usb128 profile cannot use it", out)
        for argv in (["--size", "/dev/sdb"], ["--practice", "--size", "big"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                ms.parse_args(["--profile", "usb128", *argv])


def img_log(root):
    return root / "work" / "make-stick" / "practice-usb64.copied.log"


def tools_present():
    return all(shutil.which(t) for t in ("sgdisk", "mkfs.exfat", "mkfs.vfat", "mcopy", "mkfs.ext4", "losetup",
                                         "rsync", "debugfs", "pdfinfo"))


class FakeContainerRunner(FakeRunner):
    """FakeRunner for --container: like ContainerRunner, no sudo; records host=True calls as "HOST: ..."."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.root_user = True
        self.podman = sys.executable          # "installed"
        self.image = None
        self.folders = []
        self.env = {}
        self.devices = []
        self.root_label = ""
        self.left = ([], [])                    # leftovers(): (this build folder's, unlabelled old ones)
        self.removed = []

    def leftovers(self):
        return self.left

    def remove(self, names):
        self.removed += list(names)

    def remove_all(self):
        self.cmds.append("REMOVE-ALL")

    def sudo(self):
        return []

    def call(self, cmd, root=False, input_text=None, capture=False, host=False):
        if host and "build.sh" in " ".join(map(str, cmd)):
            self.cmds.append("HOST: " + " ".join(map(str, cmd)))
            return 0, "Building ...\nlocalhost/emergency-info-builder:0123456789ab\n"
        if host:
            line = "HOST: " + " ".join(map(str, cmd))
            self.cmds.append(line)
            self.inputs.append(input_text)
            return next((rc for pattern, rc in self.fail.items() if re.search(pattern, line)), 0), ""
        if self.devices:                       # step 11: the container sees these drives
            cmd = [f"DEVICES[{','.join(self.devices)}]"] + list(cmd)
        if root:
            self.cmds.append("ROOT-ASKED")
        if cmd[:3] == ["sgdisk", "-i", "1"]:
            self.cmds.append(" ".join(map(str, cmd)))
            return 0, "Partition name: 'info_partition'\n"
        if cmd[:2] == ["blkid", "-p"]:
            self.cmds.append(" ".join(map(str, cmd)))
            return 0, "TYPE=exfat\n"
        return super().call(cmd, False, input_text, capture)


class OneRunAtATime(Base):
    """DEV 2026-12-14: Ctrl+C stopped make-stick but not its podman container; an earlier run's container went on
    writing the iFixit .part next to the new run (5.77 GB of 4.26 GB). One run per folder, no container left."""

    def practice(self, runner=None):
        self.staging("usb64")
        self.mark_done("download:{p}", "stage:{p}", "build", profile="usb64")
        runner = runner or FakeContainerRunner()
        return runner, self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)],
                                  runner)

    def test_a_second_run_on_the_same_build_folder_is_refused(self):
        lock = self.root / "work" / "make-stick" / "run.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("process 4242, started 2026-12-14 14:00\n")
        fd = os.open(lock, os.O_RDWR)
        ms.fcntl.flock(fd, ms.fcntl.LOCK_EX)            # the other run
        try:
            r, (rc, out) = self.practice()
        finally:
            os.close(fd)
        self.assertEqual(rc, 1, out)
        self.assertIn("another make-stick run is using", out)
        self.assertIn("process 4242", out)
        self.assertEqual([c for c in r.cmds if "make-usb" in c], [])
        r, (rc, out) = self.practice()                   # free again
        self.assertEqual(rc, 0, out)

    def test_containers_this_folder_left_running_are_stopped_first(self):
        r = FakeContainerRunner()
        r.left = ([("abc123", "emergency-info-99-1-3", "localhost/emergency-info-builder:x", "2 hours")], [])
        r, (rc, out) = self.practice(r)
        self.assertEqual(rc, 0, out)
        self.assertIn("Stopping 1 builder container(s) an earlier run left running", out)
        self.assertEqual(r.removed[:1], ["abc123"])
        self.assertIn("REMOVE-ALL", r.cmds)              # and nothing of this run outlives it

    def test_unlabelled_old_builder_containers_stop_the_run_with_the_command(self):
        r = FakeContainerRunner()
        r.left = ([], [("def456", "jolly_babbage", "localhost/emergency-info-builder:x", "3 hours")])
        r, (rc, out) = self.practice(r)
        self.assertEqual(rc, 1, out)
        self.assertIn("podman rm -f -t 10 def456", out)
        self.assertEqual(r.removed, [])

    def test_containers_are_named_and_labelled(self):
        r = ms.ContainerRunner(podman="podman")
        r.image, r.root_label = "localhost/emergency-info-builder:x", "/b"
        cmd = r.wrap(["true"], name=r.new_name())
        self.assertIn("--name", cmd)
        self.assertRegex(cmd[cmd.index("--name") + 1], r"^emergency-info-\d+-\d+-1$")
        self.assertIn(f"{ms.LABEL_RUN}={r.run_id}", cmd)
        self.assertIn(f"{ms.LABEL_ROOT}=/b", cmd)
        self.assertIn("--rm", cmd)

    def test_ctrl_c_removes_the_container(self):
        """Ctrl+C kills only podman's client; the container itself must be removed by name."""
        r = ms.ContainerRunner(podman="podman")
        r.image = "img"
        with mock.patch.object(ms, "run_logged", side_effect=KeyboardInterrupt), \
                mock.patch.object(r, "remove") as remove, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                r.call(["sleep", "100"])
        remove.assert_called_once_with([f"emergency-info-{r.run_id}-1"])

    @unittest.skipUnless(os.environ.get("INFO_PREPPER_PODMAN_TEST") and shutil.which("podman"),
                         "real podman test (INFO_PREPPER_PODMAN_TEST=1, as a plain user)")
    def test_real_podman_container_is_gone_after_ctrl_c_and_found_as_leftover(self):
        image = os.environ.get("INFO_PREPPER_PODMAN_TEST_IMAGE", "docker.io/library/debian:trixie")
        import pwd                                        # podman keeps its images under the real home
        real_home = mock.patch.dict(os.environ, {"HOME": pwd.getpwuid(os.getuid()).pw_dir})
        real_home.start()
        self.addCleanup(real_home.stop)
        r = ms.ContainerRunner(podman="podman")
        r.image, r.root_label = image, str(self.tmp)
        name = r.new_name()
        proc = subprocess.Popen(r.wrap(["sleep", "300"], name=name), stdout=subprocess.DEVNULL)
        try:
            deadline = time.time() + 120
            while time.time() < deadline and not r.running(f"name={name}"):
                time.sleep(0.5)
            proc.kill()                                   # what Ctrl+C did to podman's client
            proc.wait()
            time.sleep(1)
            mine, _ = r.leftovers()
            self.assertEqual([row[1] for row in mine], [name])   # the container lived on: a leftover
            r.remove_all()
            self.assertEqual(r.running(f"name={name}"), [])
        finally:
            subprocess.run(["podman", "rm", "-f", "--ignore", name], capture_output=True, check=False)


class ProgressLog(Base):
    """DEV A1 2026-12-14: detailed progress in <root>/work/make-stick/progress.log for `tail -f`, one file, each run
    appended under a header, with a "still running" report that says what runs and how far it got."""

    def run_practice(self):
        self.staging("usb64")
        self.mark_done("download:{p}", "stage:{p}", "build", profile="usb64")
        return self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)],
                          FakeContainerRunner())

    def test_each_run_is_appended_under_a_header_with_its_steps(self):
        log = self.root / "work" / "make-stick" / "progress.log"
        argv = ["make-stick.py", "--profile", "usb64", "--practice", "--container"]
        for _ in range(2):
            with mock.patch.object(sys, "argv", argv):
                rc, out = self.run_practice()
            self.assertEqual(rc, 0, out)
        self.assertIn(f"tail -f {log}", out)
        text = log.read_text()
        self.assertEqual(text.count("make-stick.py run started: --profile usb64 --practice --container"), 2)
        self.assertEqual(text.count("run ended (ok=True)"), 2)
        self.assertRegex(text, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \+ +0:\d\d make-stick +=== step 1 of 11")
        self.assertIn("=== step 9 of", text)
        self.assertIn("--- end of step 1 of 11", text)
        self.assertNotIn(progress_log.ENV, os.environ)       # the variables are gone after the run
        self.assertNotIn(progress_log.START_ENV, os.environ)

    def test_dry_run_writes_no_log(self):
        self.staging("usb64")
        rc, out = self.build(["--profile", "usb64", "--practice", "--dry-run", "--root", str(self.root)],
                             FakeRunner())
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.root / "work" / "make-stick" / "progress.log").exists())

    def test_still_running_report_names_the_step_command_and_build_stage(self):
        b = ms.Build(ms.parse_args(["--profile", "usb64", "--root", str(self.root)]), FakeRunner())
        b.root = b.out = self.root
        blog = b.build_log()
        blog.parent.mkdir(parents=True, exist_ok=True)
        blog.write_text("==> 3. Copying the ISO\n...\n==> 4. Packages (chroot)\nUnpacking firefox (128.0) ...\n")
        b.build_job = mock.Mock(**{"poll.return_value": None})
        b.build_started = ms.time.monotonic() - 125
        with mock.patch.dict(ms.NOW, {"step": "step 6 of 11 (make the drive image)",
                                      "step_start": ms.time.monotonic() - 61,
                                      "cmd": "make-usb.sh --yes --image x.img", "cmd_start": ms.time.monotonic() - 5}):
            lines = b.progress_report()
        text = "\n".join(lines)
        self.assertIn("still running: step 6 of 11 (make the drive image), 1:01 so far", text)
        self.assertIn("in front: make-usb.sh --yes --image x.img", text)
        self.assertIn("boot system build (step 5) running, 2:05; at 4. Packages (chroot) (of 7 build steps)", text)
        self.assertIn("newest line of build-mint.log: Unpacking firefox (128.0) ...", text)

    def test_elapsed_rounds_to_the_nearest_second(self):
        """(t0 + 2) - t0 can come out as 1.9999999 s; that is 0:02 (CI on PR 13 showed 0:01)."""
        self.assertEqual(progress_log.elapsed(1.9999999), "0:02")
        self.assertEqual(progress_log.elapsed(61.2), "1:01")
        self.assertEqual(progress_log.elapsed(3600 - 0.0001), "1:00:00")

    def test_step_7_report_gives_the_copy_speed_and_what_the_computer_is_busy_with(self):
        """2026-12-15: DEV's usb512 --container copy ran at 10.7 MB/s; the log must show the speed over time."""
        b = ms.Build(ms.parse_args(["--profile", "usb64", "--root", str(self.root)]), FakeRunner())
        b.root = b.out = self.root
        b.image = self.root / "x.img"
        b.image.parent.mkdir(parents=True, exist_ok=True)
        with open(b.image, "wb") as f:
            f.truncate(64 * GB)
        t0 = ms.time.monotonic()
        with mock.patch.dict(ms.NOW, {"step": "step 7 of 11 (Make the image)", "step_start": t0, "cmd": None}):
            first = "\n".join(b.copy_speed(t0))
            with open(b.image, "r+b") as f:
                f.write(os.urandom(4 * MIB))
                os.fsync(f.fileno())
            second = "\n".join(b.copy_speed(t0 + 2))
        self.assertIn("image: ", first)
        self.assertNotIn("MB/s", first)                       # no speed before a second reading
        self.assertRegex(second, r"[12]\.\d MB/s of new data in the last 0:02")   # 4 MiB in 2 s
        if os.path.exists("/proc/loadavg"):
            self.assertIn("computer: load ", second)
        with mock.patch.dict(ms.NOW, {"step": "step 8 of 11 (Boot system)"}):
            self.assertEqual(b.copy_speed(t0 + 4), [])       # only during step 7


class Container(Base):
    """--container (docs/rootless-build.md, DEV 2026-12-13): no sudo, no loop device, every step in the builder."""

    def test_practice_runs_rootless_on_the_image_file(self):
        self.staging("usb64")
        self.mark_done("download:{p}", "stage:{p}", "build", profile="usb64")
        r = FakeContainerRunner()
        rc, out = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)], r)
        self.assertEqual(rc, 0, out)
        joined = "\n".join(r.cmds)
        for never in ("sudo", "ASK-SUDO", "ROOT-ASKED", "losetup", "--allow-loop", "mount ", "umount"):
            self.assertNotIn(never, joined)
        img = str(self.root / "work" / "make-stick" / "practice-usb64.img")
        self.assertIn("HOST: bash " + str(ms.REPO / "phase2" / "builder" / "build.sh"), joined)
        self.assertIn(f"make-usb.sh --yes --image {img}", joined)
        self.assertRegex(joined, r"with-p1\.sh " + re.escape(img) + r" rsync -rtL --delete .* @P1@/")
        self.assertIn(f"write-tail.sh --root {self.root} --yes --image {img}", joined)
        self.assertRegex(joined, r"with-p1\.sh --ro " + re.escape(img) + r" \S+ \S+self_test\.py .*--image "
                         + re.escape(img) + r" .*@P1@")
        self.assertIn(f"write-tail.sh --root {self.root} --check --image {img}", joined)
        self.assertIn(img + "\n", r.inputs)          # make-usb.sh --image asks for the file name
        self.assertEqual(r.image, "localhost/emergency-info-builder:0123456789ab")

    def test_downloads_reach_your_podman_through_a_socket(self):
        """DEV 2026-12-15: --profile usb512 --container stopped at step 3 with "podman is not installed": the Khan
        Academy item runs kolibri2zim with podman, and stage.py download runs in the builder container. Now
        step 3's download runs while your podman answers on a socket the container sees."""
        self.staging("usb64")
        self.mark_done("stage:{p}", "build", profile="usb64")
        r = FakeContainerRunner()
        rc, out = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)], r,
                             answers="y\n")
        self.assertEqual(rc, 0, out)
        cmds = r.cmds
        start, end = cmds.index("PODMAN-SERVICE"), cmds.index("PODMAN-SERVICE-END")
        dl = next(i for i, c in enumerate(cmds) if " download --profile usb64" in c)
        self.assertLess(start, dl)
        self.assertLess(dl, end)
        self.assertEqual(cmds.count("PODMAN-SERVICE"), 1)
        self.assertFalse(any("make-usb.sh" in c for c in cmds[start:end]), cmds)   # only around the downloads

    def test_podman_socket_is_given_to_the_container_only_while_it_runs(self):
        fake = self.tmp / "podman"
        fake.write_text("#!/bin/sh\n# podman system service --time=0 unix://PATH: make the socket, then wait\n"
                        'sock="${4#unix://}"; : > "$sock"; exec sleep 30\n')
        fake.chmod(0o755)
        cr = ms.ContainerRunner(podman=str(fake))
        cr.image = "localhost/emergency-info-builder:x"
        self.assertNotIn("CONTAINER_HOST", " ".join(cr.wrap(["true"])))
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.tmp)}):
            with cr.host_podman(self.tmp / "service.log"):
                sock = cr.podman_sock
                self.assertEqual(sock.parent, self.tmp)
                joined = " ".join(cr.wrap(["true"]))
                self.assertIn(f"-v {sock}:{ms.INNER_PODMAN_SOCK}", joined)
                self.assertIn(f"-e CONTAINER_HOST=unix://{ms.INNER_PODMAN_SOCK}", joined)
        self.assertIsNone(cr.podman_sock)
        self.assertFalse(sock.exists())                                # removed, and the service stopped
        self.assertNotIn("CONTAINER_HOST", " ".join(cr.wrap(["true"])))

    def test_kept_image_is_checked_in_place_and_written_with_replace(self):
        self.staging("usb64")
        self.mark_done("download:{p}", "stage:{p}", "build", profile="usb64")
        img = self.root / "work" / "make-stick" / "practice-usb64.img"
        img.parent.mkdir(parents=True, exist_ok=True)
        with open(img, "wb") as f:
            f.truncate(64 * GB)
        img.with_suffix(".json").write_text(json.dumps({"profile": "usb64", "size": 64 * GB, "formatted": True}))
        r = FakeContainerRunner()
        rc, out = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)], r)
        self.assertEqual(rc, 0, out)
        joined = "\n".join(r.cmds)
        self.assertIn(f"sgdisk -i 1 {img}", joined)
        self.assertNotIn("make-usb.sh", joined)
        self.assertIn("--yes --replace --image", joined)

    def real_drive(self, access=True, fail=None):
        self.staging()
        self.mark_done("download:{p}", "stage:{p}", "build")
        r = FakeContainerRunner(drives=[disk("sdb", 128)], fail=fail)
        real_access = os.access
        with mock.patch.object(ms.os, "access", lambda p, m: access if p == "/dev/sdb" else real_access(p, m)):
            rc, out = self.build(["--profile", "usb128", "--container", "--root", str(self.root)], r,
                                 answers="sdb\n")
        return rc, out, r

    def test_real_drive_rootless_unmounts_with_udisksctl(self):
        """DEV 2026-12-20, rootless: the desktop's mounts are undone as you with udisksctl, not sudo."""
        with mock.patch.object(ms, "mounted_parts", lambda dev: ["/dev/sdb1"] if dev == "/dev/sdb" else []):
            rc, out, r = self.real_drive()
        self.assertEqual(rc, 0, out)
        self.assertEqual(r.cmds.count("HOST: udisksctl unmount -b /dev/sdb1"), 2, r.cmds)
        self.assertNotIn("sudo", "\n".join(r.cmds))

    def test_real_drive_rootless_waits_for_a_locked_screen(self):
        """DEV 2026-12-20: after hours of building, the drive could no longer be opened as you (Permission
        denied; the desktop takes the access away while the screen is locked). Steps 10 and 11 wait until it
        is back instead of failing."""
        self.staging()
        self.mark_done("download:{p}", "stage:{p}", "build")
        r = FakeContainerRunner(drives=[disk("sdb", 128)])
        real_access, real_exists = os.access, os.path.exists
        state = {"locked": False, "naps": 0}

        def access(p, m):
            if p != "/dev/sdb":
                return real_access(p, m)
            if any("probe_drive.py" in c for c in r.cmds) and state["naps"] == 0:
                state["locked"] = True                # locked from after the drive check on
            return not state["locked"]

        def nap(_s):
            state["naps"] += 1
            state["locked"] = False                   # unlocked during the wait
        with mock.patch.object(ms.os, "access", access), \
                mock.patch.object(ms.os.path, "exists", lambda p: True if p == "/dev/sdb" else real_exists(p)), \
                mock.patch.object(ms.time, "sleep", nap):
            rc, out = self.build(["--profile", "usb128", "--container", "--root", str(self.root)], r,
                                 answers="sdb\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("Unlock the screen and the run carries on by itself", out)
        self.assertIn("/dev/sdb can be reached again", out)
        self.assertEqual(state["naps"], 1)
        self.assertTrue(any("write_image.py" in c for c in r.cmds))

    def test_check_leftover_of_a_stopped_run_is_removed(self):
        """DEV 2026-12-23: a run stopped during step 11 left work/write-tail-sdf.tail.tmp; the next check refused
        to start ("is in the way"), which failed the drive and dropped the resume record. make-stick removes it."""
        left = self.root / "work" / "write-tail-sdb.tail.tmp"
        (left / "p2.img").parent.mkdir(parents=True)
        (left / "p2.img").write_bytes(b"x")
        rc, out, _r = self.real_drive()
        self.assertEqual(rc, 0, out)
        self.assertFalse(left.exists())
        self.assertIn(f"removing {left}", out)

    def test_real_drive_rootless(self):
        """Step 5b (DEV A1 2026-12-13): no sudo anywhere; write_image.py writes the stick as you on the host
        (its refusals see the host's /sys and mounts); step 11 checks it read-only in a container that sees
        only that drive."""
        rc, out, r = self.real_drive()
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS: drive sdb (SanDisk Ultra, 128 GB) is ready (profile usb128).", out)
        joined = "\n".join(r.cmds)
        for never in ("sudo", "ASK-SUDO", "ROOT-ASKED", "losetup", "partx", "--allow-loop", "mount "):
            self.assertNotIn(never, joined)
        img = str(self.root / "images" / f"usb128-{128 * GB}.img")
        probe = [c for c in r.cmds if "probe_drive.py" in c]
        self.assertEqual(probe, [f"HOST: {sys.executable} {ms.REPO / 'usb' / 'probe_drive.py'} --yes /dev/sdb"])
        sdb = [c for c in r.cmds if "/dev/sdb" in c and c not in probe]
        self.assertEqual(sdb[0], f"HOST: {sys.executable} {ms.REPO / 'usb' / 'write_image.py'} --yes {img} /dev/sdb")
        self.assertIn("/dev/sdb\n", r.inputs)          # the typed name answers write_image.py's question
        writes = [c for c in sdb if "--ro" not in c and "--check" not in c and "self_test.py" not in c]
        self.assertEqual(writes, [sdb[0]])                              # only write_image.py writes the drive
        checks = sdb[1:]
        self.assertEqual(len(checks), 2, checks)
        self.assertRegex(checks[0], r"^DEVICES\[/dev/sdb\] bash \S+with-p1\.sh --ro /dev/sdb .*self_test\.py "
                         r".*--image /dev/sdb --quick @P1@$")
        self.assertRegex(checks[1], r"^DEVICES\[/dev/sdb\] bash \S+write-tail\.sh .*--check --image /dev/sdb$")
        self.assertEqual([c for c in r.cmds if c.startswith("DEVICES")], checks)   # no other step sees a drive
        self.assertLess(joined.find("write-tail.sh --root " + str(self.root) + " --check --image " + img),
                        joined.find(sdb[0]))                            # the image is checked before the drive

    def test_real_drive_without_the_usb_rule_stops_before_anything(self):
        rc, out, r = self.real_drive(access=False)
        self.assertEqual(rc, 1, out)
        self.assertIn("you cannot write /dev/sdb as yourself", out)
        self.assertIn("bash setup-dev.sh --install --with rootless", out)
        joined = "\n".join(r.cmds)
        self.assertNotIn("stage.py", joined)                            # asked at the start: nothing ran
        self.assertNotIn("write_image.py", joined)

    def test_real_drive_write_failure_says_do_not_use(self):
        rc, out, _r = self.real_drive(fail={"write_image.py": 1})
        self.assertEqual(rc, 1, out)
        self.assertIn("FAILED at step 10", out)
        self.assertIn("The drive is not finished; do not use it yet.", out)
        self.assertRegex(out, r"To carry on .*--container")

    def test_resume_command_keeps_container(self):
        self.staging("usb64")
        self.mark_done("download:{p}", "stage:{p}", profile="usb64")
        r = FakeContainerRunner(fail={"build-mint.sh": 1})
        rc, out = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)], r)
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"To carry on .*--practice --container")

    def test_files_left_by_sudo_runs_stop_with_the_chown_command(self):
        """DEV's first --container run (2026-12-14): phase2/build.lock, made by an earlier sudo run, belonged to
        root, so build-mint.sh in the rootless container stopped with "Permission denied". Now make-stick stops at
        step 1, before anything runs, and names the one command that hands the files back."""
        self.staging("usb64")
        (self.root / "phase2" / "cache").mkdir(parents=True)
        (self.root / "phase2" / "build.lock").write_text("")
        out = self.tmp / "out"
        (out / "phase2" / "layers").mkdir(parents=True)
        mine = os.stat(self.root / "phase2").st_uid
        r = FakeContainerRunner()
        real_lstat = Path.lstat
        theirs = {self.root / "phase2" / "build.lock", self.root / "phase2" / "cache", out / "phase2"}

        def lstat(p):                                 # these three "belong to root" (made by a sudo run)
            st = real_lstat(p)
            if p in theirs:
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, mine + 1) + tuple(st)[5:])
            return st
        with mock.patch.object(Path, "lstat", lstat), mock.patch.object(ms.os, "getuid", lambda: mine):
            rc, log = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root),
                                  "--out", str(out)], r)
        self.assertEqual(rc, 1, log)
        self.assertIn("FAILED at step 1", log)
        self.assertIn("belong to root", log)
        self.assertIn(f'sudo chown -R "$USER:" {self.root / "phase2" / "build.lock"} {self.root / "phase2" / "cache"} '
                      f'{out / "phase2"}', log)
        self.assertEqual([c for c in r.cmds if "build.sh" in c or "podman" in c], [])   # nothing ran
        with mock.patch.object(ms.os, "getuid", lambda: mine):                         # all yours: no stop
            rc, log = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root),
                                  "--out", str(out)], FakeContainerRunner())
        self.assertNotIn("belong to root", log)

    def test_missing_podman_names_the_install(self):
        r = FakeContainerRunner()
        r.podman = "no-such-podman-here"
        rc, out = self.build(["--profile", "usb64", "--practice", "--container", "--root", str(self.root)], r)
        self.assertEqual(rc, 1, out)
        self.assertIn("podman is not installed", out)
        self.assertIn("setup-dev.sh --install --with rootless", out)

    def test_wrap_gives_the_container_only_what_it_needs(self):
        cr = ms.ContainerRunner(podman="podman")
        cr.image = "localhost/emergency-info-builder:x"
        cr.folders = [self.root, self.root, self.tmp / "out"]
        cr.env = {"INFO_PREPPER_ROOT": str(self.root)}
        full = cr.wrap([sys.executable, "content/stage.py", "link"], interactive=True)
        self.assertEqual(full[:3], ["podman", "run", "--rm"])
        joined = " ".join(full)
        self.assertIn("--cap-add SYS_ADMIN --device /dev/fuse", joined)
        self.assertIn(" --tz=local ", joined)                          # DEV 2026-12-15: log times in your zone
        self.assertIn(f"-v {ms.REPO}:{ms.REPO}:ro", joined)              # the repo read-only
        self.assertEqual(joined.count(f"-v {self.root}:{self.root}"), 1)  # each folder once
        self.assertIn(f"-v {self.tmp / 'out'}:{self.tmp / 'out'}", joined)
        self.assertNotIn("--privileged", joined)
        for limit in ("--cpus", "--cpuset", "--cpu-quota", "--cpu-period", "--cpu-shares"):   # DEV 2026-12-13: all cores
            self.assertNotIn(limit, joined)
        self.assertNotIn("/dev/sd", joined)                              # no host disk
        cr.devices = ["/dev/sdb"]
        self.assertIn("--device /dev/sdb:/dev/sdb", " ".join(cr.wrap(["true"])))
        self.assertNotIn(" -v /:", joined)
        self.assertIn(" -i ", joined)
        self.assertEqual(full[-3:], ["python3", "content/stage.py", "link"])


@unittest.skipUnless(os.environ.get("INFO_PREPPER_PODMAN_TEST") == "1" and os.geteuid() != 0
                     and shutil.which("podman"), "real rootless podman run: INFO_PREPPER_PODMAN_TEST=1 as a plain user")
class ContainerPracticeReal(unittest.TestCase):
    """docs/rootless-build.md 4b: the real make-stick.py --practice --container as a plain user (CI job
    `rootless`): builds the builder image, then steps 1 to 9 in it; sudo must never run."""

    def test_rootless_practice_passes_without_sudo(self):
        tmp, root, _state, env = Practice.setup_build(self)
        fake = tmp / "bin"
        fake.mkdir()
        (fake / "sudo").write_text(f"#!/bin/sh\necho \"$*\" >> {tmp / 'sudo-called'}\nexit 1\n")
        (fake / "sudo").chmod(0o755)
        env = dict(env, PATH=f"{fake}:{env['PATH']}")
        env.pop("INFO_PREPPER_ALLOW_ROOT", None)
        res = subprocess.run([sys.executable, str(REPO / "make-stick.py"), "--profile", "usb64", "--practice",
                              "--container", "--root", str(root)], env=env, capture_output=True, text=True,
                             timeout=1800, stdin=subprocess.DEVNULL, check=False)
        log = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, log[-6000:])
        self.assertIn("RESULT: PASS", log)
        self.assertIn("ALL OK:", log)
        self.assertIn("(in the builder container)", log)
        image = subprocess.run(["bash", str(REPO / "phase2" / "builder" / "build.sh"), "--tag"], capture_output=True,
                               text=True, check=True).stdout.strip().splitlines()[-1]
        cores = subprocess.run(["podman", "run", "--rm", "--network", "none", image, "nproc"], capture_output=True,
                               text=True, check=False).stdout.strip()
        self.assertEqual(cores, str(len(os.sched_getaffinity(0))))   # DEV 2026-12-13: every processor of the host
        self.assertFalse((tmp / "sudo-called").exists(), "sudo was called")
        img = root / "work" / "make-stick" / "practice-usb64.img"
        self.assertEqual(img.stat().st_size, 64 * GB)
        self.assertEqual(img.stat().st_uid, os.getuid())             # yours, not a sub-user id


@unittest.skipUnless(shutil.which("rsync"), "needs rsync")
class Update(Base):
    """--update (DEV 2026-12-23): changed files straight onto a finished stick. The stick is a folder here: the
    mount is faked, rsync and usb/self_test.py's checksum part are real."""

    def setUp(self):
        super().setUp()
        self.stick = self.tmp / "stick"
        self.content = self.root / "staging" / "usb128" / "info_partition"
        self.put("01-medical/book.pdf", "book")
        self.put("05-wikipedia/wiki_2026-10.zim", "october")
        self.put("04-food/farm.pdf", "farm")
        self.seal()
        shutil.copytree(self.content, self.stick)
        (self.stick / "my-notes.txt").write_text("mine")
        self.drive = disk("sdb", 128, children=[part("sdb1", "EMERGENCY", "info_partition")])
        self.check_fails = False
        self.mounts = []

    def put(self, rel, text):
        f = self.content / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def seal(self):
        sums = stage.CHECKSUMS
        lines = [f"{stage.sha256_file(p)}  {p.relative_to(self.content).as_posix()}\n"
                 for p in sorted(self.content.rglob("*")) if p.is_file() and p.name != sums]
        (self.content / sums).write_text("".join(lines))

    def update(self, *extra, answers="sdb\n", change=None, rsync=None):
        """One --update run; change() is what the downloads and staging do."""
        test = self
        r = FakeRunner(drives=[self.drive])

        def call(cmd, **kw):
            line = " ".join(map(str, cmd))
            if cmd[0] == "rsync":
                r.cmds.append(line)
                if rsync:
                    return rsync(cmd), ""
                return subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL).returncode, ""
            if "self_test.py" in line:
                r.cmds.append(line)
                log = next((cmd[i + 1] for i, c in enumerate(cmd) if c == "--only-copied"), None)
                names = None if log is None else {x.split(" ", 1)[1] for x in Path(log).read_text().splitlines()}
                test.checked = names
                _n, bad, _x = stage.verify_folder(test.stick, progress=False, only=names)
                same = (test.stick / stage.CHECKSUMS).read_text() == (test.content / stage.CHECKSUMS).read_text()
                return (1 if bad or not same or test.check_fails else 0), ""
            if " link " in line and change:
                change()
                test.seal()
            return FakeRunner.call(r, cmd, **kw)
        r.call = call

        def mount(build, readonly):
            test.mounts.append(readonly)
            return test.stick
        with mock.patch.object(ms.Build, "mount_stick", mount):
            rc, out = self.build(["--profile", "usb128", "--root", str(self.root), "--ask-above", "99", "--update", *extra],
                                 r, answers)
        return rc, out, r

    def newer(self):
        (self.content / "05-wikipedia/wiki_2026-10.zim").unlink()
        self.put("05-wikipedia/wiki_2026-12.zim", "december")
        self.put("01-medical/book.pdf", "BOOK")              # same name, same size

    def files(self):
        return sorted(p.relative_to(self.stick).as_posix() for p in self.stick.rglob("*") if p.is_file())

    def test_copies_only_changes_deletes_old_ones_and_keeps_your_files(self):
        rc, out, r = self.update(change=self.newer)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.files(), ["01-medical/book.pdf", "04-food/farm.pdf", "05-wikipedia/wiki_2026-12.zim",
                                        "CHECKSUMS.sha256", "my-notes.txt"])
        self.assertEqual((self.stick / "01-medical/book.pdf").read_text(), "BOOK")
        self.assertEqual(self.checked, {"01-medical/book.pdf", "05-wikipedia/wiki_2026-12.zim"})   # farm.pdf not read
        self.assertIn("2 file(s) copied, 1 deleted", out)
        self.assertEqual(self.mounts, [True, False, True])   # looked at, written, then read back from a new mount
        joined = "\n".join(r.cmds)
        for never in ("make-usb.sh", "write_image.py", "write-tail.sh", "build-mint.sh", "probe_drive.py", "losetup"):
            self.assertNotIn(never, joined)
        self.assertEqual(list((self.root / "work" / "make-stick").glob("update-S1.json")), [])

    def test_nothing_new_copies_nothing(self):
        rc, out, r = self.update()
        self.assertEqual(rc, 0, out)
        self.assertFalse([c for c in r.cmds if c.startswith("rsync")])
        self.assertIn("To copy: 0 file(s)", out)

    def test_other_file_times_copy_nothing(self):
        """A stick written with another clock or time zone must not be copied again: checksums decide."""
        os.utime(self.stick / "04-food/farm.pdf", (1, 1))
        _rc, _out, r = self.update()
        self.assertFalse([c for c in r.cmds if c.startswith("rsync")])

    def test_cancel_changes_nothing(self):
        before = self.files()
        rc, out, r = self.update(answers="no\n", change=self.newer)
        self.assertEqual(rc, 1)
        self.assertIn("cancelled", out)
        self.assertEqual(self.files(), before)
        self.assertFalse([c for c in r.cmds if " download " in c and "plan" not in c])

    def test_only_finished_sticks_are_offered(self):
        for drive in (disk("sdb", 128), disk("sdb", 128, children=[part("sdb1", "BACKUP")]),
                      disk("sda", 500, tran="sata", rm=False, children=[part("sda1", "EMERGENCY", "info_partition")])):
            self.drive = drive
            rc, out, _r = self.update(change=self.newer)
            self.assertEqual(rc, 1)
            self.assertIn("no finished EMERGENCY stick", out)
        self.assertEqual(self.mounts, [])

    def test_stick_without_a_checksum_list_is_refused(self):
        (self.stick / "CHECKSUMS.sha256").unlink()
        rc, out, _r = self.update(change=self.newer)
        self.assertEqual(rc, 1)
        self.assertIn("not a finished stick", out)

    def test_content_lost_after_the_question_stops_before_the_stick_changes(self):
        """A download that went missing must not delete gigabytes you were not asked about."""
        with open(self.stick / "04-food/farm.pdf", "r+b") as f:
            f.truncate(2 * GB)                               # sparse
        rc, out, _r = self.update(change=lambda: (self.content / "04-food/farm.pdf").unlink())
        self.assertEqual(rc, 1)
        self.assertIn("you agreed to", out)
        self.assertTrue((self.stick / "04-food/farm.pdf").exists())

    def test_another_profiles_stick_needs_DELETE_typed(self):
        self.put("05-wikipedia/other.zim", "x")
        self.seal()
        shutil.copy(self.content / "CHECKSUMS.sha256", self.stick)
        with open(self.stick / "05-wikipedia/other.zim", "wb") as f:
            f.truncate(20 * GB)
        (self.content / "05-wikipedia/other.zim").unlink()
        self.seal()
        rc, out, _r = self.update()
        self.assertEqual(rc, 1)
        self.assertIn("really this stick's profile?", out)
        self.assertTrue((self.stick / "05-wikipedia/other.zim").exists())
        rc, out, _r = self.update(answers="DELETE\n")
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.stick / "05-wikipedia/other.zim").exists())

    def test_not_enough_room_changes_nothing(self):
        with mock.patch.object(ms, "UPDATE_SPARE", 10 ** 18):
            rc, out, r = self.update(change=self.newer)
        self.assertEqual(rc, 1)
        self.assertIn("not enough room on the stick", out)
        self.assertFalse([c for c in r.cmds if c.startswith("rsync")])
        self.assertIn("05-wikipedia/wiki_2026-10.zim", self.files())

    def test_interrupted_copy_is_finished_and_checked_by_the_next_run(self):
        def half(_cmd):
            (self.stick / "05-wikipedia/wiki_2026-12.zim").write_text("decembeX")      # cut off
            return 20
        rc, out, _r = self.update(change=self.newer, rsync=half)
        self.assertEqual(rc, 1)
        self.assertIn("only partly updated", out)
        self.assertIn("--update", out.split("To carry on")[1])
        rc, out, _r = self.update()
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.stick / "05-wikipedia/wiki_2026-12.zim").read_text(), "december")
        self.assertEqual(self.checked, {"01-medical/book.pdf", "05-wikipedia/wiki_2026-12.zim"})

    def test_failed_check_copies_those_files_again(self):
        self.check_fails = True
        rc, out, _r = self.update(change=self.newer)
        self.assertEqual(rc, 1)
        self.assertIn("did NOT pass", out)
        self.check_fails = False
        rc, out, r = self.update()
        self.assertEqual(rc, 0, out)
        self.assertTrue([c for c in r.cmds if c.startswith("rsync")])
        self.assertIn("2 file(s) copied", out)

    def test_a_path_that_leaves_the_stick_is_never_deleted(self):
        self.assertEqual(ms.read_sums("a  ../x\nb  /etc/x\nc  ok/x\nd  a/../../x\n"), {"ok/x": "c"})

    def test_refresh_reaches_plan_and_download_and_the_resume_command(self):
        rc, out, r = self.update("--refresh", "map-a")
        self.assertEqual(rc, 0, out)
        for sub in (" plan ", " download "):
            self.assertTrue(any(sub in c and c.endswith("--refresh map-a") for c in r.cmds), r.cmds)
        b = ms.Build(ms.parse_args(["--profile", "usb128", "--update", "--refresh", "map-a"]), r)
        self.assertEqual(b.resume_cmd(), "./make-stick.py --profile usb128 --update --refresh map-a")

    def test_dry_run_mounts_nothing(self):
        rc, out, _r = self.update("--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("could be updated: sdb", out)
        self.assertEqual(self.mounts, [])

    def test_does_not_go_with_practice(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ms.parse_args(["--profile", "usb128", "--update", "--practice"])

    def test_container_mounts_with_udisks_and_no_sudo(self):
        cmds = []
        b = ms.Build(ms.parse_args(["--profile", "usb128", "--update", "--container"]), None)
        b.drive = {"dev": "/dev/sdb", "name": "sdb"}
        b.run = mock.Mock()
        b.run.call = lambda cmd, **kw: (cmds.append((" ".join(cmd), kw.get("host"))),
                                        (0, "Mounted /dev/sdb1 at /media/me/EMERGENCY.\n"))[1]
        with mock.patch.object(ms, "mounted_parts", lambda dev: ["/dev/sdb1"]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(b.mount_stick(readonly=True), Path("/media/me/EMERGENCY"))
            b.unmount()
        self.assertEqual(cmds, [("udisksctl unmount -b /dev/sdb1", True), ("udisksctl mount -b /dev/sdb1 -o ro", True),
                                ("sync", True), ("udisksctl unmount -b /dev/sdb1", True)])


@unittest.skipUnless(os.geteuid() == 0 and tools_present(),
                     "needs root and gdisk, exfatprogs, dosfstools, mtools, e2fsprogs, rsync, poppler-utils")
class Practice(unittest.TestCase):
    """The real make-stick.py --practice on a sparse 64 GB image (only a few MB are written)."""

    def setup_build(self):
        """A build folder with tiny staged content and a fake boot system build (steps 2 to 5 done)."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        root = tmp / "build"
        content = root / "staging" / "usb64" / "info_partition"
        store = root / "downloads" / "practice"
        store.mkdir(parents=True)
        for d in FOLDERS:
            (content / d).mkdir(parents=True)
            (store / f"{d}.txt").write_text(f"Practice file for {d}\n")
            os.symlink(os.path.relpath(store / f"{d}.txt", content / d), content / d / "practice.txt")
        shutil.copy(REPO / "usb" / "start-here" / "START-HERE.pdf", content)
        shutil.copy(REPO / "usb" / "profiles" / "PROFILES.pdf", content)
        (content / "PERMISSIONS.txt").write_text(f"{stage.PERMISSIONS_TITLE}\n\n(Practice copy.)\n")
        subprocess.run([sys.executable, str(REPO / "content" / "stage.py"), "--root", str(root), "checksums",
                        "--profile", "usb64"], check=True, capture_output=True)
        out = root / "phase2" / "out"                  # a fake boot system build, as tests/test_write_tail.sh
        for d in ("esp/EFI/BOOT", "esp/boot/grub", "esp/casper", "live/casper", "live/.disk"):
            (out / d).mkdir(parents=True)
        (out / "esp/EFI/BOOT/BOOTX64.EFI").write_text("fake grub\n")
        (out / "esp/boot/grub/grub.cfg").write_text("search --file /prepper-boot.id\nmenuentry 'Start' {\n"
                                                    "    linux /casper/vmlinuz boot=casper quiet splash ---\n}\n")
        (out / "esp/casper/vmlinuz").write_bytes(os.urandom(300000))
        (out / "esp/casper/initrd").write_bytes(os.urandom(100000))
        (out / "esp/prepper-boot.id").write_text("test-build-1\n")
        (out / "live/casper/filesystem.squashfs").write_bytes(os.urandom(500000))
        (out / "live/casper/filesystem.size").write_text("12345\n")
        (out / "live/.disk/casper-uuid-generic").write_text("fake\n")
        (out / "BUILD-INFO.txt").write_text("build:   test-build-1\nchroot:  done\n")
        # Legacy BIOS images shaped like GRUB's (write-tail.sh checks them; see tests/test_write_tail.sh).
        (out / "bios").mkdir()
        (out / "bios/boot.img").write_bytes(os.urandom(510) + b"\x55\xaa")
        core = bytearray(os.urandom(3 * 512 - 100))
        core[488:512] = bytes(12) + struct.pack("<QHH", 2, 2, 0x820)
        (out / "bios/core.img").write_bytes(bytes(core))
        state = root / "work" / "make-stick" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"done": {k: "2026-12-07" for k in
                                              ("tools", "download:usb64", "stage:usb64", "build")}}))
        env = dict(os.environ, INFO_PREPPER_ALLOW_ROOT="1", XDG_CONFIG_HOME=str(tmp / "config"))
        env.pop("INFO_PREPPER_ROOT", None)
        return tmp, root, state, env

    def make_stick(self, root, env, *extra):
        res = subprocess.run([sys.executable, str(REPO / "make-stick.py"), "--profile", "usb64", "--practice",
                              "--root", str(root), *extra], env=env, capture_output=True, text=True, timeout=600,
                             stdin=subprocess.DEVNULL, check=False)
        return res, res.stdout + res.stderr

    def test_practice_run_passes(self):
        _tmp, root, state, env = self.setup_build()
        res, log = self.make_stick(root, env)
        self.assertEqual(res.returncode, 0, log)
        self.assertRegex(log, r"PASS: drive loop\d+ \(practice image, 64 GB\) is ready \(profile usb64\)")
        self.assertIn("RESULT: PASS", log)                 # usb/self_test.py
        self.assertIn("ALL OK: /dev/loop", log)            # write-tail.sh --check
        img = root / "work" / "make-stick" / "practice-usb64.img"
        self.assertTrue(img.exists())                      # kept for the next practice run (DEV A2 2026-12-09)
        self.assertEqual(json.loads(state.read_text()), {"done": {}})
        attached = subprocess.run(["losetup", "-a"], capture_output=True, text=True, check=False).stdout
        self.assertNotIn("practice-usb64.img", attached)

    def test_second_run_copies_only_changes_and_deletes_removed_files(self):
        """DEV A2/A3 2026-12-09: the kept image is not erased; changed files are copied, removed ones deleted,
        and self_test.py (checksums) passes; --fresh-image starts over."""
        _tmp, root, state, env = self.setup_build()
        res, log = self.make_stick(root, env)
        self.assertEqual(res.returncode, 0, log)
        content = root / "staging" / "usb64" / "info_partition"
        (content / "02-maps" / "practice.txt").unlink()                     # removed from staging
        store = root / "downloads" / "practice"
        (store / "01-medical.txt").write_text("Changed practice file, longer than before\n")
        state.write_text(json.dumps({"done": {k: "2026-12-07" for k in
                                              ("tools", "download:usb64", "stage:usb64", "build")}}))
        subprocess.run([sys.executable, str(REPO / "content" / "stage.py"), "--root", str(root), "checksums",
                        "--profile", "usb64"], check=True, capture_output=True)
        res, log = self.make_stick(root, env)
        self.assertEqual(res.returncode, 0, log)
        self.assertIn("image kept: not erased", log)
        self.assertNotIn("make-usb.sh", log.split("Step 7 of 11")[1].split("Step 8 of 11")[0].replace(
            "(usb/make-usb.sh)", ""))
        self.assertIn("RESULT: PASS", log)                 # checksums of the changed file match
        self.assertIn("Checking only the 2 file(s) copied", log)   # the changed file and CHECKSUMS.sha256
        self.assertIn("PASS  Checksums: the 1 copied file(s) match, all 8 files are there", log)   # CHECKSUMS.sha256 is not in its own list
        self.assertFalse(img_log(root).exists())
        self.assertIn("ALL OK: /dev/loop", log)            # boot system written again with --replace
        img = root / "work" / "make-stick" / "practice-usb64.img"
        loop = subprocess.run(["losetup", "-fP", "--show", str(img)], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.addCleanup(subprocess.run, ["losetup", "-d", loop], check=False)
        if not os.path.exists(loop + "p1"):                 # no udev (containers)
            subprocess.run(["partx", "-u", loop], check=False)
        names = subprocess.run(["fsck.exfat", "-n", loop + "p1"], capture_output=True,
                               text=True, check=False)
        self.assertEqual(names.returncode, 0, names.stdout + names.stderr)   # file system still clean
        mnt = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, mnt, True)
        if subprocess.run(["mount", "-t", "exfat", "-o", "ro", loop + "p1", str(mnt)], check=False).returncode:
            subprocess.run(["mount.exfat-fuse", "-o", "ro", loop + "p1", str(mnt)], check=True)
        try:
            self.assertFalse((mnt / "02-maps" / "practice.txt").exists())   # deleted on the drive too
            self.assertIn("Changed practice file", (mnt / "01-medical" / "practice.txt").read_text())
        finally:
            subprocess.run(["umount", str(mnt)], check=False)
        subprocess.run(["losetup", "-d", loop], check=False)
        state.write_text(json.dumps({"done": {k: "2026-12-07" for k in
                                              ("tools", "download:usb64", "stage:usb64", "build")}}))
        res, log = self.make_stick(root, env, "--fresh-image")
        self.assertEqual(res.returncode, 0, log)
        self.assertIn("replaced by a new one (--fresh-image)", log)
        self.assertIn("RESULT: PASS", log)
        self.assertIn("Checking every file", log)          # a new image: the full check

    def test_update_a_finished_stick_in_place(self):
        """--update end to end on a loop device: real mounts, rsync onto exFAT, self_test.py on a new mount."""
        tmp, root, state, env = self.setup_build()
        size = 64 * 10 ** 9
        stick = tmp / "stick.bin"
        with open(stick, "wb") as f:
            f.truncate(size)
        loop = subprocess.run(["losetup", "-f", "--show", str(stick)], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.addCleanup(subprocess.run, ["losetup", "-d", loop], check=False)
        self.addCleanup(subprocess.run, ["partx", "-d", loop], check=False, stderr=subprocess.DEVNULL)
        subprocess.run(["partx", "-d", loop], check=False, stderr=subprocess.DEVNULL)     # an earlier loop drive's
        name = os.path.basename(loop)
        # Without udev (containers) lsblk does not know a loop partition's names, so a wrapper adds them.
        fake = tmp / "bin" / "lsblk"
        fake.parent.mkdir()
        fake.write_text(f"""#!{sys.executable}
import json, subprocess, sys
out = subprocess.run([{shutil.which("lsblk")!r}, *sys.argv[1:]], capture_output=True, text=True).stdout
if "-J" in sys.argv:
    data = json.loads(out)
    for d in data["blockdevices"]:
        for c in d.get("children") or []:
            if c.get("path") == {loop + "p1"!r}:
                c.update(label="EMERGENCY", partlabel="info_partition")
    out = json.dumps(data)
print(out, end="")
""")
        fake.chmod(0o755)
        env = dict(env, INFO_PREPPER_TEST_LOOP_DRIVE=loop)

        def run(*extra):
            res = subprocess.run([sys.executable, str(REPO / "make-stick.py"), "--profile", "usb64", "--root", str(root),
                                  *extra], env=env, capture_output=True, text=True, timeout=900, input=name + "\n",
                                 check=False)
            return res.returncode, res.stdout + res.stderr
        rc, log = run()
        self.assertEqual(rc, 0, log)
        def boot_part():                                   # the start of the boot partitions, after info_partition
            with open(stick, "rb") as f:
                f.seek(56 * 10 ** 9)
                return hashlib.sha256(f.read(500 * MIB)).hexdigest()
        tail = boot_part()
        content, store = root / "staging" / "usb64" / "info_partition", root / "downloads" / "practice"
        (content / "02-maps" / "practice.txt").unlink()
        (store / "01-medical.txt").write_text("Changed practice file\n")
        subprocess.run([sys.executable, str(REPO / "content" / "stage.py"), "--root", str(root), "checksums",
                        "--profile", "usb64"], check=True, capture_output=True)
        state.write_text(json.dumps({"done": {k: "2026-12-07" for k in
                                              ("tools", "download:usb64:update", "stage:usb64:update")}}))
        subprocess.run(["partx", "-u", loop], check=False)
        env["PATH"] = f"{fake.parent}:{env['PATH']}"
        rc, log = run("--update")
        self.assertEqual(rc, 0, log)
        self.assertIn("1 file(s) copied, 1 deleted", log)
        self.assertIn("RESULT: PASS", log)
        self.assertIn("Checking only the 1 file(s) copied", log)
        self.assertEqual(boot_part(), tail)                    # the boot system is untouched
        fsck = subprocess.run(["fsck.exfat", "-n", loop + "p1"], capture_output=True, text=True, check=False)
        self.assertEqual(fsck.returncode, 0, fsck.stdout + fsck.stderr)
        self.assertNotIn(loop, Path("/proc/self/mounts").read_text())

    def test_real_flow_writes_the_image_to_a_used_drive(self):
        """DEV A1 2026-12-11, end to end: steps 6 to 11 without --practice, with a 64 GB loop device as the
        USB drive (INFO_PREPPER_TEST_LOOP_DRIVE, tests only), full of old data. The image is made to its exact
        size, checked, written in one pass and read back; then the drive passes its own checks."""
        tmp, root, _state, env = self.setup_build()
        size = 64 * 10 ** 9 + 7 * 512                          # not a round number: the image follows it
        stick = tmp / "stick.bin"
        old = b"OLD!" * (1024 * 256)                           # 1 MiB of old data
        p3_inside = 111327232 * 512 + 10 ** 9                  # in prepper_live (write-tail.sh's layout here)
        with open(stick, "wb") as f:
            f.truncate(size)
            for where in (0, 30 * 10 ** 9, p3_inside, size - 100 * 1024 ** 2):
                f.seek(where)
                f.write(old)
            f.seek(0x8001)
            f.write(b"CD001")                                  # an old installer stick's ISO 9660 signature
        loop = subprocess.run(["losetup", "-f", "--show", str(stick)], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.addCleanup(subprocess.run, ["losetup", "-d", loop], check=False)
        env = dict(env, INFO_PREPPER_TEST_LOOP_DRIVE=loop)
        res = subprocess.run([sys.executable, str(REPO / "make-stick.py"), "--profile", "usb64", "--root",
                              str(root)], env=env, capture_output=True, text=True, timeout=900,
                             input=os.path.basename(loop) + "\n", check=False)
        log = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, log)
        self.assertIn(f"exactly the size of {os.path.basename(loop)} ({size:,} bytes)", log)
        self.assertIn("RESULT: PASS", log)
        self.assertIn("OK: " + loop + " holds the image", log)                 # write_image.py read it back
        self.assertIn("Checksums: not checked (--quick)", log)                 # step 11: no second full read
        self.assertRegex(log, r"PASS: drive loop\d+ \(unknown model, 64 GB\) is ready")
        img = root / "images" / f"usb64-{size}.img"
        self.assertEqual(img.stat().st_size, size)
        with open(stick, "rb") as f, open(img, "rb") as g:
            for where, kept in ((0, False), (30 * 10 ** 9, True), (p3_inside, False),
                                (size - 100 * 1024 ** 2, True), (size - 1024 ** 2, False)):
                f.seek(where)
                g.seek(where)
                got = f.read(1024 ** 2)
                if kept:                                       # free space and the empty tail: not written
                    self.assertEqual(got, old, where)
                else:                                          # same as the image (zeros where it has none)
                    self.assertEqual(got, g.read(1024 ** 2), where)
        subprocess.run(["partx", "-u", loop], check=False)
        if not os.path.exists(loop + "p1"):
            subprocess.run(["partx", "-a", loop], check=False)
        fsck = subprocess.run(["fsck.exfat", "-n", loop + "p1"], capture_output=True, text=True, check=False)
        self.assertEqual(fsck.returncode, 0, fsck.stdout + fsck.stderr)
        kind = subprocess.run(["blkid", "-p", "-o", "value", "-s", "PTTYPE", loop], capture_output=True,
                              text=True, check=False).stdout.strip()
        self.assertEqual(kind, "gpt")                          # the old ISO 9660 signature is gone

    def test_practice_boot_starts_the_finished_image(self):
        """--boot with a fake QEMU: it gets the finished practice image (loop device detached) and the
        image is kept after the VM closes."""
        tmp, root, _state, env = self.setup_build()
        fake = tmp / "bin"
        fake.mkdir()
        seen = tmp / "qemu-seen"
        # Records its arguments, the partitions and the boot menu (--wifi) of the image it is given.
        (fake / "qemu-system-x86_64").write_text(r"""#!/bin/bash
[ "$*" = "-display help" ] && { echo none; exit 0; }
printf '%s\n' "$@" > "$SEEN"
img=$(printf '%s\n' "$@" | sed -n 's/^if=none,id=stick,format=raw,file=//p')
sgdisk -p "$img" >> "$SEEN" 2>&1
losetup -j "$img" >> "$SEEN"
o=$(sgdisk -i 2 "$img" | sed -n 's/^First sector: \([0-9]*\).*/\1/p')
MTOOLS_SKIP_CHECK=1 mtype -i "$img@@$((o * 512))" ::/boot/grub/grub.cfg >> "$SEEN"
""")
        (fake / "qemu-system-x86_64").chmod(0o755)
        env = dict(env, PATH=f"{fake}:{env['PATH']}", SEEN=str(seen))
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        res, log = self.make_stick(root, env, "--boot", "--firmware", "bios")
        self.assertEqual(res.returncode, 0, log)
        self.assertIn("Boot the practice drive in a virtual machine (legacy BIOS)", log)
        got = seen.read_text()
        self.assertIn("practice-usb64.img", got)
        self.assertIn("-vnc", got)                              # no desktop in CI: VNC
        for name in ("info_partition", "prepper_boot", "prepper_live", "prepper_bios"):
            self.assertIn(name, got)                            # the finished stick, all four partitions
        self.assertIn("modules-load=mac80211_hwsim", got)       # --wifi: the pretend WiFi chip
        self.assertNotIn("/dev/loop", got)                      # no loop device holds it any more
        self.assertTrue((root / "work" / "make-stick" / "practice-usb64.img").exists())   # kept (DEV A2)


if __name__ == "__main__":
    unittest.main()
