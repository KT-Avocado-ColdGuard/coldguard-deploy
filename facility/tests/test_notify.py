import importlib.util
from pathlib import Path
import unittest


def load_script():
    path = Path(__file__).resolve().parents[1] / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("notification_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCRIPT_PATH = "notify.py"
app = load_script()


class NotificationTests(unittest.TestCase):
    def env(self, result="success"):
        return {"DEPLOY_RESULT": result, "DEPLOY_COMMIT": "b" * 40,
                "RUN_URL": "https://github.com/example/private/actions/runs/1"}

    def release(self):
        return {"source_sha": "a" * 40, "app_images": {
            "collector": "123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/coldguard-prod-collector@sha256:" + "c" * 64}}

    def test_success_and_both_revisions(self):
        message = app.build_message(self.env(), self.release())
        self.assertIn("✅ 시설 배포 완료", message)
        self.assertIn("a" * 40, message)
        self.assertIn("b" * 40, message)
        self.assertIn("별도로 확인", message)

    def test_registry_is_not_disclosed(self):
        message = app.build_message(self.env(), self.release())
        self.assertNotIn("123456789012", message)
        self.assertIn("coldguard-prod-collector@sha256:", message)

    def test_failure_does_not_claim_rollback_succeeded(self):
        message = app.build_message(self.env("failure"), self.release())
        self.assertIn("❌ 시설 배포 실패", message)
        self.assertIn("복구 성공 여부", message)
        self.assertNotIn("복구 완료", message)

    def test_cancelled_is_not_success(self):
        message = app.build_message(self.env("cancelled"), self.release())
        self.assertIn("시설 배포 취소", message)
        self.assertNotIn("✅", message)

    def test_missing_release_still_reports_result(self):
        message = app.build_message(self.env("skipped"), {})
        self.assertIn("확인 불가", message)
        self.assertIn("<https://github.com/", message)


if __name__ == "__main__":
    unittest.main()
