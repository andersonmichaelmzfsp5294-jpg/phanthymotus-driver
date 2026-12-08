#!/usr/bin/env python3
"""Independent M20 Pro bundle; robot DDS and Core DDS are process-isolated."""
from __future__ import annotations

import ipaddress
import os
import signal
import socket
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from common.vendor_runtime import load_config, make_handler, resolve_namespace, start_registration
from deep_robotics.lynx_m20_pro.pro_state import ProStateNodes, build_bundle

DRIVER_ID = "deep-robotics-lynx-m20-pro-driver"
SERVER_NAME = "deep-robotics-lynx-m20-pro-device-bundle"


def validate_config(cfg):
    if cfg.get("model_variant") != "pro":
        raise ValueError("This independent bundle requires model_variant=pro")
    ros = cfg["ros"]
    if (ros.get("robot_domain_id"), ros.get("core_domain_id")) != (0, 42):
        raise ValueError("Expected isolated robot domain 0 and Core domain 42")
    network = ipaddress.ip_network(ros["robot_network_cidr"], strict=True)
    if network.version != 4 or not network.is_private or network.prefixlen < 24:
        raise ValueError("Robot network must be a restricted private IPv4 subnet")
    if ipaddress.ip_address(cfg["basic_server"]["host"]) not in network:
        raise ValueError("Native query host must be on the configured robot network")
    if not 0 < float(cfg["stale_after_s"]) <= 60:
        raise ValueError("Invalid staleness threshold")


def configure_robot_profile(config, directory):
    """Bind DDS only to the verified robot-facing IPv4 address; never Core's LAN."""
    import fcntl
    import struct
    ros = config["ros"]
    interface = os.environ.get("NETWORK_INTERFACE") or ros["robot_interface"]
    if not interface or len(interface.encode()) > 15:
        raise ValueError("Invalid network interface")
    network = ipaddress.ip_network(ros["robot_network_cidr"])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        raw = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", interface.encode()))
        address = ipaddress.ip_address(socket.inet_ntoa(raw[20:24]))
        sock.connect((config["basic_server"]["host"], int(config["basic_server"]["tcp_port"])))
        source = ipaddress.ip_address(sock.getsockname()[0])
    if address not in network or address != source:
        raise ValueError("Robot route does not match the configured isolated interface")
    core_profile = Path(ros["core_profile"])
    if not core_profile.is_file():
        raise FileNotFoundError("Company Core DDS isolation profile is required")
    profile = Path(directory) / "robot.xml"
    profile.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<dds xmlns="http://www.eprosima.com"><profiles>
<transport_descriptors><transport_descriptor>
<transport_id>lynx_robot</transport_id><type>UDPv4</type>
<interfaceWhiteList><address>{address}</address></interfaceWhiteList>
</transport_descriptor></transport_descriptors>
<participant profile_name="lynx_robot" is_default_profile="true"><rtps>
<userTransports><transport_id>lynx_robot</transport_id></userTransports>
<useBuiltinTransports>false</useBuiltinTransports>
</rtps></participant></profiles></dds>""", encoding="utf8")
    for key in ("FASTDDS_DEFAULT_PROFILES_FILE", "FASTDDS_BUILTIN_TRANSPORTS", "ROS_DISCOVERY_SERVER"):
        os.environ.pop(key, None)
    os.environ.update(RMW_IMPLEMENTATION="rmw_fastrtps_cpp", ROS_LOCALHOST_ONLY="0",
                      ROS_DOMAIN_ID="0", FASTRTPS_DEFAULT_PROFILES_FILE=str(profile))
    return str(core_profile)


def run(config, core_profile):
    import rclpy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.node import Node
    from drdds.msg import JointsData, MotionInfo
    from sensor_msgs.msg import Imu
    from std_msgs.msg import String
    from deep_robotics.s10_pro.domain_bridge import CoreBridge

    namespace = resolve_namespace(config)
    port = int(config["mcp_port"])
    rclpy.init(domain_id=0)
    executor = robot = bridge = bundle = server = spin = None
    try:
        executor = MultiThreadedExecutor(num_threads=2)
        robot = Node("lynx_m20_pro_robot_reader")
        executor.add_node(robot)
        bridge = CoreBridge(core_profile, 42)
        nodes = ProStateNodes(config, namespace, robot, bridge,
                              {"imu": Imu, "joints": JointsData, "motion_info": MotionInfo}, String)
        bundle = build_bundle(nodes)
        server = ThreadingHTTPServer(("127.0.0.1", port),
                                     make_handler(lambda: bundle, SERVER_NAME, DRIVER_ID))
        bundle.start_all()
        spin = threading.Thread(target=executor.spin, daemon=True)
        spin.start()
        stopping = threading.Event()

        def shutdown(_sig, _frame):
            if not stopping.is_set():
                stopping.set()
                threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        start_registration(port, config, DRIVER_ID)
        print(f"[bundle] {DRIVER_ID} listening on localhost:{port} (read-only)", flush=True)
        server.serve_forever()
    finally:
        if server is not None:
            server.server_close()
        if executor is not None:
            executor.shutdown(timeout_sec=3)
        if spin is not None:
            spin.join(timeout=2)
        if bundle is not None:
            bundle.stop_all()
        elif bridge is not None:
            bridge.stop()
        if robot is not None:
            robot.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def main():
    from common import logsafe
    logsafe.install()
    config = load_config(__file__)
    validate_config(config)
    with tempfile.TemporaryDirectory(prefix="lynx-m20-pro-dds-") as directory:
        run(config, configure_robot_profile(config, directory))


if __name__ == "__main__":
    main()
