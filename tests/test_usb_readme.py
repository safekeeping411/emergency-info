"""usb/README.md uses the STAGING / INFO_PREPPER_ROOT variables (DEV A1, 2026-12-05)."""
import re
import unittest
from pathlib import Path

README = Path(__file__).resolve().parent.parent / "usb" / "README.md"


class UsbReadmeStaging(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text(encoding="utf-8")

    def test_defines_variables(self):
        self.assertIn('export INFO_PREPPER_ROOT="${USER_CHOICE_ROOT}/full-download"', self.text)
        self.assertIn('STAGING="$INFO_PREPPER_ROOT/staging/$PROFILE"', self.text)
        for prof in ("usb64", "usb128", "usb256"):
            self.assertIn(prof, self.text)

    def test_no_old_example_paths(self):
        self.assertNotIn("~/info-build", self.text)
        self.assertNotIn("--root <root>", self.text)

    def test_commands_use_variables(self):
        self.assertIn('make-usb.sh --yes --staging "$INFO_PREPPER_ROOT"', self.text)
        self.assertIn('self_test.py --staging "$STAGING"', self.text)
        self.assertRegex(self.text, re.escape('rsync -rtvL  --delete --modify-window=1 "$STAGING/info_partition/"'))


if __name__ == "__main__":
    unittest.main()
