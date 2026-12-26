  // Chỉ có trong đơn vị biên dịch test. Ghép cặp cho fixture cũ.
  std::function<void(const char *)> r1_boundary_for_test_, write_boundary_for_test_;
  std::function<void(bool, const std::array<double, 3> &)> axis_sink_for_test_;
  std::function<void(gz::sim::EntityComponentManager &, const BodyCommand3D &)> actuator_apply_;
  BodyCommand3D captured_{};

  bool CaptureAxis(gz::sim::EntityComponentManager &ecm, bool angular,
                   const std::array<double, 3> &v)
  {
    if (axis_sink_for_test_) axis_sink_for_test_(angular, v);
    else if (!actuator_apply_) return false;
    else if (!angular) captured_.linear = v;
    else
    {
      captured_.angular = v;
      actuator_apply_(ecm, captured_);
    }
    return true;
  }
