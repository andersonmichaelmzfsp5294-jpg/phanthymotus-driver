from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deep_robotics.lynx_m20_pro.pro_state import CARDS, ProStateNodes, ReadOnlyNative, build_bundle
from deep_robotics.lynx_m20_pro.main import DRIVER_ID, validate_config

DIR = ROOT / "deep_robotics/lynx_m20_pro"

class String:
    def __init__(self):
        self.data = ""

class Publisher:
    def __init__(self): self.messages = []
    def publish(self, msg): self.messages.append(json.loads(msg.data))

class Robot:
    def __init__(self): self.subs = {}
    def create_subscription(self, cls, topic, callback, depth):
        self.subs[topic] = (cls, callback, depth)
        return object()
    def create_publisher(self, *args): raise AssertionError("robot commands forbidden")
    def get_topic_names_and_types(self): return [("/IMU", ["sensor_msgs/msg/Imu"])]
    def get_node_names_and_namespaces(self): return [("robot", "/")]

class Bridge:
    def __init__(self): self.pubs = {}; self.stopped = False
    def create_publisher(self, lane, topic, msg_type, **kwargs):
        self.pubs[lane] = Publisher()
        return self.pubs[lane]
    def stop(self): self.stopped = True

class Native:
    calls = []
    def __init__(self, config): self.closed = False
    def request(self, typ, cmd, items=None):
        assert (typ, cmd, items) == (1002, 3, None)
        self.calls.append("query")
        return {"PatrolDevice": {"Type": 1002, "Command": 3, "Items": {"ErrorList": []}}}
    def start(self): raise AssertionError("heartbeat forbidden")
    def close(self): self.closed = True; self.calls.append("close")

class ProMigrationTests(unittest.TestCase):
    def setUp(self):
        Native.calls.clear()
        self.config = yaml.safe_load((DIR / "config.yaml").read_text(encoding="utf8"))
        self.robot = Robot()
        self.bridge = Bridge()
        self.now = 0
        self.nodes = ProStateNodes(self.config, "test", self.robot, self.bridge,
                                  {"imu": object, "joints": object, "motion_info": object},
                                  String, client_factory=Native, clock=lambda: self.now)
        self.bundle = build_bundle(self.nodes)

    def call(self, name, action=None):
        return self.bundle.dispatch(name, {} if action is None else {"action": action})

    def test_manifest_matches_runtime_and_is_independent(self):
        manifest = yaml.safe_load((DIR / "driver.yaml").read_text(encoding="utf8"))
        self.assertEqual(DRIVER_ID, manifest["id"])
        self.assertEqual("lynx-m20-pro", manifest["hardware_model"])
        self.assertEqual(self.config["mcp_port"], manifest["port"])
        expected = {(c["name"], c["type"]) for c in manifest["cards"]}
        actual = {(c["name"], c["type"]) for c in self.bundle.get_all_tools()}
        self.assertEqual(expected, actual)
        self.assertEqual({(k, "sensor") for k in CARDS}, actual)

    def test_only_three_read_only_subscriptions(self):
        self.assertEqual({"/IMU", "/JOINTS_DATA", "/MOTION_INFO"}, set(self.robot.subs))
        self.assertIsNone(self.call("motion"))
        self.assertIsNone(self.call("navigation"))
        self.assertIsNone(self.call("native_device_status"))
        with self.assertRaises(ValueError): self.call("imu", "stand")

    def test_real_contract_shape_and_state_freshness(self):
        for topic, key in [("/IMU", "imu"), ("/JOINTS_DATA", "joints"), ("/MOTION_INFO", "motion_info")]:
            self.assertEqual("waiting_for_data", self.call("state")["data_status"][key]["state"])
            self.robot.subs[topic][1]({"test_value": 123})
            self.assertEqual({"test_value": 123}, self.bridge.pubs[key].messages[-1])
            info = self.call(key, "info")
            self.assertEqual([{"topic": "/test/lynx_m20_pro/" + key, "format": "data/json"}], info["topic_out"])
            self.assertEqual("fresh", self.call("state")["data_status"][key]["state"])
        self.now = 60
        self.assertEqual("stale", self.call("state")["data_status"]["imu"]["state"])

    def test_errors_is_on_demand_only(self):
        self.bundle.start_all()
        self.assertEqual([], Native.calls)
        data = self.call("errors")
        self.assertEqual([], data["PatrolDevice"]["Items"]["ErrorList"])
        self.assertEqual(["query", "close"], Native.calls)
        with self.assertRaises(ValueError): self.nodes.native.request(2, 22, {})
        with self.assertRaises(ValueError): self.nodes.native.request(1002, 3, {"unexpected": 1})

    def test_graph_and_capabilities_are_truthful(self):
        self.assertEqual(1, len(self.call("ros_graph")["topics"]))
        result = self.call("capabilities")
        self.assertEqual(set(CARDS), set(result["available_cards"]))
        self.assertEqual([], result["pro_only_enabled"])
        self.assertFalse(result["hardware_validated"])

    def test_configuration_fails_closed(self):
        validate_config(self.config)
        for patch in ({"model_variant": "standard"}, {"ros": {"robot_domain_id": 0, "core_domain_id": 0}}):
            cfg = dict(self.config, **patch)
            with self.assertRaises(ValueError): validate_config(cfg)

    def test_close_is_idempotent_and_does_not_send_controls(self):
        self.bundle.stop_all()
        self.bundle.stop_all()
        self.assertTrue(self.bridge.stopped)
        self.assertEqual([], Native.calls)

if __name__ == "__main__":
    unittest.main()
