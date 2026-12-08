ARG ROS_BASE_IMAGE=bj-warehouse.tencentcloudcr.com/phanthy-motus/ros-base@sha256:82d45949e7c3fd85e6baf4a2b24b384a3ec020a5e237c5f801bc2f2269ca649f
FROM ${ROS_BASE_IMAGE}
ARG DEEP_ROBOTICS_MSG_REV=a0d1a29eec5c4db5a9107595bb51e3be8122b86c
ARG DEEP_ROBOTICS_MSG_SHA256=1d268a76e80af8ea5aa3dc28de0c236de87bce55a5d397fdad1e23515f02a537
ARG PYPI_MIRROR=https://pypi.org/simple/
RUN set -eu; missing=""; \
    for package in python3-pip python3-colcon-common-extensions ros-humble-rmw-fastrtps-cpp; do \
        if [ "$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)" != "install ok installed" ]; then missing="$missing $package"; fi; \
    done; \
    if [ -n "$missing" ]; then apt-get update && apt-get install -y --no-install-recommends $missing && rm -rf /var/lib/apt/lists/*; fi
RUN python3 -c "import yaml" || pip3 install --no-cache-dir -i ${PYPI_MIRROR} pyyaml
COPY lynx_m20/deep-robotics-msg-${DEEP_ROBOTICS_MSG_REV}.zip /tmp/deep-robotics-msg.zip
RUN echo "${DEEP_ROBOTICS_MSG_SHA256}  /tmp/deep-robotics-msg.zip" | sha256sum -c - && \
    mkdir -p /lynx_m20_ws/src && \
    python3 -m zipfile -e /tmp/deep-robotics-msg.zip /tmp/deep-robotics-msg-unpacked && \
    mv /tmp/deep-robotics-msg-unpacked/deep-robotics-msg-${DEEP_ROBOTICS_MSG_REV} /lynx_m20_ws/src/deep-robotics-msg && \
    . /opt/ros/humble/setup.sh && cd /lynx_m20_ws && colcon build --packages-select drdds && \
    rm -rf /tmp/deep-robotics-msg.zip /tmp/deep-robotics-msg-unpacked
WORKDIR /work
COPY common/__init__.py common/vendor_runtime.py common/logsafe.py /work/common/
COPY lynx_m20/device.py lynx_m20/basic_server.py /work/deep_robotics/lynx_m20/
COPY s10_pro/domain_bridge.py /work/deep_robotics/s10_pro/domain_bridge.py
COPY main.py pro_state.py config.yaml driver.yaml /work/deep_robotics/lynx_m20_pro/
ENV PYTHONPATH=/work ROS_DOMAIN_ID=42 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_LOCALHOST_ONLY=0 PYTHONUNBUFFERED=1 RCUTILS_COLORIZED_OUTPUT=0
COPY deploy/ /deploy/
EXPOSE 15760
CMD ["/bin/bash", "-c", "source /opt/ros/humble/setup.bash && source /lynx_m20_ws/install/setup.bash && python3 -m deep_robotics.lynx_m20_pro.main"]
