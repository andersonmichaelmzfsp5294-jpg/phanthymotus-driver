# Lynx M20 Pro Driver

Independent read-only M20 Pro bundle. B01 exposes imu, joints, motion_info,
state, errors, capabilities and ros_graph. It reuses the original M20
state plugin and native protocol, and the S10 Pro's process-isolated
Core publisher. It does not expose actuators, native heartbeat or motion
publishers. Remaining M20 capabilities are deferred until independently
verified.

Robot FastDDS domain 0 is restricted to the configured private robot
interface. Core publishers run in separate spawned processes using the
company loopback-only DDS profile (domain 42). Mount
/opt/phanthy-motus/dds-local.xml read-only and use host networking.
A missing profile or incorrect robot-facing route prevents startup.

The proposed MCP port is 15760; confirm allocation against the fleet
registry before publishing. Default native queries use the existing
M20 TCP fault-list request, only on demand. An empty fault list is not
a guarantee of safety. State includes sample age/status; absent samples
are never fabricated. The stream contract remains data/json.

Build with the repository's build.sh (ARM64) after checking the deployment
registry and build context. The manifest and actual MCP list must agree.
Do not run alongside an active control driver for this robot without
reviewing native session ownership.

Local contract regression:
```
python -m unittest discover -s tests -p 'test_lynx_m20*.py'
```

The first release is read-only; camera, lidar, odometry, navigation and
other not-yet-validated tools are deliberately not advertised.
