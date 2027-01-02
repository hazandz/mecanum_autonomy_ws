def r02b_admission_release_target_ns(now_ros_ns, scan_period_ns):
    """Return the next scan cutoff R02b must observe before binding a step.

    R02b measures the native 40 ms admission hold. The runner waits for an
    actual Safety tick after this boundary while no new POLICY slot is bound,
    so cutoff deferral cannot be folded into the admission-order measurement.
    """
    if (type(now_ros_ns) is not int or now_ros_ns < 0
            or type(scan_period_ns) is not int or scan_period_ns <= 0):
        raise ValueError('R02b scan release phase requires nonnegative ROS time and positive period')
    next_boundary = (now_ros_ns // scan_period_ns + 1) * scan_period_ns
    return next_boundary
