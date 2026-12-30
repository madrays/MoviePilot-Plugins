import ast
import re
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock


PLUGIN_SOURCE = Path(__file__).parents[1] / "plugins.v3" / "ugreendiscuz" / "__init__.py"


class _FakeNotificationType:
    SiteMessage = "SiteMessage"


class _FakeLogger:
    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def debug(self, *args, **kwargs):
        pass


def _load_ugreen_methods(fake_requests):
    module = ast.parse(PLUGIN_SOURCE.read_text(encoding="utf-8"))
    plugin_cls = next(
        node
        for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "ugreendiscuz"
    )
    wanted = {"sign", "_perform_checkin"}
    methods = [
        node
        for node in plugin_cls.body
        if isinstance(node, ast.FunctionDef) and node.name in wanted
    ]

    namespace = {
        "re": re,
        "datetime": datetime,
        "requests": fake_requests,
        "logger": _FakeLogger(),
        "NotificationType": _FakeNotificationType,
        "Dict": dict,
        "Any": object,
    }
    cls_node = ast.ClassDef(
        name="_UgreenHarness",
        bases=[],
        keywords=[],
        body=methods,
        decorator_list=[],
    )
    ast.fix_missing_locations(cls_node)
    exec(compile(ast.Module(body=[cls_node], type_ignores=[]), str(PLUGIN_SOURCE), "exec"), namespace)
    return namespace["_UgreenHarness"]


def _make_plugin(fake_requests, *, profile_points=105, last_points=100):
    harness_cls = _load_ugreen_methods(fake_requests)
    obj = harness_cls()
    obj._cookie = "6LQh_2132_auth=valid_token; 6LQh_2132_BBRules_ok=1"
    obj._notify = True
    obj._storage = {}
    if last_points is not None:
        obj._storage["last_points"] = last_points
    obj.history = []
    obj.messages = []

    obj._auto_login = MagicMock(return_value=False)
    obj._oauth_api_login = MagicMock(return_value=False)
    obj._fetch_user_profile = MagicMock(
        return_value={"username": "tester", "uid": "42", "points": profile_points}
    )
    obj.get_data = lambda k: obj._storage.get(k)
    obj.save_data = lambda k, v: obj._storage.__setitem__(k, v)
    obj._save_history = lambda rec: obj.history.append(rec)
    obj.post_message = lambda **kw: obj.messages.append(kw)
    return obj


class _FakeResp:
    def __init__(self, status_code=200, text="", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data

    def json(self):
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


class UgreenDiscuzCheckinTests(unittest.TestCase):
    def test_sign_calls_real_checkin_endpoint_with_formhash(self):
        fake_requests = types.SimpleNamespace(
            get=MagicMock(
                return_value=_FakeResp(
                    text='<input type="hidden" name="formhash" value="a1b2c3d4" /><button>立即签到</button>'
                )
            ),
            post=MagicMock(
                return_value=_FakeResp(
                    json_data={"success": True, "message": "签到成功，获得 1 积分"}
                )
            ),
        )
        plugin = _make_plugin(fake_requests, profile_points=101, last_points=100)

        res = plugin.sign()

        fake_requests.get.assert_called_once()
        self.assertIn("plugin.php?id=ugreen_checkin", fake_requests.get.call_args.args[0])
        fake_requests.post.assert_called_once()
        self.assertIn("plugin.php?id=ugreen_checkin&action=sign", fake_requests.post.call_args.args[0])
        self.assertEqual(
            fake_requests.post.call_args.kwargs["data"],
            {"checkinsubmit": "yes", "formhash": "a1b2c3d4"},
        )
        self.assertEqual(
            fake_requests.post.call_args.kwargs["headers"].get("X-Requested-With"),
            "XMLHttpRequest",
        )
        self.assertEqual(res["status"], "签到成功")
        self.assertIn("签到成功", res["message"])

    def test_sign_reports_already_signed_without_posting(self):
        fake_requests = types.SimpleNamespace(
            get=MagicMock(
                return_value=_FakeResp(
                    text='<button disabled="disabled">今日已签到</button>'
                )
            ),
            post=MagicMock(),
        )
        plugin = _make_plugin(fake_requests, profile_points=102, last_points=100)

        res = plugin.sign()

        fake_requests.get.assert_called_once()
        fake_requests.post.assert_not_called()
        self.assertEqual(res["status"], "今日已签到")
        self.assertEqual(len(plugin.messages), 1)
        self.assertIn("已签到", plugin.messages[0]["title"])

    def test_sign_reports_failure_when_checkin_api_rejects_even_if_points_rose(self):
        fake_requests = types.SimpleNamespace(
            get=MagicMock(
                return_value=_FakeResp(
                    text='<input type="hidden" name="formhash" value="deadbeef" /><button>立即签到</button>'
                )
            ),
            post=MagicMock(
                return_value=_FakeResp(
                    json_data={"success": False, "message": "请先登录后再签到"}
                )
            ),
        )
        plugin = _make_plugin(fake_requests, profile_points=102, last_points=100)

        res = plugin.sign()

        self.assertEqual(res["status"], "签到失败")
        self.assertIn("请先登录", res["message"])
        self.assertEqual(len(plugin.messages), 1)
        self.assertIn("失败", plugin.messages[0]["title"])


if __name__ == "__main__":
    unittest.main()
