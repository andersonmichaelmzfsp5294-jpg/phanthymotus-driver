"""Read-only Pro state adapter; reuses M20 query contracts and native framing."""
from __future__ import annotations

import json
import threading
import time

from common.vendor_runtime import DriverBundle, jsonable
from deep_robotics.lynx_m20.basic_server import BasicServerClient
from deep_robotics.lynx_m20.device import M20StatePlugin


CARDS = ("imu", "joints", "motion_info", "state", "errors", "capabilities", "ros_graph")
DEPTHS = {"imu": 50, "joints": 20, "motion_info": 20}


class ReadOnlyNative:
    """One bounded TCP session per explicitly requested diagnostic query."""
    def __init__(self, config, client_factory=BasicServerClient):
        self.config = config
        self.factory = client_factory
        self.lock = threading.Lock()
        self.enabled = bool(config.get("basic_server", {}).get("enabled", True))
        self.host = config["basic_server"]["host"]

    def request(self, message_type, command, items=None):
        if (message_type, command) != (1002, 3) or items:
            raise ValueError("Only the read-only fault-list query is available")
        if not self.enabled:
            return {"state": "disabled"}
        with self.lock:
            client = self.factory(self.config)
            try:
                return client.request(1002, 3)
            finally:
                client.close()

    def snapshot(self):
        return {"enabled": self.enabled, "host": self.host,
                "mode": "on_demand_read_only", "heartbeat": False}


class ProStateNodes:
    """Own the three confirmed sensor subscriptions; never publish to robot DDS."""
    def __init__(self, config, namespace, robot, bridge, message_types, string_type,
                 client_factory=BasicServerClient, clock=time.monotonic):
        self.config = config
        self.robot = robot
        self.bridge = bridge
        self.native = ReadOnlyNative(config, client_factory)
        self.is_pro = True
        self.rtsp_streams = {}
        self.streams = {}
        self.values = {}
        self.timestamps = {}
        self.lock = threading.Lock()
        self.clock = clock
        self.stale_after_s = float(config["stale_after_s"])
        self.closed = False
        self.subscriptions = []
        for key, depth in DEPTHS.items():
            topic = config["topics"][key]
            output = f"/{namespace}/lynx_m20_pro/{key}"
            pub = bridge.create_publisher(key, output, string_type, queue_depth=2)
            self.streams[key] = {"robot_topic": topic, "topic": output, "format": "data/json"}
            self.subscriptions.append(robot.create_subscription(
                message_types[key], topic, self._callback(key, pub, string_type), depth))

    def _callback(self, key, pub, string_type):
        def receive(msg):
            value = jsonable(msg)
            out = string_type()
            out.data = json.dumps(value, ensure_ascii=False)
            with self.lock:
                if self.closed:
                    return
                self.values[key] = value
                self.timestamps[key] = self.clock()
            pub.publish(out)
        return receive

    def snapshot(self):
        with self.lock:
            values = dict(self.values)
            now = self.clock()
            status = {}
            for key in DEPTHS:
                stamp = self.timestamps.get(key)
                age = None if stamp is None else max(0, now - stamp)
                status[key] = {
                    "state": ("waiting_for_data" if age is None else
                              "fresh" if age <= self.stale_after_s else "stale"),
                    "age_s": age,
                }
        values["data_status"] = status
        values["basic_server"] = self.native.snapshot()
        return values

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
        self.bridge.stop()


class ProStatePlugin(M20StatePlugin):
    def get_tools(self):
        by_name = {t["name"]: t for t in super().get_tools()}
        return [by_name[name] for name in CARDS]

    def start(self):
        # No periodic native heartbeat, no robot control publishers.
        pass

    def dispatch(self, action, args):
        name = args.get("_tool_name")
        if name not in CARDS:
            raise ValueError("Tool is not exposed by this read-only bundle")
        if action not in (name, "info", "start", "stop"):
            raise ValueError("Unsupported read-only action")
        result = super().dispatch(action, args)
        if name == "capabilities" and action == name:
            result["available_cards"] = list(CARDS)
            result["documented_pro"] = result["pro_only_enabled"]
            result["pro_only_enabled"] = []
            result["read_only"] = True
        return result


def build_bundle(nodes):
    return DriverBundle([ProStatePlugin(nodes)])
