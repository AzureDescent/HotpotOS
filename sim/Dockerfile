FROM ros:humble-ros-base-jammy

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    cmake \
    python3-colcon-common-extensions \
    ros-humble-joint-state-broadcaster \
    ros-humble-joint-state-publisher \
    ros-humble-joint-trajectory-controller \
    ros-humble-moveit \
    ros-humble-ros2-control \
    ros-humble-rviz2 \
    ros-humble-xacro \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/piper_ws
ADD https://codeload.github.com/agilexrobotics/piper_ros/tar.gz/017ffefa64511bc6325bd77ddc4e16065c152051 /tmp/piper_ros.tar.gz
RUN mkdir -p src/piper_ros \
    && tar -xzf /tmp/piper_ros.tar.gz -C src/piper_ros --strip-components=1 \
    && /bin/bash -c 'source /opt/ros/humble/setup.bash && colcon build --packages-up-to piper_with_gripper_moveit piper_gazebo --cmake-args -DBUILD_TESTING=OFF'

ENV LC_NUMERIC=C
ENV ROS_LOCALHOST_ONLY=1
CMD ["bash", "-c", "source install/setup.bash && exec ros2 launch piper_with_gripper_moveit demo.launch.py"]
