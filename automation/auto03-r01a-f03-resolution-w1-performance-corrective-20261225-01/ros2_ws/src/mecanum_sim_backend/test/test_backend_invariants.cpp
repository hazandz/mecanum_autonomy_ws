#include <gtest/gtest.h>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <limits>
#include <future>
#include <mutex>
#include <thread>
#include <functional>
#include <memory>
#include <cstdlib>
#include <filesystem>
#include <string>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <gz/sim/components/Link.hh>
#include <gz/sim/components/LinearVelocity.hh>
#include <gz/sim/components/AngularVelocity.hh>
#include <gz/sim/components/Sensor.hh>
#include <gz/sim/components/World.hh>
#include <gz/sim/Events.hh>
#include <gz/sim/SdfEntityCreator.hh>
#include <sdf/Root.hh>
#include <ament_index_cpp/get_package_prefix.hpp>
#include <ament_index_cpp/get_package_share_directory.hpp>
#define MECANUM_BACKEND_TEST_IO "../test/offline_axis.inc"
#define MECANUM_BACKEND_TRACE(observer, point) do { if (observer) observer(point); } while (false)
#include "../src/backend_system.cpp"
#undef MECANUM_BACKEND_TRACE
#undef MECANUM_BACKEND_TEST_IO
#include "mecanum_sim_backend/backend_system.hpp"
#include "mecanum_sim_backend/contact_coverage.hpp"
#include "mecanum_sim_backend/heartbeat_trace_writer.hpp"
#include "mecanum_sim_backend/heartbeat_trace_writer_c.h"
using namespace mecanum_sim_backend;
using ControlRequest = mecanum_nav_rl_interfaces::srv::LocalTrainingBackendControl::Request;
using ControlResponse = mecanum_nav_rl_interfaces::srv::LocalTrainingBackendControl::Response;
using SafetyInput = mecanum_nav_rl_interfaces::msg::LocalTrainingSafetyInput;
using Receipt = mecanum_nav_rl_interfaces::msg::FinalIssuedCommandReceipt;

namespace mecanum_sim_backend
{
struct NativeFactoryCounters
{
  std::uint32_t contact_created{};
  std::uint32_t contact_released{};
  std::uint32_t runtime_boundary_calls{};
  std::uint32_t context_created{};
  std::uint32_t context_released{};
  std::array<std::uint32_t, backend_detail::kRuntimeResourceOrder.size()> runtime_created{};
  std::array<std::uint32_t, backend_detail::kRuntimeResourceOrder.size()> runtime_released{};
  std::uint32_t actuator_calls{};
  std::uint32_t backend_state_calls{};
  std::uint32_t ground_truth_calls{};
};

struct NativeResetChainIo
{
  std::uint32_t spawn_calls{};
  std::uint32_t lift_calls{};
  std::uint32_t remove_calls{};
  std::uint32_t actuator_calls{};
  std::uint32_t backend_state_calls{};
  std::uint32_t ground_truth_calls{};
  std::vector<BodyCommand3D> applied_commands;
  std::vector<BackendState> statuses;
};

struct DeferredInitializationIo
{
  std::uint32_t runtime_creates{};
  std::uint32_t runtime_releases{};
  std::uint32_t actuator_calls{};
  std::vector<BodyCommand3D> applied_commands;
  std::vector<BackendState> statuses;
};

class ReceiptGateTestPeer
{
public:
  static std::pair<bool, bool> NC03Slots(const ReceiptGate &gate)
  { return {gate.current_policy_.has_value(), gate.pending_policy_.has_value()}; }

  static bool InjectCurrentTokenState(ReceiptGate &gate, int state)
  {
    if (!gate.current_policy_) return false;
    if (state == 0) gate.current_policy_->token.fill(0);
    else if (state == 1) gate.current_policy_->token.fill(255);
    else gate.RevokePolicyAdmission();
    return true;
  }

  static std::size_t QueueSize(const ReceiptGate &gate)
  { return gate.queue_.size(); }
};

struct NativePauseIo
{
  std::uint32_t dispatches{};
  std::function<void(bool, std::int64_t)> completion;
};

class BackendSystemTestPeer
{
public:
  static std::mutex &DiagnosticLock(BackendSystem &s, bool gap)
  { return gap ? s.structured_event_log_mutex_ : s.queue_fault_diagnostic_mutex_; }
  static void FillControl(BackendSystem &s)
  { s.control_queue_.resize(8); }
  static void FillSafety(BackendSystem &s)
  { s.safety_queue_.resize(ReceiptGate::kQueueCapacity); }
  static bool WritePolicy(BackendSystem &s, gz::sim::EntityComponentManager &ecm, bool angular)
  { return s.WriteAxis(ecm, angular, {.1, .1, .1}, false); }

  static void A3Hold(BackendSystem &s) { s.reset_pause_hold_ = true; }
  static bool A3Granted(BackendSystem &s) { return s.callback_fault_flags_.word.load() >> 32; }
  static std::uint64_t OracleWord(const BackendSystem &s)
  { return s.callback_fault_flags_.word.load(); }

  static const ReceiptFacts *OracleReceipt(const BackendSystem &s, bool pending = false)
  {
    const auto &r = pending ? s.pending_applied_receipt_ : s.selected_receipt_;
    return r ? &*r : nullptr;
  }

  static void R1Observe(BackendSystem &s, std::function<void(const char *)> point)
  { s.r1_boundary_for_test_ = std::move(point); }

  static void NC03Observe(BackendSystem &s, std::function<void(const char *)> point)
  { s.write_boundary_for_test_ = std::move(point); }

  static void NC03Split(BackendSystem &s,
      std::function<void(bool, const std::array<double, 3> &)> record)
  {
    s.axis_sink_for_test_ = std::move(record);
    s.actuator_apply_ = {};
  }

  static std::uint64_t NC03Pending(const BackendSystem &s)
  { return s.pending_applied_receipt_ ? s.pending_applied_receipt_->key.publish_sequence : 0; }

  static std::pair<bool, bool> NC03Slots(BackendSystem &s)
  {
    std::lock_guard<std::mutex> lock(s.callback_mutex_);
    return ReceiptGateTestPeer::NC03Slots(*s.gate_);
  }

  // AUTO-03: chỉ chụp dữ liệu cục bộ, không tiêu thụ lệnh.
  static std::vector<std::pair<std::uint64_t, std::int64_t>> NativeIngress(
      BackendSystem &system)
  {
    std::lock_guard<std::mutex> lock(system.receipt_ingress_mutex_);
    std::vector<std::pair<std::uint64_t, std::int64_t>> result;
    for (const auto &item : system.receipt_ingress_queue_)
      result.emplace_back(item.receipt.final_publish_sequence, item.receive_steady_ns);
    return result;
  }

  static std::uint64_t NativeFront(BackendSystem &system)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    const auto front = system.gate_->FrontReceiptIdentity();
    return front ? front->key.publish_sequence : 0;
  }

  static bool NativeCloseWaiting(BackendSystem &system, std::int64_t received)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    if (system.safety_queue_.size() != 1) return false;
    const auto &item = system.safety_queue_.front();
    return item.first.admission_state == SafetyInput::ADMISSION_INHIBITED &&
        item.first.sample_sequence == 2 && item.second == received;
  }

  static std::uint64_t NativeSelected(const BackendSystem &system)
  {
    return system.selected_receipt_ ? system.selected_receipt_->key.publish_sequence : 0;
  }

  static std::uint64_t NativeSample(const BackendSystem &system)
  { return system.last_safety_sample_sequence_; }

  static void CreateReceiptIngressRuntime(BackendSystem &system)
  {
    system.context_ = std::make_shared<rclcpp::Context>();
    system.context_->init(0, nullptr);
    system.session_id_ = "receipt-executor-test";
    system.config_hash_ = std::string(64, 'a');
    GateBinding binding;
    binding.session_id = system.session_id_;
    binding.config_hash = system.config_hash_;
    binding.final_publisher_instance_id = 11;
    binding.safe_stop_source_instance_id = 33;
    binding.next_safe_stop_sequence = 1;
    binding.barrier_stamp_ns = 1'000'000'000;
    binding.episode_generation = 1;
    binding.reset_epoch = 1;
    binding.runtime_generation = 1;
    system.gate_ = std::make_shared<ReceiptGate>(binding);
    for (const auto resource : {
        backend_detail::RuntimeResourceKind::Node,
        backend_detail::RuntimeResourceKind::ReceiptNode,
        backend_detail::RuntimeResourceKind::ReceiptSubscription,
        backend_detail::RuntimeResourceKind::ReceiptExecutor,
        backend_detail::RuntimeResourceKind::ReceiptExecutorNodeRegistration,
        backend_detail::RuntimeResourceKind::ReceiptExecutorThread,
        backend_detail::RuntimeResourceKind::Executor,
        backend_detail::RuntimeResourceKind::ExecutorNodeRegistration,
        backend_detail::RuntimeResourceKind::ExecutorThread})
      system.CreateActualRuntimeResource(resource);
  }

  static void EnableReceiptProductionTick(BackendSystem &system,
      gz::sim::EntityComponentManager &ecm,
      std::vector<BodyCommand3D> &commands)
  {
    const auto link = ecm.CreateEntity();
    ecm.CreateComponent(link, gz::sim::components::Link());
    system.base_link_ = gz::sim::Link(link);
    system.initialization_state_ = BackendSystem::InitializationState::READY;
    system.configured_ = true;
    system.contact_coverage_ = std::make_shared<ContactCoverage>(1);
    system.actuator_apply_ = [&commands](auto &, const BodyCommand3D &command) {
      commands.push_back(command);
    };
  }

  static void PreUpdate(BackendSystem &system,
      gz::sim::EntityComponentManager &ecm, std::uint64_t iteration,
      std::int64_t sim_ns)
  {
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::nanoseconds(sim_ns);
    info.paused = false;
    system.PreUpdate(info, ecm);
  }

  static rclcpp::Node::SharedPtr MainNode(BackendSystem &system)
  { return system.node_; }

  static std::shared_ptr<rclcpp::Context> Context(BackendSystem &system)
  { return system.context_; }

  static bool ReceiptIngressIsolated(const BackendSystem &system)
  {
    return system.receipt_node_ && system.node_ &&
        system.receipt_node_ != system.node_ && system.receipt_executor_ &&
        system.receipt_executor_thread_.joinable();
  }

  static std::size_t ReceiptHistoryDepth(const BackendSystem &system)
  { return system.receipt_sub_->get_actual_qos().depth(); }

  static std::size_t ReceiptQueueSize(BackendSystem &system)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    return ReceiptGateTestPeer::QueueSize(*system.gate_);
  }

  static std::unique_lock<std::mutex> LockReceiptCallbackMutex(
      BackendSystem &system)
  { return std::unique_lock<std::mutex>(system.callback_mutex_); }

  static std::unique_lock<std::mutex> TryLockReceiptCallbackMutex(BackendSystem &system)
  { return std::unique_lock<std::mutex>(system.callback_mutex_, std::try_to_lock); }

  static std::uint64_t Watermark(BackendSystem &system)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    return system.gate_->Watermark();
  }

  static std::int64_t SteadyNow(const BackendSystem &system)
  { return system.steady_clock_now_(); }

  static GateResult ConsumeReceipt(
      BackendSystem &system, std::int64_t ros_ns, std::int64_t steady_ns)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    return system.gate_->ConsumeNext(ros_ns, steady_ns);
  }

  static void SimulationReset(BackendSystem &system,
      const gz::sim::UpdateInfo &info, gz::sim::EntityComponentManager &ecm)
  { system.Reset(info, ecm); }

  static std::filesystem::path DescriptionFile(const std::string &relative)
  {
    return std::filesystem::path(
        ament_index_cpp::get_package_share_directory(
            "ROBOT_URDF_final_description")) / relative;
  }

  static void EmitStructuredDiagnostic(BackendSystem &system,
      const std::function<void()> &writer)
  { system.EmitStructuredDiagnostic(writer); }

  static bool InjectCurrentTokenState(BackendSystem &system, int state)
  { return system.gate_ && ReceiptGateTestPeer::InjectCurrentTokenState(*system.gate_, state); }

  static void InjectPauseTransport(BackendSystem &system, std::shared_ptr<NativePauseIo> io)
  {
    system.reset_pause_ready_ = [] { return true; };
    system.reset_pause_dispatch_ = [io](auto completion) {
      ++io->dispatches;
      io->completion = std::move(completion);
    };
  }
  static std::int64_t LastGateReceiptNs(const BackendSystem &system)
  { return system.gate_ ? system.gate_->LastAcceptedSteadyNs() : -1; }
  static bool PauseHeld(const BackendSystem &system) { return system.reset_pause_hold_; }

  static BackendState TriggerUnexpectedPause(BackendSystem &system)
  {
    BackendState published;
    system.last_backend_state_ = BackendState{};
    system.last_backend_state_->status_sequence = 9;
    system.status_sequence_ = 9;
    system.local_zero_override_ = false;
    system.policy_open_ = true;
    system.backend_state_sink_ = [&published](const BackendState &state) {
      published = state;
    };
    {
      std::lock_guard<std::mutex> lock(system.callback_mutex_);
      system.FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "UNEXPECTED_PAUSE");
    }
    return published;
  }

  static bool PauseFailureLatched(const BackendSystem &system)
  { return system.reset_pause_failed_ && !system.policy_open_ &&
      system.local_zero_override_ && (system.fault_flags_ & BackendState::FAULT_CONTEXT) != 0; }

  static void SeedRunDescriptor(BackendSystem &system)
  {
    // Isolated control-path tests start after the runtime resources boundary.
    system.initialization_state_ = BackendSystem::InitializationState::READY;
    system.steady_clock_now_ = [] { return 2'000'000'000LL; };
    system.world_name_ = "b2_training_arena";
    system.session_id_ = "test-session";
    system.config_hash_ = std::string(64, 'a');
    system.asset_manifest_hash_ = std::string(64, 'b');
    system.coordinator_ingress_instance_id_ = 7;
    system.backend_instance_id_ = 8;
  }

  static void EnableContactOnly(BackendSystem &system) { system.contact_probe_only_ = true; }
  static bool ContactOnly(const BackendSystem &system) { return system.contact_probe_only_; }
  static bool HasActuatorGate(const BackendSystem &system) { return bool(system.gate_); }
  static bool ContactVerified(const BackendSystem &system) { return system.contact_capability_verified_; }
  static void SeedContactOnlyProof(BackendSystem &system)
  {
    system.CaptureContactOnlyContext(100);
    system.contact_capability_verified_ = true;
  }
  static void CheckContactContext(BackendSystem &system,
      const gz::sim::EntityComponentManager &ecm, std::int64_t stamp)
  { system.ValidateContactOnlyContext(ecm, stamp); }
  static void MutateContactIdentity(BackendSystem &system, int field)
  {
    switch (field) {
      case 0: ++system.backend_instance_id_; break;
      case 1: system.session_id_ = "foreign"; break;
      case 2: system.config_hash_ = std::string(64, 'c'); break;
      case 3: system.asset_manifest_hash_ = std::string(64, 'c'); break;
      case 4: system.world_name_ = "foreign"; break;
      case 5: system.proof_physics_engine_fingerprint_sha256_ = std::string(64, 'c'); break;
      default: break;
    }
  }
  static void StopContactOnly(BackendSystem &system) { system.Shutdown(); }

  static void SetSteadyClockNow(BackendSystem &system, std::int64_t now_ns)
  {
    system.steady_clock_now_ = [now_ns] { return now_ns; };
  }

  static void SeedExpiredZeroWatchdogForReset(
      BackendSystem &system, bool applied_zero, const std::string &fault_reason,
      bool selected_zero = true)
  {
    SeedPolicyAdmissionGateForOrdering(system);
    ReceiptFacts zero;
    zero.session_id = "test-session";
    zero.config_hash = std::string(64, 'a');
    zero.key = {11, 1};
    zero.episode_generation = 2;
    zero.reset_epoch = 3;
    zero.runtime_generation = 4;
    zero.source = 4;
    zero.sequence = 1;
    zero.source_instance_id = 33;
    zero.stamp_ns = 100;
    zero.frame_id = "base_link";
    zero.twist = selected_zero ? std::array<double, 6>{0, 0, 0, 0, 0, 0} :
        std::array<double, 6>{0.01, 0, 0, 0, 0, 0};
    system.control_session_bound_ = true;
    system.control_binding_revision_ = 1;
    system.next_control_request_sequence_ = 2;
    system.lifecycle_sequence_ = 1;
    system.lifecycle_header_stamp_ns_ = 100;
    system.barrier_stamp_ns_ = 90;
    system.bound_barrier_state_ = ControlRequest::BARRIER_READY;
    system.episode_generation_ = 2;
    system.reset_epoch_ = 3;
    system.runtime_generation_ = 4;
    system.bound_final_publisher_instance_id_ = 11;
    system.bound_policy_source_instance_id_ = 22;
    system.bound_safe_stop_source_instance_id_ = 33;
    system.selected_receipt_ = zero;
    if (applied_zero)
      system.application_history_ = {{11, 1, 47, 110, true, false}};
    system.gate_->Invalidate(fault_reason);
    system.fault_flags_ = BackendState::FAULT_COMMAND_STALE;
    system.local_zero_override_ = true;
  }

  static void ExpireOrCompleteResetPause(BackendSystem &system)
  {
    system.ExpireOrCompleteResetPause(system.steady_clock_now_());
  }

  static void SeedObservationHistory(
      BackendSystem &system, bool local_override = false,
      std::uint64_t adjacent_sequence = 42,
      std::uint64_t selected_sequence = 41,
      bool selected_zero = true,
      std::int64_t selected_stamp = 120,
      bool contact_history_complete = true)
  {
    ReceiptFacts selected;
    selected.session_id = system.session_id_;
    selected.config_hash = system.config_hash_;
    selected.key = {11, selected_sequence};
    selected.episode_generation = 2;
    selected.reset_epoch = 3;
    selected.runtime_generation = 4;
    selected.source = 4;
    selected.sequence = 6;
    selected.source_instance_id = 33;
    selected.stamp_ns = selected_stamp;
    selected.frame_id = "base_link";
    selected.twist = selected_zero ?
        std::array<double, 6>{0, 0, 0, 0, 0, 0} :
        std::array<double, 6>{0.01, 0, 0, 0, 0, 0};
    ReceiptFacts adjacent = selected;
    adjacent.key.publish_sequence = adjacent_sequence;
    adjacent.source = 1;
    adjacent.sequence = 7;
    adjacent.source_instance_id = 22;
    adjacent.stamp_ns = 151;
    adjacent.twist = {0.1, 0, 0, 0, 0, 0};
    system.accepted_receipt_history_ = {selected, adjacent};
    system.application_history_ = {{11, 41, 12, 130, true, local_override}};
    system.contact_history_ = contact_history_complete ?
      std::vector<ContactHistoryFact>{
        {12, 130, true, true, false},
        {13, 140, true, true, false},
        {14, 150, true, true, false}} :
      std::vector<ContactHistoryFact>{};
  }

  static void MutateObservationHistory(BackendSystem &system, int mutation)
  {
    switch (mutation)
    {
      case 0:
        system.application_history_.front().publisher_instance_id = 99;
        break;
      case 1:
        system.application_history_.front().physics_iteration = 0;
        break;
      case 2:
        system.accepted_receipt_history_.front().session_id = "foreign-session";
        break;
      case 3:
        system.accepted_receipt_history_.front().config_hash = std::string(64, 'c');
        break;
      case 4:
        system.accepted_receipt_history_.front().reset_epoch += 1;
        break;
      case 5:
        system.contact_history_.clear();
        break;
      case 6:
        system.contact_history_[1].physics_iteration += 2;
        break;
      default:
        break;
    }
  }

  static void Tick(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      std::int64_t sim_ns = 200, std::uint64_t iteration = 20,
      std::int64_t steady_ns = 2'000'000'000)
  {
    system.ProcessBackendControlRequests(ecm, sim_ns, iteration, steady_ns, false);
  }

  static bool SessionBound(const BackendSystem &system)
  {
    return system.control_session_bound_;
  }

  static void ConfigureMissingModel(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    gz::sim::EventManager events;
    system.Configure(gz::sim::kNullEntity, nullptr, ecm, events);
  }

  static bool ConfigureInvalidModel(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      bool create_world, const std::string &world_name = "b2_training_arena",
      const std::string &model_name = "mecanum_b2",
      bool create_base_link = false, bool duplicate_model = false)
  {
    sdf::Root root;
    const auto errors = root.Load(
        DescriptionFile("models/mecanum_b2/model.sdf").string());
    if (!errors.empty() || !root.Model() || root.Model()->Plugins().empty())
      return false;
    gz::sim::Entity parent = gz::sim::kNullEntity;
    if (create_world)
    {
      parent = ecm.CreateEntity();
      ecm.CreateComponent(parent,
          gz::sim::components::Name(world_name));
      ecm.CreateComponent(parent, gz::sim::components::World());
    }
    const auto model = ecm.CreateEntity();
    ecm.CreateComponent(model, gz::sim::components::Name(model_name));
    ecm.CreateComponent(model, gz::sim::components::Model());
    if (create_world)
      ecm.CreateComponent(model, gz::sim::components::ParentEntity(parent));
    if (create_world && create_base_link)
    {
      const auto link = ecm.CreateEntity();
      ecm.CreateComponent(link, gz::sim::components::Name("base_link"));
      ecm.CreateComponent(link, gz::sim::components::Link());
      ecm.CreateComponent(link, gz::sim::components::ParentEntity(model));
    }
    if (create_world && duplicate_model)
    {
      const auto duplicate = ecm.CreateEntity();
      ecm.CreateComponent(duplicate,
          gz::sim::components::Name("mecanum_b2"));
      ecm.CreateComponent(duplicate, gz::sim::components::Model());
      ecm.CreateComponent(duplicate,
          gz::sim::components::ParentEntity(parent));
    }
    gz::sim::EventManager events;
    system.Configure(model, root.Model()->Plugins().front().Element(),
                     ecm, events);
    return true;
  }

  static bool ConfigureWithInjectedRuntimeFailure(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      const std::shared_ptr<NativeFactoryCounters> &counters,
      std::size_t fail_after)
  {
    sdf::Root root;
    const auto errors = root.Load(
        DescriptionFile("models/mecanum_b2/model.sdf").string());
    if (!errors.empty() || !root.Model() || root.Model()->Plugins().empty())
      return false;

    const auto world = ecm.CreateEntity();
    ecm.CreateComponent(world,
        gz::sim::components::Name("b2_training_arena"));
    ecm.CreateComponent(world, gz::sim::components::World());
    const auto model = ecm.CreateEntity();
    ecm.CreateComponent(model, gz::sim::components::Name("mecanum_b2"));
    ecm.CreateComponent(model, gz::sim::components::Model());
    ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
    const auto link = ecm.CreateEntity();
    ecm.CreateComponent(link, gz::sim::components::Name("base_link"));
    ecm.CreateComponent(link, gz::sim::components::Link());
    ecm.CreateComponent(link, gz::sim::components::ParentEntity(model));

    system.contact_coverage_factory_ = [counters](std::uint32_t count) {
      ++counters->contact_created;
      return std::shared_ptr<ContactCoverage>(
          new ContactCoverage(count), [counters](ContactCoverage *resource) {
            ++counters->contact_released;
            delete resource;
          });
    };
    system.after_native_resources_created_ = [counters] {
      ++counters->runtime_boundary_calls;
    };
    system.runtime_resource_factory_ = [counters](
        backend_detail::RuntimeResourceKind resource,
        const std::function<void()> &) {
      const auto index = static_cast<std::size_t>(resource);
      ++counters->runtime_created.at(index);
      if (resource == backend_detail::RuntimeResourceKind::Context)
        ++counters->context_created;
      return [counters, resource] {
        const auto released_index = static_cast<std::size_t>(resource);
        ++counters->runtime_released.at(released_index);
        if (resource == backend_detail::RuntimeResourceKind::Context)
          ++counters->context_released;
      };
    };
    system.actuator_apply_ = [counters](
        gz::sim::EntityComponentManager &, const BodyCommand3D &) {
      ++counters->actuator_calls;
    };
    system.backend_state_sink_ = [counters](const BackendState &) {
      ++counters->backend_state_calls;
    };
    system.ground_truth_sink_ = [counters](const gz::msgs::Odometry &) {
      ++counters->ground_truth_calls;
    };
    system.after_runtime_resource_created_ = [fail_after](
        backend_detail::RuntimeResourceKind resource) {
      if (static_cast<std::size_t>(resource) + 1 == fail_after)
        throw std::runtime_error("injected failure after runtime resource");
    };

    gz::sim::EventManager events;
    system.Configure(model, root.Model()->Plugins().front().Element(),
                     ecm, events);
    CallPausedUpdateHooks(system, ecm);
    return true;
  }

  static bool ConfigureForNativeResetChain(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      const std::shared_ptr<NativeResetChainIo> &io, bool contact_only = false)
  {
    const auto description_share = std::filesystem::path(
        ament_index_cpp::get_package_share_directory(
            "ROBOT_URDF_final_description"));
    const auto model_path = description_share / "models/mecanum_b2/model.sdf";
    const auto probe_path = description_share / "models/b2_contact_probe/model.sdf";
    const auto physics_prefix = std::filesystem::path(
        ament_index_cpp::get_package_prefix("gz_physics_vendor"));
    const auto physics_library_root =
        physics_prefix / "opt/gz_physics_vendor/lib";
    std::vector<std::filesystem::path> dart_plugin_dirs;
    if (std::filesystem::is_directory(physics_library_root))
    {
      for (const auto &entry : std::filesystem::recursive_directory_iterator(
               physics_library_root))
      {
        if (entry.is_regular_file() &&
            entry.path().parent_path().filename() == "engine-plugins" &&
            entry.path().filename().string().find("dartsim-plugin.so") !=
                std::string::npos)
          dart_plugin_dirs.push_back(entry.path().parent_path());
      }
    }
    std::sort(dart_plugin_dirs.begin(), dart_plugin_dirs.end());
    dart_plugin_dirs.erase(std::unique(dart_plugin_dirs.begin(),
                                      dart_plugin_dirs.end()),
                           dart_plugin_dirs.end());
    if (dart_plugin_dirs.size() != 1 ||
        setenv("GZ_SIM_PHYSICS_ENGINE_PATH",
               dart_plugin_dirs.front().c_str(), 1) != 0)
      return false;
    const std::string physics_plugin = "gz-physics-dartsim-plugin";
    sdf::Root root;
    if (!root.Load(model_path.string()).empty() || !root.Model() ||
        root.Model()->Plugins().empty())
      return false;
    auto plugin = root.Model()->Plugins().front().Element();
    if (contact_only)
    {
      auto flag = std::make_shared<sdf::Element>();
      flag->SetName("contact_probe_only");
      flag->AddValue("string", "true", true);
      flag->Set<std::string>("true");
      plugin->InsertElement(flag);
      plugin->GetElement("first_safe_stop_sequence")->Set<std::uint64_t>(0);
    }
    const auto set_string = [&plugin](
        const std::string &key, const std::string &value) {
      const auto element = plugin->GetElement(key);
      return element && element->Set<std::string>(value);
    };
    const auto set_u64 = [&plugin](const std::string &key, std::uint64_t value) {
      const auto element = plugin->GetElement(key);
      return element && element->Set<std::uint64_t>(value);
    };
    if (!set_string("session_id", "native-reset-chain") ||
        !set_string("config_hash", std::string(64, 'a')) ||
        !set_string("asset_manifest_sha256", std::string(64, 'b')) ||
        !set_u64("coordinator_ingress_instance_id", 7))
      return false;

    const auto world = ecm.CreateEntity();
    ecm.CreateComponent(world,
        gz::sim::components::Name("b2_training_arena"));
    ecm.CreateComponent(world, gz::sim::components::World());
    ecm.CreateComponent(world,
        gz::sim::components::PhysicsEnginePlugin(physics_plugin));
    const auto floor_model = ecm.CreateEntity();
    ecm.CreateComponent(floor_model,
        gz::sim::components::Name("ground_plane"));
    ecm.CreateComponent(floor_model, gz::sim::components::Model());
    ecm.CreateComponent(floor_model,
        gz::sim::components::ParentEntity(world));
    const auto floor_link = ecm.CreateEntity();
    ecm.CreateComponent(floor_link, gz::sim::components::Name("link"));
    ecm.CreateComponent(floor_link, gz::sim::components::Link());
    ecm.CreateComponent(floor_link,
        gz::sim::components::ParentEntity(floor_model));
    const auto floor_collision = ecm.CreateEntity();
    ecm.CreateComponent(floor_collision,
        gz::sim::components::Name("collision"));
    ecm.CreateComponent(floor_collision,
        gz::sim::components::Collision());
    ecm.CreateComponent(floor_collision,
        gz::sim::components::ParentEntity(floor_link));

    const auto model = ecm.CreateEntity();
    ecm.CreateComponent(model, gz::sim::components::Name("mecanum_b2"));
    ecm.CreateComponent(model, gz::sim::components::Model());
    ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
    for (std::uint64_t link_index = 0;
         link_index < root.Model()->LinkCount(); ++link_index)
    {
      const auto *link_sdf = root.Model()->LinkByIndex(link_index);
      if (!link_sdf) return false;
      const auto link = ecm.CreateEntity();
      ecm.CreateComponent(link,
          gz::sim::components::Name(link_sdf->Name()));
      ecm.CreateComponent(link, gz::sim::components::Link());
      ecm.CreateComponent(link, gz::sim::components::ParentEntity(model));
      if (link_sdf->Name() == "base_link")
      {
        ecm.CreateComponent(link, gz::sim::components::WorldPose(
            gz::math::Pose3d(0, 0, 0.10, 0, 0, 0)));
        ecm.CreateComponent(link, gz::sim::components::WorldLinearVelocity(
            gz::math::Vector3d::Zero));
        ecm.CreateComponent(link, gz::sim::components::WorldAngularVelocity(
            gz::math::Vector3d::Zero));
      }
      for (std::uint64_t collision_index = 0;
           collision_index < link_sdf->CollisionCount(); ++collision_index)
      {
        const auto *collision_sdf = link_sdf->CollisionByIndex(collision_index);
        if (!collision_sdf) return false;
        const auto collision = ecm.CreateEntity();
        ecm.CreateComponent(collision,
            gz::sim::components::Name(collision_sdf->Name()));
        ecm.CreateComponent(collision, gz::sim::components::Collision());
        ecm.CreateComponent(collision,
            gz::sim::components::ParentEntity(link));
        ecm.CreateComponent(collision,
            gz::sim::components::ContactSensorData(gz::msgs::Contacts()));
      }
      for (std::uint64_t sensor_index = 0;
           sensor_index < link_sdf->SensorCount(); ++sensor_index)
      {
        const auto *sensor_sdf = link_sdf->SensorByIndex(sensor_index);
        if (!sensor_sdf || sensor_sdf->Type() != sdf::SensorType::CONTACT)
          continue;
        const auto sensor = ecm.CreateEntity();
        ecm.CreateComponent(sensor,
            gz::sim::components::Name(sensor_sdf->Name()));
        ecm.CreateComponent(sensor, gz::sim::components::Sensor());
        ecm.CreateComponent(sensor,
            gz::sim::components::ParentEntity(link));
        ecm.CreateComponent(sensor,
            gz::sim::components::ContactSensor(sensor_sdf->Element()));
      }
    }

    system.runtime_resource_factory_ = [](
        backend_detail::RuntimeResourceKind,
        const std::function<void()> &) {
      return std::function<void()>([] {});
    };
    system.probe_model_sdf_path_ = probe_path.string();
    system.backend_state_sink_ = [io](const BackendState &state) {
      ++io->backend_state_calls;
      io->statuses.push_back(state);
    };
    system.ground_truth_sink_ = [io](const gz::msgs::Odometry &) {
      ++io->ground_truth_calls;
    };
    system.actuator_apply_ = [io](
          gz::sim::EntityComponentManager &, const BodyCommand3D &command) {
        ++io->actuator_calls;
        io->applied_commands.push_back(command);
      };
    system.probe_transport_.spawn_ready = [] { return true; };
    system.probe_transport_.pose_ready = [] { return true; };
    system.probe_transport_.remove_ready = [] { return true; };
    system.probe_transport_.spawn = [io](
          const SpawnEntity::Request &,
          std::function<void(bool)> completion) {
        ++io->spawn_calls;
        completion(true);
      };
    system.probe_transport_.set_pose = [io](
          const SetEntityPose::Request &,
          std::function<void(bool)> completion) {
        ++io->lift_calls;
        completion(true);
      };
    system.probe_transport_.remove = [io](
          const DeleteEntity::Request &,
          std::function<void(bool)> completion) {
        ++io->remove_calls;
        completion(true);
      };
    gz::sim::EventManager events;
    system.Configure(model, plugin, ecm, events);
    CallFirstPausedPreUpdate(system, ecm);
    return system.configured_ && system.fault_flags_ == 0;
  }

  static bool AddProbeFixture(
      gz::sim::EntityComponentManager &ecm,
      gz::sim::Entity world)
  {
    sdf::Root root;
    const auto path = DescriptionFile(
        "models/b2_contact_probe/model.sdf");
    if (!root.Load(path.string()).empty() || !root.Model()) return false;
    const auto *link_sdf = root.Model()->LinkByName("link");
    const auto *sensor_sdf = link_sdf ?
        link_sdf->SensorByName("contact_sensor") : nullptr;
    if (!link_sdf || !sensor_sdf) return false;
    const auto model = ecm.CreateEntity();
    ecm.CreateComponent(model,
        gz::sim::components::Name("b2_capability_probe"));
    ecm.CreateComponent(model, gz::sim::components::Model());
    ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
    ecm.CreateComponent(model, gz::sim::components::WorldPose(
        gz::math::Pose3d(-2, 0, 0.07, 0, 0, 0)));
    const auto link = ecm.CreateEntity();
    ecm.CreateComponent(link, gz::sim::components::Name("link"));
    ecm.CreateComponent(link, gz::sim::components::Link());
    ecm.CreateComponent(link, gz::sim::components::ParentEntity(model));
    const auto collision = ecm.CreateEntity();
    ecm.CreateComponent(collision, gz::sim::components::Name("collision"));
    ecm.CreateComponent(collision, gz::sim::components::Collision());
    ecm.CreateComponent(collision,
        gz::sim::components::ParentEntity(link));
    ecm.CreateComponent(collision,
        gz::sim::components::ContactSensorData(gz::msgs::Contacts()));
    const auto sensor = ecm.CreateEntity();
    ecm.CreateComponent(sensor,
        gz::sim::components::Name("contact_sensor"));
    ecm.CreateComponent(sensor, gz::sim::components::Sensor());
    ecm.CreateComponent(sensor, gz::sim::components::ParentEntity(link));
    ecm.CreateComponent(sensor,
        gz::sim::components::ContactSensor(sensor_sdf->Element()));
    return true;
  }

  static void SeedProbeWorld(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    const auto prefix = std::filesystem::path(
        ament_index_cpp::get_package_prefix("gz_physics_vendor"));
    const auto root = prefix / "opt/gz_physics_vendor/lib";
    std::vector<std::filesystem::path> dirs;
    if (std::filesystem::is_directory(root))
      for (const auto &entry : std::filesystem::recursive_directory_iterator(root))
        if (entry.is_regular_file() &&
            entry.path().parent_path().filename() == "engine-plugins" &&
            entry.path().filename().string().find("dartsim-plugin.so") !=
                std::string::npos)
          dirs.push_back(entry.path().parent_path());
    std::sort(dirs.begin(), dirs.end());
    dirs.erase(std::unique(dirs.begin(), dirs.end()), dirs.end());
    if (dirs.size() != 1 || setenv(
            "GZ_SIM_PHYSICS_ENGINE_PATH", dirs.front().c_str(), 1) != 0)
      throw std::runtime_error("pinned_dart_engine_path_unavailable");
    auto world = system.world_entity_;
    if (world == gz::sim::kNullEntity)
    {
      world = ecm.CreateEntity();
      ecm.CreateComponent(world,
          gz::sim::components::Name("b2_training_arena"));
      ecm.CreateComponent(world, gz::sim::components::World());
      ecm.CreateComponent(world,
          gz::sim::components::PhysicsEnginePlugin(
              "gz-physics-dartsim-plugin"));
      system.world_entity_ = world;
    }
    if (!ecm.Component<gz::sim::components::PhysicsEnginePlugin>(world))
      ecm.CreateComponent(world,
          gz::sim::components::PhysicsEnginePlugin(
              "gz-physics-dartsim-plugin"));
    system.world_name_ = "b2_training_arena";
    system.CapturePhysicsEngineFingerprint(ecm);
  }

  static void RunProductionTick(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      std::uint64_t iteration, std::int64_t sim_ns, bool paused = false)
  {
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::nanoseconds(sim_ns);
    info.paused = paused;
    system.PreUpdate(info, ecm);
    // Inject the next Physics-owned pose update after production PreUpdate has
    // requested/initialized the component and before its PostUpdate consumer.
    if (system.probe_link_entity_ != gz::sim::kNullEntity)
    {
      const auto *pose = ecm.Component<gz::sim::components::WorldPose>(
          system.probe_link_entity_);
      if (pose)
      {
        const auto achieved = pose->Data();
        ecm.SetComponentData<gz::sim::components::WorldPose>(
            system.probe_link_entity_, achieved);
        ecm.SetChanged(system.probe_link_entity_,
            gz::sim::components::WorldPose::typeId,
            gz::sim::ComponentState::PeriodicChange);
      }
    }
    system.PostUpdate(info, ecm);
  }

  static std::uint64_t BackendInstance(const BackendSystem &system)
  {
    return system.backend_instance_id_;
  }

  static gz::sim::Entity WorldEntity(const BackendSystem &system)
  {
    return system.world_entity_;
  }

  static std::uint64_t ProbeCollisionEntity(const BackendSystem &system)
  {
    return system.probe_machine_.CollisionEntity();
  }

  static void RemoveProbeFixture(gz::sim::EntityComponentManager &ecm)
  {
    const auto model = ecm.EntityByComponents(
        gz::sim::components::Name("b2_capability_probe"),
        gz::sim::components::Model());
    if (model == gz::sim::kNullEntity) return;
    const auto children = ecm.EntitiesByComponents(
        gz::sim::components::ParentEntity(model));
    for (const auto child : children)
    {
      const auto grandchildren = ecm.EntitiesByComponents(
          gz::sim::components::ParentEntity(child));
      for (const auto grandchild : grandchildren)
        ecm.RequestRemoveEntity(grandchild);
      ecm.RequestRemoveEntity(child);
    }
    ecm.RequestRemoveEntity(model);
    ecm.ProcessRemoveEntityRequests();
  }

  static void RemoveProbeModelById(
      gz::sim::EntityComponentManager &ecm, std::uint64_t model)
  {
    ecm.RequestRemoveEntity(model);
    ecm.ProcessRemoveEntityRequests();
  }

  static std::uint64_t RobotBaseLink(
      const gz::sim::EntityComponentManager &ecm)
  {
    return ecm.EntityByComponents(
        gz::sim::components::Name("base_link"),
        gz::sim::components::Link());
  }

  static void RemoveBaseLinkVelocityComponents(
      gz::sim::EntityComponentManager &ecm)
  {
    const auto link = ecm.EntityByComponents(
        gz::sim::components::Name("base_link"),
        gz::sim::components::Link());
    if (link == gz::sim::kNullEntity) return;
    ecm.RemoveComponent<gz::sim::components::WorldLinearVelocity>(link);
    ecm.RemoveComponent<gz::sim::components::WorldAngularVelocity>(link);
  }

  static void RemoveOneRegisteredContactComponent(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    if (system.collision_contact_bits_.empty()) return;
    ecm.RemoveComponent<gz::sim::components::ContactSensorData>(
        system.collision_contact_bits_.begin()->first);
  }

  static bool MeasurementHealthy(const BackendSystem &system)
  {
    return system.measurement_healthy_;
  }

  static std::vector<AppliedReceiptFact> ApplicationHistory(
      const BackendSystem &system)
  {
    return system.application_history_;
  }

  static void EarlyReceipt(BackendSystem &system, const Receipt &receipt)
  {
    const auto now = BackendSystemTestPeer::SteadyNow(system);
    system.ProcessReceipt({receipt, now, now, now, now});
  }

  static void DrainReceiptIngress(BackendSystem &system)
  { system.DrainReceiptIngress(); }

  static void ReceiveReceipt(BackendSystem &system, const Receipt &receipt)
  { system.OnReceipt(receipt); }

  static void SetSteadyClockNow(BackendSystem &system,
      std::function<std::int64_t()> now)
  { system.steady_clock_now_ = std::move(now); }

  static void SetReceiptTimingObserver(BackendSystem &system,
      std::function<void(const std::array<std::int64_t, 9> &)> observer)
  {
    system.receipt_timing_observer_for_test_ = [observer = std::move(observer)](
        const BackendSystem::ReceiptIngressTiming &timing) {
      observer({timing.receipt_ingress_ns,
          timing.enqueue_lock_wait_started_ns, timing.enqueue_lock_acquired_ns,
          timing.enqueue_completed_ns, timing.processing_started_ns,
          timing.callback_lock_wait_started_ns, timing.callback_lock_acquired_ns,
          timing.callback_enqueue_completed_ns, timing.callback_completed_ns});
    };
  }

  static bool CallbackMutexAvailable(BackendSystem &system)
  {
    if (!system.callback_mutex_.try_lock()) return false;
    system.callback_mutex_.unlock();
    return true;
  }

  static bool GateWatchdogExpired(BackendSystem &system,
      std::int64_t now_steady_ns)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    return system.gate_ && system.gate_->WatchdogExpired(now_steady_ns);
  }

  static GateResult ConsumeGateReceipt(BackendSystem &system,
      std::int64_t now_ros_ns, std::int64_t now_steady_ns)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    if (!system.gate_) throw std::runtime_error("test receipt gate missing");
    return system.gate_->ConsumeNext(now_ros_ns, now_steady_ns);
  }

  static bool BindResetContext(BackendSystem &system,
      std::int64_t barrier_ns, std::uint64_t episode, std::uint32_t reset,
      std::uint32_t runtime, std::uint64_t next_safe_stop)
  {
    std::lock_guard<std::mutex> lock(system.callback_mutex_);
    return system.gate_ && system.gate_->BindResetContext(
        barrier_ns, episode, reset, runtime, next_safe_stop);
  }

  static void ProcessCallbackTick(BackendSystem &system,
      std::int64_t sim_ns, std::int64_t steady_ns)
  { system.ProcessCallbackInputs(sim_ns, steady_ns); }

  static GateResult ProcessReceiptGateTick(
      BackendSystem &system, std::int64_t sim_ns, std::uint64_t iteration)
  {
    std::optional<ReceiptQueueIdentity> attempted;
    TimedGateResult timed;
    return system.ProcessReceiptGateTick(sim_ns, iteration, attempted, timed);
  }

  static std::size_t ReceiptIngressQueueSize(const BackendSystem &system)
  {
    std::lock_guard<std::mutex> lock(system.receipt_ingress_mutex_);
    return system.receipt_ingress_queue_.size();
  }

  static void HoldPolicyReceiptUntilSafeStop(BackendSystem &system)
  {
    system.receipt_fault_mode_ = "hold_policy_until_safe_stop";
    if (!system.gate_) throw std::runtime_error("test receipt gate missing");
  }

  static void HoldPolicyReceiptUntilInhibit(BackendSystem &system)
  {
    system.receipt_fault_mode_ = "hold_policy_until_inhibit";
    if (!system.gate_) throw std::runtime_error("test receipt gate missing");
  }

  static void DropPolicyReceiptsUntilWatchdog(BackendSystem &system)
  {
    system.receipt_fault_mode_ = "drop_policy_until_watchdog";
  }

  static void InvalidateReceiptGate(BackendSystem &system, const std::string &reason)
  {
    if (!system.gate_) throw std::runtime_error("test receipt gate missing");
    system.gate_->Invalidate(reason);
  }

  static bool ReceiptGateFaulted(const BackendSystem &system)
  { return system.gate_ && system.gate_->Faulted(); }

  static bool HeldPolicyReceipt(const BackendSystem &system)
  { return system.held_policy_receipt_.has_value(); }

  static std::uint32_t CallbackFaultFlags(const BackendSystem &system)
  {
    return system.callback_fault_flags_.load();
  }

  static void CallUpdateHooks(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    gz::sim::UpdateInfo info;
    info.iterations = 1;
    info.simTime = std::chrono::milliseconds(10);
    system.PreUpdate(info, ecm);
    system.PostUpdate(info, ecm);
  }

  static void CallPausedUpdateHooks(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    gz::sim::UpdateInfo info;
    info.iterations = 1;
    info.simTime = std::chrono::nanoseconds(0);
    info.paused = true;
    system.PreUpdate(info, ecm);
    system.PostUpdate(info, ecm);
  }

  static void CallFirstPausedPreUpdate(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    gz::sim::UpdateInfo info;
    info.iterations = 1;
    info.simTime = std::chrono::nanoseconds(0);
    info.paused = true;
    system.PreUpdate(info, ecm);
  }

  static void InjectDeferredInitializationIo(
      BackendSystem &system,
      const std::shared_ptr<DeferredInitializationIo> &io)
  {
    system.runtime_resource_factory_ = [io](
        backend_detail::RuntimeResourceKind,
        const std::function<void()> &) {
      ++io->runtime_creates;
      return [io] { ++io->runtime_releases; };
    };
    system.backend_state_sink_ = [io](const BackendState &state) {
      io->statuses.push_back(state);
    };
    system.actuator_apply_ = [io](
        gz::sim::EntityComponentManager &, const BodyCommand3D &command) {
      ++io->actuator_calls;
      io->applied_commands.push_back(command);
    };
  }

  static bool Configured(const BackendSystem &system)
  {
    return system.configured_;
  }

  static std::pair<std::string, std::string> CapturePhysicsEngine(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      const std::string &engine_name)
  {
    const auto world = ecm.CreateEntity();
    ecm.CreateComponent(world,
        gz::sim::components::Name("b2_training_arena"));
    ecm.CreateComponent(world, gz::sim::components::World());
    ecm.CreateComponent(world,
        gz::sim::components::PhysicsEnginePlugin(engine_name));
    system.world_entity_ = world;
    system.CapturePhysicsEngineFingerprint(ecm);
    return {system.observed_engine_plugin_path_,
            system.proof_physics_engine_fingerprint_sha256_};
  }

  static std::string FingerprintBytes(const std::string &bytes)
  {
    return BackendSystem::Sha256(bytes);
  }

  static void Shutdown(BackendSystem &system)
  {
    system.Shutdown();
  }

  static bool ShutdownStarted(const BackendSystem &system)
  { return system.shutdown_started_.load(); }

  static void SetHeartbeatAppendHook(BackendSystem &system,
      std::function<void()> hook)
  { system.heartbeat_trace_append_hook_for_test_ = std::move(hook); }

  static void RecordHeartbeatTrace(BackendSystem &system,
      std::uint8_t event, std::uint64_t sequence)
  { system.RecordHeartbeatTrace(event, sequence); }

  static std::string HeartbeatTraceError(const BackendSystem &system)
  { return system.heartbeat_trace_error_; }

  static void SetHeartbeatTraceWriter(BackendSystem &system,
      hbtrace_writer *writer)
  { system.heartbeat_trace_writer_ = writer; }

  static bool LocalOverride(const BackendSystem &system)
  {
    return system.local_zero_override_;
  }

  static std::uint32_t FaultFlags(const BackendSystem &system)
  {
    return system.fault_flags_;
  }

  static bool ObservationAuthorized(const BackendSystem &system)
  {
    return system.observation0_authorized_;
  }

  static std::uint64_t Revision(const BackendSystem &system)
  {
    return system.control_binding_revision_;
  }

  static std::size_t QueueSize(const BackendSystem &system)
  {
    return system.control_queue_.size();
  }

  static std::unique_lock<std::mutex> LockControl(BackendSystem &system)
  {
    return std::unique_lock<std::mutex>(system.callback_mutex_);
  }

  static ControlResponse Cached(const BackendSystem &system, std::uint64_t seq)
  {
    return system.control_cache_.at(seq).response;
  }

  static bool AdmitGateSample(BackendSystem &system, const AdmissionToken &token,
      std::int64_t source_ns, std::int64_t received_ns)
  { return system.gate_ && system.gate_->RecordPolicyAdmission(token, source_ns, received_ns); }

  static void SeedPolicyAdmissionGateForOrdering(BackendSystem &system)
  {
    GateBinding binding;
    binding.session_id = "test-session";
    binding.config_hash = std::string(64, 'a');
    binding.final_publisher_instance_id = 11;
    binding.barrier_stamp_ns = 90;
    binding.episode_generation = 2;
    binding.reset_epoch = 3;
    binding.runtime_generation = 4;
    binding.safe_stop_source_instance_id = 33;
    binding.next_safe_stop_sequence = 1;
    binding.policy_source_instance_id = 22;
    binding.next_policy_sequence = 1;
    binding.expected_step_index = 0;
    binding.require_policy_admission = true;
    system.gate_ = std::make_shared<ReceiptGate>(binding);
    ReceiptFacts anchor;
    anchor.session_id = binding.session_id;
    anchor.config_hash = binding.config_hash;
    anchor.key = {11, 1};
    anchor.episode_generation = 2;
    anchor.reset_epoch = 3;
    anchor.runtime_generation = 4;
    anchor.source = 4;
    anchor.sequence = 1;
    anchor.source_instance_id = 33;
    anchor.stamp_ns = 100;
    anchor.frame_id = "base_link";
    if (!system.gate_->Enqueue(anchor, 2'000'000'000) ||
        system.gate_->ConsumeNext(100, 2'000'000'000).disposition !=
            GateDisposition::Anchored)
      throw std::runtime_error("test policy-order anchor failed");
    AdmissionToken token{};
    token.fill(7);
    if (!system.gate_->SetExpectedPolicyStep(1, 1, "policy-step-1", 110,
            token, 110, 2'000'000'000) ||
        !system.gate_->RecordPolicyAdmission(token, 120, 2'000'000'001))
      throw std::runtime_error("test policy-order admission failed");
    system.episode_generation_ = 2;
    system.reset_epoch_ = 3;
    system.runtime_generation_ = 4;
    system.last_safety_sample_sequence_ = 0;
  }

  static void ProcessCallbackInputs(
      BackendSystem &system, std::int64_t sim_ns, std::int64_t steady_ns)
  { system.ProcessCallbackInputs(sim_ns, steady_ns); }

  static std::size_t SafetyQueueSize(const BackendSystem &system)
  { return system.safety_queue_.size(); }

  static GateResult ConsumeNextGateReceipt(
      BackendSystem &system, std::int64_t sim_ns, std::int64_t steady_ns)
  { return system.gate_->ConsumeNext(sim_ns, steady_ns); }

  static std::uint64_t GateWatermark(const BackendSystem &system)
  {
    return system.gate_ ? system.gate_->Watermark() : 0;
  }

  static std::uint64_t ExpectedSafeStopSequence(
      const BackendSystem &system)
  {
    return system.gate_ ? system.gate_->ExpectedSafeStopSequence() : 0;
  }

  static GateResult ConsumeGateReceipt(
      BackendSystem &system, const ReceiptFacts &facts,
      std::int64_t ros_now_ns, std::int64_t steady_now_ns)
  {
    if (!system.gate_ ||
        !system.gate_->Enqueue(facts, steady_now_ns - 1))
      return {GateDisposition::Faulted, "test_receipt_enqueue_failed", {}, false};
    return system.gate_->ConsumeNext(ros_now_ns, steady_now_ns);
  }

  static ControlResponse Receive(
      BackendSystem &system, const ControlRequest &request)
  {
    ControlResponse response;
    system.OnBackendControl(request, response);
    return response;
  }

  static void ReceiveSafetyInput(
      BackendSystem &system, const SafetyInput &input)
  {
    system.OnSafetyInput(input);
  }

  static void ChangeRevision(BackendSystem &system, std::uint64_t revision)
  {
    system.control_binding_revision_ = revision;
  }

  static void PrepareProbe(BackendSystem &system)
  {
    system.probe_model_sdf_path_ =
        (std::filesystem::path(ament_index_cpp::get_package_share_directory(
             "ROBOT_URDF_final_description")) /
         "models/b2_contact_probe/model.sdf").string();
  }

  static void InjectProbeTransport(
      BackendSystem &system,
      std::function<void(const ros_gz_interfaces::srv::SpawnEntity::Request &,
                         std::function<void(bool)>)> spawn,
      std::function<void(const ros_gz_interfaces::srv::SetEntityPose::Request &,
                         std::function<void(bool)>)> set_pose,
      std::function<void(const ros_gz_interfaces::srv::DeleteEntity::Request &,
                         std::function<void(bool)>)> remove)
  {
    system.probe_transport_.spawn_ready = [] { return true; };
    system.probe_transport_.pose_ready = [] { return true; };
    system.probe_transport_.remove_ready = [] { return true; };
    system.probe_transport_.spawn = std::move(spawn);
    system.probe_transport_.set_pose = std::move(set_pose);
    system.probe_transport_.remove = std::move(remove);
  }

  static void RequestSpawn(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    system.RequestProbeSpawn(ecm);
  }

  static std::shared_ptr<backend_detail::ProbeServiceMailbox> ProbeMailbox(
      BackendSystem &system)
  {
    return system.probe_service_mailbox_;
  }

  static bool PrepareMachineAtLift(BackendSystem &system)
  {
    if (!system.probe_machine_.Start(77, 2'000'000'000) ||
        !system.probe_machine_.SpawnCompleted(true) ||
        !system.probe_machine_.BindFixture(101, 102, 103))
      return false;
    for (std::uint64_t iteration = 1; iteration <= 3; ++iteration)
    {
      const ProbeObservation sample{
          iteration, static_cast<std::int64_t>(iteration) * 10'000'000,
          true, true, false, true, false, true, false};
      if (!system.probe_machine_.Observe(sample)) return false;
    }
    return system.probe_machine_.Phase() == ProbePhase::AwaitLift;
  }

  static bool AdvanceMachineToRemoval(BackendSystem &system)
  {
    if (!system.probe_machine_.LiftCompleted(true))
      return false;
    if (!system.probe_machine_.Observe(
            {4, 40'000'000, true, true, false, false, false, true, true}))
      return false;
    for (std::uint64_t iteration = 5; iteration <= 7; ++iteration)
    {
      if (!system.probe_machine_.Observe({
              iteration, static_cast<std::int64_t>(iteration) * 10'000'000,
              true, true, false, false, false, true, false}))
        return false;
    }
    return system.probe_machine_.Phase() == ProbePhase::AwaitRemove;
  }

  static bool CompleteMachineRemoval(BackendSystem &system)
  {
    return system.probe_machine_.LiftRequested() &&
        AdvanceMachineToRemoval(system) &&
        system.probe_machine_.RemoveRequested() &&
        system.probe_machine_.RemoveCompleted(true) &&
        system.probe_machine_.ObserveRemoval(true) &&
        system.probe_machine_.ModelEntity() != 0 &&
        !system.probe_machine_.NeedsCleanup();
  }

  static void RequestLift(BackendSystem &system)
  {
    system.RequestProbeLift();
  }

  static void RequestRemoval(BackendSystem &system)
  {
    system.RequestProbeRemoval();
  }

  static void ProcessProbeResults(
      BackendSystem &system, std::uint64_t iteration = 0)
  {
    if (iteration != 0) system.physics_iteration_ = iteration;
    gz::sim::UpdateInfo info;
    info.iterations = system.physics_iteration_;
    system.ProcessProbeServiceResults(info, 0);
  }

  static ProbePhase CurrentProbePhase(const BackendSystem &system)
  {
    return system.probe_machine_.Phase();
  }

  static std::string ProbeReason(const BackendSystem &system)
  {
    return system.probe_reason_ + "|" + system.engine_fingerprint_reason_;
  }

  static bool ProbeRunning(const BackendSystem &system)
  {
    return system.probe_machine_.Running();
  }

  static bool CapabilityVerified(const BackendSystem &system)
  {
    return system.contact_capability_verified_;
  }

  static std::string FaultReason(const BackendSystem &system)
  {
    return system.fault_reason_;
  }

  static bool PolicyOpen(const BackendSystem &system)
  {
    return system.policy_open_;
  }

  static std::string ReceiptGateFaultReason(const BackendSystem &system)
  {
    return system.gate_ ? system.gate_->FaultReason() : "gate-missing";
  }

  static std::string RetainedSafetyClockFacts(
      const BackendSystem &system, std::int64_t sim_now_ns,
      std::int64_t steady_now_ns)
  {
    const auto stamp = static_cast<std::int64_t>(
        system.safety_input_.header.stamp.sec) * 1'000'000'000LL +
        system.safety_input_.header.stamp.nanosec;
    return "ros=" + std::to_string(sim_now_ns - stamp) +
        " steady=" + std::to_string(
            steady_now_ns - system.safety_receive_steady_ns_) +
        " stamp=" + std::to_string(stamp) +
        " receive=" + std::to_string(system.safety_receive_steady_ns_);
  }

  static bool AdmissionCandidate(const BackendSystem &system)
  {
    return system.safety_admission_candidate_;
  }

  static std::int64_t ProbeDeadline(const BackendSystem &system)
  {
    return system.probe_machine_.DeadlineNs();
  }

  static bool SeedProbeEntities(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      bool put_contact_data_on_sensor = false,
      bool include_model_world_pose = true,
      bool include_link_world_pose = true)
  {
    sdf::Root root;
    if (!root.Load(system.probe_model_sdf_path_).empty() || !root.Model())
      return false;
    const auto *link_sdf = root.Model()->LinkByName("link");
    const auto *sensor_sdf = link_sdf ?
        link_sdf->SensorByName("contact_sensor") : nullptr;
    if (!sensor_sdf) return false;

    const auto world = ecm.CreateEntity();
    ecm.CreateComponent(world, gz::sim::components::Name("b2_training_arena"));
    ecm.CreateComponent(world, gz::sim::components::World());
    system.world_entity_ = world;
    system.world_name_ = "b2_training_arena";
    ecm.CreateComponent(world, gz::sim::components::PhysicsEnginePlugin(
        system.observed_engine_plugin_path_));

    const auto floor = ecm.CreateEntity();
    ecm.CreateComponent(floor, gz::sim::components::Name("floor_collision"));
    ecm.CreateComponent(floor, gz::sim::components::ParentEntity(world));
    ecm.CreateComponent(floor, gz::sim::components::Collision());
    system.floor_collision_entity_ = floor;

    const auto model = ecm.CreateEntity();
    ecm.CreateComponent(model, gz::sim::components::Name("b2_capability_probe"));
    ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
    ecm.CreateComponent(model, gz::sim::components::Model());
    if (include_model_world_pose)
      ecm.CreateComponent(model, gz::sim::components::WorldPose(
          gz::math::Pose3d(0, 0, 0.07, 0, 0, 0)));
    const auto link = ecm.CreateEntity();
    ecm.CreateComponent(link, gz::sim::components::Name("link"));
    ecm.CreateComponent(link, gz::sim::components::ParentEntity(model));
    ecm.CreateComponent(link, gz::sim::components::Link());
    if (include_link_world_pose)
      ecm.CreateComponent(link, gz::sim::components::WorldPose(
          gz::math::Pose3d(0, 0, 0.07, 0, 0, 0)));
    const auto collision = ecm.CreateEntity();
    ecm.CreateComponent(collision, gz::sim::components::Name("collision"));
    ecm.CreateComponent(collision, gz::sim::components::ParentEntity(link));
    ecm.CreateComponent(collision, gz::sim::components::Collision());
    const auto sensor = ecm.CreateEntity();
    ecm.CreateComponent(sensor, gz::sim::components::Name("contact_sensor"));
    ecm.CreateComponent(sensor, gz::sim::components::ParentEntity(link));
    ecm.CreateComponent(sensor, gz::sim::components::Sensor());
    ecm.CreateComponent(sensor, gz::sim::components::ContactSensor(
        sensor_sdf->Element()));
    const auto data_entity = put_contact_data_on_sensor ? sensor : collision;
    ecm.CreateComponent(data_entity,
        gz::sim::components::ContactSensorData(gz::msgs::Contacts()));
    system.probe_sensor_entity_ = sensor;
    system.collision_entity_names_[floor] =
        "b2_training_arena::floor_collision";
    return true;
  }

  static void SetProbeContact(
      gz::sim::EntityComponentManager &ecm, std::uint64_t data_entity,
      std::uint64_t fixture_collision, std::uint64_t floor_collision,
      bool touching, bool include_normal_depth = true)
  {
    gz::msgs::Contacts contacts;
    if (touching)
    {
      auto *contact = contacts.add_contact();
      contact->mutable_collision1()->set_id(fixture_collision);
      contact->mutable_collision2()->set_id(floor_collision);
      if (include_normal_depth)
      {
        auto *normal = contact->add_normal();
        normal->set_z(1.0);
        contact->add_depth(0.001);
      }
    }
    ecm.SetComponentData<gz::sim::components::ContactSensorData>(
        data_entity, contacts);
  }

  static ContactSample BuildRegisteredCollisionSample(
      BackendSystem &system, const gz::sim::EntityComponentManager &ecm,
      std::uint64_t collision, std::uint64_t iteration)
  {
    const std::string name =
        "b2_training_arena::b2_capability_probe::link::collision";
    system.collision_bits_[name] = 1;
    system.collision_entity_names_[collision] = name;
    system.collision_contact_bits_[collision] = 1;
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::milliseconds(iteration * 10);
    return system.BuildContactSample(info, ecm);
  }

  static void SetContactCoverageFaultMode(
      BackendSystem &system, const std::string &mode)
  {
    system.contact_coverage_fault_mode_ = mode;
  }

  static std::int64_t ContactCoverageFaultQueryAckNs(
      const BackendSystem &system)
  {
    return system.contact_coverage_fault_query_ack_ns_.load(
        std::memory_order_acquire);
  }

  static void PreparePinnedCoverageMask(
      BackendSystem &system, std::uint64_t collision)
  {
    constexpr std::uint64_t kPinnedBit = 1;
    const std::string name = "b2_training_arena::robot::collision";
    system.collision_bits_.clear();
    system.collision_entity_names_.clear();
    system.collision_contact_bits_.clear();
    system.collision_bits_[name] = kPinnedBit;
    system.collision_entity_names_[collision] = name;
    system.collision_contact_bits_[collision] = kPinnedBit;
    system.contact_coverage_ = std::make_unique<ContactCoverage>(1);
  }

  static ContactDecision RunCoverageMaskSample(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      std::uint64_t iteration, std::int64_t steady_ns)
  {
    SetSteadyClockNow(system, steady_ns);
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::milliseconds(iteration * 10);
    info.paused = false;
    system.ApplyContactCoverageFault(info);
    const auto sample = system.BuildContactSample(info, ecm);
    return system.contact_coverage_->Observe(sample);
  }

  static bool CoverageFaultWasApplied(const BackendSystem &system)
  { return system.contact_coverage_fault_fired_; }

  static std::uint64_t CoverageFaultTargetIteration(
      const BackendSystem &system)
  { return system.contact_coverage_fault_target_iteration_; }

  static std::uint64_t ProbeSensor(const BackendSystem &system)
  {
    return system.probe_sensor_entity_;
  }

  static std::uint64_t ProbeCollision(const BackendSystem &system)
  {
    return system.probe_machine_.CollisionEntity();
  }

  static std::uint64_t ProbeFloor(const BackendSystem &system)
  {
    return system.floor_collision_entity_;
  }

  static void ObserveProbe(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      std::uint64_t iteration, std::int64_t sim_ns, bool paused = false)
  {
    system.physics_iteration_ = iteration;
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::nanoseconds(sim_ns);
    info.paused = paused;
    system.ObserveContactProbe(info, ecm, sim_ns);
  }

  static void AdvanceProbe(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm,
      std::uint64_t iteration, std::int64_t sim_ns,
      std::int64_t steady_ns)
  {
    system.physics_iteration_ = iteration;
    gz::sim::UpdateInfo info;
    info.iterations = iteration;
    info.simTime = std::chrono::nanoseconds(sim_ns);
    system.AdvanceContactProbe(info, ecm, steady_ns);
  }

  static bool ResolveProbeFixture(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    return system.ResolveProbeFixture(ecm);
  }

  static void SetProbePose(
      gz::sim::EntityComponentManager &ecm, std::uint64_t model,
      double z)
  {
    ecm.SetComponentData<gz::sim::components::WorldPose>(
        model, gz::math::Pose3d(0, 0, z, 0, 0, 0));
    ecm.SetChanged(model, gz::sim::components::WorldPose::typeId,
                   gz::sim::ComponentState::PeriodicChange);
  }

  static void RemoveProbeEntities(
      gz::sim::EntityComponentManager &ecm, std::uint64_t model,
      std::uint64_t link, std::uint64_t collision, std::uint64_t sensor)
  {
    ecm.RequestRemoveEntity(sensor);
    ecm.RequestRemoveEntity(collision);
    ecm.RequestRemoveEntity(link);
    ecm.RequestRemoveEntity(model);
    ecm.ProcessRemoveEntityRequests();
  }

  static std::uint64_t ProbeModel(const BackendSystem &system)
  {
    return system.probe_machine_.ModelEntity();
  }

  static std::uint64_t ProbeLink(
      const BackendSystem &system,
      const gz::sim::EntityComponentManager &ecm)
  {
    auto model = system.probe_machine_.ModelEntity();
    if (model == gz::sim::kNullEntity)
    {
      const auto models = ecm.EntitiesByComponents(
          gz::sim::components::Name("b2_capability_probe"),
          gz::sim::components::Model());
      if (models.size() != 1) return gz::sim::kNullEntity;
      model = models.front();
    }
    gz::sim::Entity found = gz::sim::kNullEntity;
    ecm.Each<gz::sim::components::Link, gz::sim::components::ParentEntity>(
        [&](const gz::sim::Entity &entity,
            const gz::sim::components::Link *,
            const gz::sim::components::ParentEntity *parent) {
          if (parent->Data() == model)
            found = entity;
          return true;
        });
    return found;
  }

  static std::string NamedProbeScope(
      const gz::sim::EntityComponentManager &ecm)
  {
    const auto model = ecm.EntityByComponents(
        gz::sim::components::Name("b2_capability_probe"),
        gz::sim::components::Model());
    return model == gz::sim::kNullEntity ? "<missing>" :
        gz::sim::scopedName(model, ecm, "::", false);
  }

  static gz::sim::Entity ProbeWorld(const BackendSystem &system)
  {
    return system.world_entity_;
  }

  static std::size_t ProbeModelCount(
      const gz::sim::EntityComponentManager &ecm)
  {
    return ecm.EntitiesByComponents(
        gz::sim::components::Name("b2_capability_probe"),
        gz::sim::components::Model()).size();
  }

  static bool IsProbeInBoundWorld(
      const BackendSystem &system,
      const gz::sim::EntityComponentManager &ecm)
  {
    const auto model = ecm.EntityByComponents(
        gz::sim::components::Name("b2_capability_probe"),
        gz::sim::components::Model());
    return system.IsInBoundWorld(model, ecm);
  }

  static void SetCapabilityPrerequisites(
      BackendSystem &system, gz::sim::EntityComponentManager &ecm)
  {
    SeedProbeWorld(system, ecm);
  }
};
}  // namespace mecanum_sim_backend

namespace
{
std::string ReadFileBytes(const std::filesystem::path &path)
{
  std::ifstream input(path, std::ios::binary);
  return std::string(
      std::istreambuf_iterator<char>(input),
      std::istreambuf_iterator<char>());
}

void SetStamp(builtin_interfaces::msg::Time &stamp, std::int64_t ns)
{
  stamp.sec = static_cast<std::int32_t>(ns / 1'000'000'000LL);
  stamp.nanosec = static_cast<std::uint32_t>(ns % 1'000'000'000LL);
}

ControlRequest BaseControlRequest(std::uint64_t sequence)
{
  ControlRequest request;
  request.schema_version = ControlRequest::SCHEMA_VERSION;
  request.coordinator_ingress_instance_id = 7;
  request.request_sequence = sequence;
  request.expected_binding_revision = 0;
  request.expected_backend_instance_id = 8;
  request.session_id = "test-session";
  request.config_hash = std::string(64, 'a');
  request.asset_manifest_sha256 = std::string(64, 'b');
  return request;
}

ControlRequest BindSessionRequest()
{
  auto request = BaseControlRequest(1);
  request.operation = ControlRequest::OP_BIND_SESSION;
  request.episode_generation = 2;
  request.reset_epoch = 3;
  request.runtime_generation = 4;
  request.lifecycle_sequence = 1;
  request.primary_state = ControlRequest::PRIMARY_ACTIVE;
  request.barrier_state = ControlRequest::BARRIER_READY;
  SetStamp(request.lifecycle_header_stamp, 100);
  request.lifecycle_frame_id = "b2_training_arena";
  SetStamp(request.barrier_stamp, 90);
  request.final_publisher_instance_id = 11;
  request.policy_source_instance_id = 22;
  request.safe_stop_source_instance_id = 33;
  request.next_safe_stop_sequence = 1;
  return request;
}

bool BindThroughProductionReceiver(BackendSystem &system,
                                   gz::sim::EntityComponentManager &ecm)
{
  const auto response = BackendSystemTestPeer::Receive(
      system, BindSessionRequest());
  if (response.result != ControlResponse::RESULT_QUEUED) return false;
  BackendSystemTestPeer::Tick(system, ecm);
  return BackendSystemTestPeer::Cached(system, 1).result ==
      ControlResponse::RESULT_APPLIED;
}

ControlRequest Observation0Request(std::uint64_t sequence = 2)
{
  auto request = BaseControlRequest(sequence);
  request.operation = ControlRequest::OP_CONFIRM_OBSERVATION0;
  request.expected_binding_revision = 1;
  request.episode_generation = 2;
  request.reset_epoch = 3;
  request.runtime_generation = 4;
  request.lifecycle_sequence = 1;
  request.primary_state = ControlRequest::PRIMARY_ACTIVE;
  request.barrier_state = ControlRequest::BARRIER_READY;
  SetStamp(request.lifecycle_header_stamp, 100);
  request.lifecycle_frame_id = "b2_training_arena";
  SetStamp(request.barrier_stamp, 90);
  SetStamp(request.observation0_cutoff, 145);
  request.selected_zero_final_publisher_instance_id = 11;
  request.selected_zero_final_publish_sequence = 41;
  request.adjacent_boundary_final_publisher_instance_id = 11;
  request.adjacent_boundary_final_publish_sequence = 42;
  return request;
}

ControlRequest ResetContextRequest()
{
  auto request = BaseControlRequest(2);
  request.operation = ControlRequest::OP_BIND_RESET_CONTEXT;
  request.expected_binding_revision = 1;
  request.episode_generation = 3;
  request.reset_epoch = 4;
  request.runtime_generation = 4;
  request.lifecycle_sequence = 2;
  request.primary_state = ControlRequest::PRIMARY_ACTIVE;
  request.barrier_state = ControlRequest::BARRIER_READY;
  SetStamp(request.lifecycle_header_stamp, 120);
  request.lifecycle_frame_id = "b2_training_arena";
  SetStamp(request.barrier_stamp, 110);
  request.final_publisher_instance_id = 11;
  request.policy_source_instance_id = 22;
  request.safe_stop_source_instance_id = 33;
  request.next_safe_stop_sequence = 2;
  return request;
}

ControlRequest ProbeStartRequest()
{
  auto request = BaseControlRequest(2);
  request.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  request.probe_action = ControlRequest::PROBE_ACTION_START;
  request.expected_binding_revision = 1;
  request.episode_generation = 2;
  request.reset_epoch = 3;
  request.runtime_generation = 4;
  request.lifecycle_sequence = 1;
  request.primary_state = ControlRequest::PRIMARY_ACTIVE;
  request.barrier_state = ControlRequest::BARRIER_READY;
  SetStamp(request.lifecycle_header_stamp, 100);
  request.lifecycle_frame_id = "b2_training_arena";
  SetStamp(request.barrier_stamp, 90);
  return request;
}

void BindTestRequestToConfiguredBackend(
    ControlRequest &request, const BackendSystem &system)
{
  request.expected_backend_instance_id =
      BackendSystemTestPeer::BackendInstance(system);
  request.session_id = "native-reset-chain";
  request.config_hash = std::string(64, 'a');
  request.asset_manifest_sha256 = std::string(64, 'b');
}

Receipt SafeStopReceipt(
    std::uint64_t publication_sequence, std::uint64_t source_sequence,
    std::uint64_t episode, std::uint32_t reset_epoch,
    std::int64_t stamp_ns)
{
  Receipt receipt;
  receipt.header.frame_id = "base_link";
  SetStamp(receipt.header.stamp, stamp_ns);
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = publication_sequence;
  receipt.episode_generation = episode;
  receipt.reset_epoch = reset_epoch;
  receipt.runtime_generation = 4;
  receipt.source = Receipt::SOURCE_SAFE_STOP;
  receipt.sequence = source_sequence;
  receipt.source_instance_id = 33;
  return receipt;
}
}  // namespace

TEST(BackendSystemLifecycle, ProductionPreUpdateSnapshotRaceKeepsWatchdogFailClosed)
{
  const auto receipt = [](std::uint64_t publication, std::uint64_t sequence,
      std::int64_t stamp) {
    Receipt r;
    r.header.frame_id = "base_link";
    SetStamp(r.header.stamp, stamp);
    r.episode_generation = r.reset_epoch = r.runtime_generation = 1;
    r.source = Receipt::SOURCE_SAFE_STOP;
    r.sequence = sequence;
    r.source_instance_id = 33;
    r.final_publisher_instance_id = 11;
    r.final_publish_sequence = publication;
    return r;
  };
  const auto exercise = [&](bool race) {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    std::vector<BodyCommand3D> commands;
    BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
    BackendSystemTestPeer::EnableReceiptProductionTick(system, ecm, commands);
    auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) { BackendSystemTestPeer::Shutdown(system); });
    std::atomic<std::int64_t> now{2'000'000'000};
    BackendSystemTestPeer::SetSteadyClockNow(system, [&]() { return now.load(); });
    const auto anchor = receipt(1, 1, 1'000'000'010);
    BackendSystemTestPeer::ReceiveReceipt(system, anchor);
    BackendSystemTestPeer::PreUpdate(system, ecm, 1, 1'000'000'010);
    ASSERT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
    if (!race)
    {
      now.store(2'100'000'000);
      BackendSystemTestPeer::PreUpdate(system, ecm, 2, 1'000'000'020);
      EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(system));
      return;
    }
    // Duplicate is in the snapshot. Its timing observer runs after the swap,
    // so the next receipt enters ingress at 99.999999 ms but is absent from this tick.
    bool injected = false;
    BackendSystemTestPeer::SetReceiptTimingObserver(system, [&](const auto &) {
      if (injected) return;
      injected = true;
      now.store(2'099'999'999);
      BackendSystemTestPeer::ReceiveReceipt(system, receipt(2, 2, 1'000'000'020));
      now.store(2'100'000'001);
    });
    now.store(2'050'000'000);
    BackendSystemTestPeer::ReceiveReceipt(system, anchor);
    BackendSystemTestPeer::PreUpdate(system, ecm, 2, 1'000'000'020);
    ASSERT_TRUE(injected);
    EXPECT_EQ(BackendSystemTestPeer::ReceiptIngressQueueSize(system), 1u);
    EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
    EXPECT_EQ(BackendSystemTestPeer::ReceiptGateFaultReason(system), "actuator_watchdog_expired");
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    ASSERT_FALSE(commands.empty());
    for (const auto value : commands.back().linear) EXPECT_DOUBLE_EQ(value, 0.0);
    for (const auto value : commands.back().angular) EXPECT_DOUBLE_EQ(value, 0.0);
    const auto command_count_at_fault = commands.size();
    BackendSystemTestPeer::PreUpdate(system, ecm, 3, 1'000'000'030);
    EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    ASSERT_GT(commands.size(), command_count_at_fault);
    for (const auto value : commands.back().linear) EXPECT_DOUBLE_EQ(value, 0.0);
    for (const auto value : commands.back().angular) EXPECT_DOUBLE_EQ(value, 0.0);
  };
  exercise(false);
  exercise(true);
}

TEST(BackendSystemLifecycle,
     ReceiptAcrossProductionTickBoundaryHonorsDeadlineAndInvalidation)
{
  const auto make_receipt = [](std::uint64_t final_sequence,
      std::uint64_t source_sequence, std::int64_t stamp_ns) {
    Receipt receipt;
    receipt.header.frame_id = "base_link";
    SetStamp(receipt.header.stamp, stamp_ns);
    receipt.episode_generation = 1;
    receipt.reset_epoch = 1;
    receipt.runtime_generation = 1;
    receipt.source = Receipt::SOURCE_SAFE_STOP;
    receipt.sequence = source_sequence;
    receipt.source_instance_id = 33;
    receipt.final_publisher_instance_id = 11;
    receipt.final_publish_sequence = final_sequence;
    return receipt;
  };

  const auto start_case = [&]() {
    auto *system = new BackendSystem();
    BackendSystemTestPeer::CreateReceiptIngressRuntime(*system);
    auto now = std::make_shared<std::atomic<std::int64_t>>(2'000'000'000);
    BackendSystemTestPeer::SetSteadyClockNow(*system,
        [now]() { return now->load(); });
    BackendSystemTestPeer::ReceiveReceipt(*system,
        make_receipt(100, 1, 1'000'000'010));
    BackendSystemTestPeer::ProcessCallbackTick(
        *system, 1'000'000'010, now->load());
    EXPECT_EQ(BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'010, 1).disposition, GateDisposition::Anchored);
    return std::pair{system, now};
  };

  {
    auto [system, now] = start_case();
    auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) {
          BackendSystemTestPeer::Shutdown(*system); delete system;
        });
    now->store(2'099'999'999);
    BackendSystemTestPeer::ProcessCallbackTick(
        *system, 1'000'000'010, now->load());
    BackendSystemTestPeer::ReceiveReceipt(*system,
        make_receipt(101, 2, 1'000'000'020));
    const auto before = BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'010, 2);
    EXPECT_NE(before.disposition, GateDisposition::Faulted);
    EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(*system));
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(*system), 100u);

    now->store(2'100'000'000);
    BackendSystemTestPeer::ProcessCallbackTick(
        *system, 1'000'000'020, now->load());
    const auto accepted = BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'020, 3);
    EXPECT_EQ(accepted.disposition, GateDisposition::Applied);
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(*system), 101u);
    EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(*system));
  }

  {
    auto [system, now] = start_case();
    auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) {
          BackendSystemTestPeer::Shutdown(*system); delete system;
        });
    now->store(2'099'999'999);
    BackendSystemTestPeer::ProcessCallbackTick(*system, 1'000'000'010, now->load());
    BackendSystemTestPeer::ReceiveReceipt(*system, make_receipt(101, 2, 1'000'000'020));
    now->store(2'100'000'001);
    BackendSystemTestPeer::ProcessReceiptGateTick(*system, 1'000'000'010, 2);
    EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(*system));
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(*system), 100u);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(*system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(*system));
    BackendSystemTestPeer::ProcessCallbackTick(*system, 1'000'000'020, now->load());
    EXPECT_NE(BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'020, 3).disposition, GateDisposition::Applied);
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(*system), 100u);
  }

  {
    auto [system, now] = start_case();
    auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) {
          BackendSystemTestPeer::Shutdown(*system); delete system;
        });
    now->store(2'100'000'001);
    BackendSystemTestPeer::ProcessCallbackTick(
        *system, 1'000'000'010, now->load());
    BackendSystemTestPeer::ReceiveReceipt(*system,
        make_receipt(101, 2, 1'000'000'020));
    const auto timed_out = BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'010, 2);
    EXPECT_NE(timed_out.disposition, GateDisposition::Applied);
    EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(*system));
    EXPECT_EQ(BackendSystemTestPeer::ReceiptGateFaultReason(*system),
        "actuator_watchdog_expired");
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(*system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(*system));
    EXPECT_EQ(BackendSystemTestPeer::Watermark(*system), 100u);
    EXPECT_NE(BackendSystemTestPeer::FaultFlags(*system) &
        BackendState::FAULT_COMMAND_STALE, 0u);

    now->store(2'100'000'002);
    BackendSystemTestPeer::ProcessCallbackTick(
        *system, 1'000'000'020, now->load());
    const auto late = BackendSystemTestPeer::ProcessReceiptGateTick(
        *system, 1'000'000'020, 3);
    EXPECT_NE(late.disposition, GateDisposition::Applied);
    EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(*system));
    EXPECT_EQ(BackendSystemTestPeer::GateWatermark(*system), 100u);
    EXPECT_EQ(BackendSystemTestPeer::ExpectedSafeStopSequence(*system), 2u);
  }
}

TEST(BackendSystemLifecycle, BlockedGateDiagnosticDoesNotHoldControlMutex)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) { BackendSystemTestPeer::Shutdown(system); });
  BackendSystemTestPeer::SetSteadyClockNow(system, [] { return 2'000'000'000LL; });
  Receipt receipt;
  receipt.header.frame_id = "base_link";
  SetStamp(receipt.header.stamp, 1'000'000'010);
  receipt.episode_generation = receipt.reset_epoch = receipt.runtime_generation = 1;
  receipt.source = Receipt::SOURCE_SAFE_STOP;
  receipt.sequence = 1;
  receipt.source_instance_id = 33;
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = 100;
  BackendSystemTestPeer::ReceiveReceipt(system, receipt);
  BackendSystemTestPeer::DrainReceiptIngress(system);

  std::promise<void> writer_entered, release_writer, clock_read;
  auto release = release_writer.get_future().share();
  std::thread writer([&] {
    BackendSystemTestPeer::EmitStructuredDiagnostic(system, [&] {
      writer_entered.set_value();
      release.wait();
    });
  });
  writer_entered.get_future().wait();
  BackendSystemTestPeer::SetSteadyClockNow(system, [&] {
    clock_read.set_value();
    return 2'000'000'000LL;
  });
  GateResult result;
  std::thread tick([&] {
    result = BackendSystemTestPeer::ProcessReceiptGateTick(system, 1'000'000'010, 1);
  });
  clock_read.get_future().wait();
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(200);
  bool available = false;
  while (std::chrono::steady_clock::now() < deadline && !available)
  {
    available = BackendSystemTestPeer::CallbackMutexAvailable(system);
    if (!available) std::this_thread::yield();
  }
  release_writer.set_value();
  writer.join();
  tick.join();
  EXPECT_TRUE(available);
  EXPECT_EQ(result.disposition, GateDisposition::Anchored);
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 100u);
  EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(system));
}

TEST(BackendSystemLifecycle, WatchdogLatchesBeforeBlockedDiagnostic)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) { BackendSystemTestPeer::Shutdown(system); });
  BackendSystemTestPeer::SetSteadyClockNow(system, [] { return 2'000'000'000LL; });
  Receipt receipt;
  receipt.header.frame_id = "base_link";
  SetStamp(receipt.header.stamp, 1'000'000'010);
  receipt.episode_generation = receipt.reset_epoch = receipt.runtime_generation = 1;
  receipt.source = Receipt::SOURCE_SAFE_STOP;
  receipt.sequence = 1;
  receipt.source_instance_id = 33;
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = 100;
  BackendSystemTestPeer::ReceiveReceipt(system, receipt);
  BackendSystemTestPeer::DrainReceiptIngress(system);
  ASSERT_EQ(BackendSystemTestPeer::ProcessReceiptGateTick(system, 1'000'000'010, 1).disposition,
            GateDisposition::Anchored);

  std::promise<void> writer_entered, release_writer, clock_read;
  auto release = release_writer.get_future().share();
  std::thread writer([&] {
    BackendSystemTestPeer::EmitStructuredDiagnostic(system, [&] {
      writer_entered.set_value();
      release.wait();
    });
  });
  writer_entered.get_future().wait();
  BackendSystemTestPeer::SetSteadyClockNow(system, [&] {
    clock_read.set_value();
    return 2'100'000'001LL;
  });
  std::thread tick([&] { BackendSystemTestPeer::ProcessReceiptGateTick(system, 1'000'000'020, 2); });
  clock_read.get_future().wait();
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(200);
  bool available = false, faulted = false;
  while (std::chrono::steady_clock::now() < deadline && !available)
  {
    auto lock = BackendSystemTestPeer::TryLockReceiptCallbackMutex(system);
    if (lock.owns_lock())
    {
      available = true;
      faulted = BackendSystemTestPeer::ReceiptGateFaulted(system);
    }
    else std::this_thread::yield();
  }
  release_writer.set_value();
  writer.join();
  tick.join();
  EXPECT_TRUE(available);
  EXPECT_TRUE(faulted);
  EXPECT_EQ(BackendSystemTestPeer::ReceiptGateFaultReason(system), "actuator_watchdog_expired");
  EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemLifecycle, ReceiptDiagnosticsSeparateIngressQueueAndMutexTiming)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) {
        BackendSystemTestPeer::Shutdown(system);
      });
  std::atomic<std::int64_t> next_ns{2'000'000'000};
  BackendSystemTestPeer::SetSteadyClockNow(system,
      [&]() { return next_ns.fetch_add(10); });
  std::vector<std::array<std::int64_t, 9>> timings;
  std::atomic_bool observer_outside_callback_lock{false};
  BackendSystemTestPeer::SetReceiptTimingObserver(system, [&](
      const std::array<std::int64_t, 9> &timing) {
        observer_outside_callback_lock.store(
            BackendSystemTestPeer::CallbackMutexAvailable(system));
        timings.push_back(timing);
      });
  Receipt receipt;
  receipt.header.frame_id = "base_link";
  SetStamp(receipt.header.stamp, 1'000'000'010);
  receipt.episode_generation = 1;
  receipt.reset_epoch = 1;
  receipt.runtime_generation = 1;
  receipt.source = Receipt::SOURCE_SAFE_STOP;
  receipt.sequence = 1;
  receipt.source_instance_id = 33;
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = 100;
  BackendSystemTestPeer::ReceiveReceipt(system, receipt);
  BackendSystemTestPeer::DrainReceiptIngress(system);

  ASSERT_EQ(timings.size(), 1u);
  const auto &timing = timings.front();
  EXPECT_LE(timing[0], timing[1]);  // receipt ingress -> ingress-lock wait start
  EXPECT_LE(timing[1], timing[2]);  // ingress-lock wait start -> acquired
  EXPECT_LE(timing[2], timing[3]);  // acquired -> enqueue complete
  EXPECT_LE(timing[3], timing[4]);  // enqueue complete -> processing start
  EXPECT_LE(timing[4], timing[5]);  // processing start -> callback-lock wait
  EXPECT_LE(timing[5], timing[6]);  // callback-lock wait -> acquired
  EXPECT_LE(timing[6], timing[7]);  // acquired -> gate enqueue complete
  EXPECT_LE(timing[7], timing[8]);  // gate enqueue complete -> callback complete
  EXPECT_GT(timing[4] - timing[3], 0);
  EXPECT_GE(timing[6] - timing[5], 0);
  EXPECT_TRUE(observer_outside_callback_lock.load());
}

TEST(BackendSystemLifecycle, ReceiptCallbackIngressOverflowFailsClosed)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) {
        BackendSystemTestPeer::Shutdown(system);
      });
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'000);
  Receipt receipt;
  receipt.header.frame_id = "base_link";
  SetStamp(receipt.header.stamp, 1'000'000'010);
  receipt.episode_generation = 1;
  receipt.reset_epoch = 1;
  receipt.runtime_generation = 1;
  receipt.source = Receipt::SOURCE_SAFE_STOP;
  receipt.sequence = 1;
  receipt.source_instance_id = 33;
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = 100;

  for (std::size_t index = 0; index < ReceiptGate::kQueueCapacity; ++index)
    BackendSystemTestPeer::ReceiveReceipt(system, receipt);
  BackendSystemTestPeer::ReceiveReceipt(system, receipt);
  EXPECT_EQ(BackendSystemTestPeer::ReceiptIngressQueueSize(system),
            ReceiptGate::kQueueCapacity);
  EXPECT_NE(BackendSystemTestPeer::CallbackFaultFlags(system) & BackendState::FAULT_QUEUE,
            0u);
  BackendSystemTestPeer::ProcessCallbackTick(
      system, 1'000'000'010, 2'000'000'000);
  EXPECT_EQ(BackendSystemTestPeer::ReceiptQueueSize(system),
            ReceiptGate::kQueueCapacity);
  EXPECT_NE(BackendSystemTestPeer::CallbackFaultFlags(system) & BackendState::FAULT_QUEUE,
            0u);
}

TEST(BackendSystemLifecycle, HeartbeatAppendCompletesBeforeShutdownEndAndClose)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  char path_template[] = "/tmp/b23-heartbeat-shutdown-XXXXXX";
  const int fd = mkstemp(path_template);
  ASSERT_GE(fd, 0);
  const std::string path(path_template);
  ASSERT_EQ(fchmod(fd, 0600), 0);
  constexpr std::uint32_t kCapacity = 4;
  constexpr std::size_t kFileSize = mecanum_sim_backend::heartbeat_trace::header_size +
      kCapacity * mecanum_sim_backend::heartbeat_trace::record_size;
  ASSERT_EQ(ftruncate(fd, kFileSize), 0);
  struct stat file_info {};
  ASSERT_EQ(fstat(fd, &file_info), 0);
  const std::string uuid = "00000000-0000-0000-0000-000000000001";
  auto *writer = hbtrace_open_path(path.c_str(),
      static_cast<std::uint64_t>(file_info.st_dev),
      static_cast<std::uint64_t>(file_info.st_ino), kCapacity, uuid.c_str(),
      uuid.c_str(), 8, std::string(64, 'a').c_str(), "b2_training_arena",
      "CLOCK_MONOTONIC", "backend", "linux-clock-v1");
  ASSERT_NE(writer, nullptr);
  ASSERT_EQ(hbtrace_append(writer, 1, hbtrace_clock_monotonic_ns(),
      0, nullptr, 0), 1);
  BackendSystemTestPeer::SetHeartbeatTraceWriter(system, writer);

  std::atomic_bool append_entered{false};
  std::atomic_bool shutdown_done{false};
  std::atomic_bool append_done{false};
  std::mutex release_mutex;
  std::condition_variable release_cv;
  bool release_append = false;
  BackendSystemTestPeer::SetHeartbeatAppendHook(system, [&]() {
    append_entered.store(true);
    std::unique_lock<std::mutex> lock(release_mutex);
    release_cv.wait(lock, [&]() { return release_append; });
  });

  std::thread append_thread;
  std::thread shutdown_thread;
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) {
        {
          std::lock_guard<std::mutex> lock(release_mutex);
          release_append = true;
        }
        release_cv.notify_all();
        if (append_thread.joinable()) append_thread.join();
        if (shutdown_thread.joinable()) shutdown_thread.join();
        BackendSystemTestPeer::Shutdown(system);
        close(fd);
        unlink(path.c_str());
      });

  append_thread = std::thread([&]() {
    BackendSystemTestPeer::RecordHeartbeatTrace(system, 2, 7);
    append_done.store(true);
  });
  ASSERT_TRUE([&]() {
    const auto deadline = std::chrono::steady_clock::now() +
        std::chrono::seconds(1);
    while (!append_entered.load() && std::chrono::steady_clock::now() < deadline)
      std::this_thread::yield();
    return append_entered.load();
  }());

  shutdown_thread = std::thread([&]() {
    BackendSystemTestPeer::Shutdown(system);
    shutdown_done.store(true);
  });
  ASSERT_TRUE([&]() {
    const auto deadline = std::chrono::steady_clock::now() +
        std::chrono::seconds(1);
    while (!BackendSystemTestPeer::ShutdownStarted(system) &&
           std::chrono::steady_clock::now() < deadline)
      std::this_thread::yield();
    return BackendSystemTestPeer::ShutdownStarted(system);
  }());
  EXPECT_FALSE(shutdown_done.load());
  EXPECT_FALSE(append_done.load());

  {
    std::lock_guard<std::mutex> lock(release_mutex);
    release_append = true;
  }
  release_cv.notify_all();
  append_thread.join();
  shutdown_thread.join();
  EXPECT_TRUE(append_done.load());
  EXPECT_TRUE(shutdown_done.load());
  EXPECT_TRUE(BackendSystemTestPeer::HeartbeatTraceError(system).empty());

  BackendSystemTestPeer::Shutdown(system);  // idempotent
  BackendSystemTestPeer::RecordHeartbeatTrace(system, 2, 8);  // closed writer
  auto *bytes = static_cast<unsigned char *>(mmap(nullptr, kFileSize,
      PROT_READ, MAP_SHARED, fd, 0));
  ASSERT_NE(bytes, MAP_FAILED);
  const auto read32 = [](const unsigned char *value) {
    return static_cast<std::uint32_t>(value[0]) |
        (static_cast<std::uint32_t>(value[1]) << 8) |
        (static_cast<std::uint32_t>(value[2]) << 16) |
        (static_cast<std::uint32_t>(value[3]) << 24);
  };
  const auto kind_at = [&](std::size_t index) {
    return read32(bytes + mecanum_sim_backend::heartbeat_trace::header_size +
        index * mecanum_sim_backend::heartbeat_trace::record_size + 8);
  };
  for (std::size_t index = 0; index < 3; ++index)
    EXPECT_EQ(read32(bytes + mecanum_sim_backend::heartbeat_trace::header_size +
        index * mecanum_sim_backend::heartbeat_trace::record_size + 92),
        mecanum_sim_backend::heartbeat_trace::record_complete);
  EXPECT_EQ(kind_at(0), 1u);  // BEGIN
  EXPECT_EQ(kind_at(1), 2u);  // in-flight append
  EXPECT_EQ(kind_at(2), 3u);  // END after append
  EXPECT_EQ(read32(bytes + mecanum_sim_backend::heartbeat_trace::header_size +
      3 * mecanum_sim_backend::heartbeat_trace::record_size + 92), 0u);
  munmap(bytes, kFileSize);
  cleanup.release();
  close(fd);
  unlink(path.c_str());
}

TEST(BackendSystemLifecycle,
     ReceiptIngressKeepsSequenceContinuousWhenMainCallbackIsBlocked)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  ASSERT_TRUE(BackendSystemTestPeer::ReceiptIngressIsolated(system));
  EXPECT_EQ(BackendSystemTestPeer::ReceiptHistoryDepth(system), 1u);

  rclcpp::NodeOptions options;
  options.context(BackendSystemTestPeer::Context(system));
  auto publisher_node = std::make_shared<rclcpp::Node>(
      "mecanum_sim_backend_receipt_test_publisher", options);
  const auto qos = rclcpp::QoS(rclcpp::KeepLast(1)).reliable().transient_local();
  auto publisher = publisher_node->create_publisher<Receipt>(
      "/mecanum/final_issued_command", qos);
  const auto discovery_deadline = std::chrono::steady_clock::now() +
      std::chrono::seconds(3);
  while (publisher->get_subscription_count() == 0 &&
         std::chrono::steady_clock::now() < discovery_deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
  ASSERT_GT(publisher->get_subscription_count(), 0u);

  const auto publish_zero = [&](std::uint64_t final_sequence,
                                std::uint64_t safe_stop_sequence) {
    Receipt receipt;
    receipt.header.frame_id = "base_link";
    const auto stamp_ns = 1'000'000'000LL +
        static_cast<std::int64_t>(final_sequence) * 10'000'000LL;
    receipt.header.stamp.sec = static_cast<std::int32_t>(stamp_ns / 1'000'000'000LL);
    receipt.header.stamp.nanosec = static_cast<std::uint32_t>(stamp_ns % 1'000'000'000LL);
    receipt.episode_generation = 1;
    receipt.reset_epoch = 1;
    receipt.runtime_generation = 1;
    receipt.source = Receipt::SOURCE_SAFE_STOP;
    receipt.sequence = safe_stop_sequence;
    receipt.source_instance_id = 33;
    receipt.final_publisher_instance_id = 11;
    receipt.final_publish_sequence = final_sequence;
    publisher->publish(receipt);
  };

  publish_zero(1, 1);
  const auto first_deadline = std::chrono::steady_clock::now() +
      std::chrono::seconds(2);
  while (BackendSystemTestPeer::ReceiptIngressQueueSize(system) < 1 &&
         std::chrono::steady_clock::now() < first_deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  BackendSystemTestPeer::DrainReceiptIngress(system);
  ASSERT_EQ(BackendSystemTestPeer::ReceiptQueueSize(system), 1u);
  auto anchored = BackendSystemTestPeer::ConsumeReceipt(
      system, 1'020'000'000, BackendSystemTestPeer::SteadyNow(system));
  ASSERT_EQ(anchored.disposition, GateDisposition::Anchored) << anchored.reason;

  std::atomic_bool main_executor_busy{false};
  auto busy_timer = BackendSystemTestPeer::MainNode(system)->create_wall_timer(
      std::chrono::milliseconds(5), [&main_executor_busy]() {
        if (!main_executor_busy.exchange(true))
          std::this_thread::sleep_for(std::chrono::milliseconds(180));
      });
  // ASSERT_* returns from the test body. This guard makes every such path
  // cancel the timer and join both executors before the captured atomic dies.
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) {
        if (busy_timer) busy_timer->cancel();
        publisher.reset();
        publisher_node.reset();
        BackendSystemTestPeer::Shutdown(system);
      });
  const auto busy_deadline = std::chrono::steady_clock::now() +
      std::chrono::seconds(2);
  while (!main_executor_busy.load() && std::chrono::steady_clock::now() < busy_deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  ASSERT_TRUE(main_executor_busy.load());

  constexpr std::uint64_t kBurstCount = 8;
  for (std::uint64_t offset = 0; offset < kBurstCount; ++offset)
  {
    publish_zero(offset + 2, offset + 2);
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
  }
  const auto burst_deadline = std::chrono::steady_clock::now() +
      std::chrono::seconds(2);
  while (BackendSystemTestPeer::ReceiptIngressQueueSize(system) < kBurstCount &&
         std::chrono::steady_clock::now() < burst_deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  BackendSystemTestPeer::DrainReceiptIngress(system);
  ASSERT_EQ(BackendSystemTestPeer::ReceiptQueueSize(system), kBurstCount);

  for (std::uint64_t sequence = 2; sequence < kBurstCount + 2; ++sequence)
  {
    const auto stamp_ns = 1'000'000'000LL +
        static_cast<std::int64_t>(sequence) * 10'000'000LL;
    const auto applied = BackendSystemTestPeer::ConsumeReceipt(
        system, stamp_ns, BackendSystemTestPeer::SteadyNow(system));
    EXPECT_EQ(applied.disposition, GateDisposition::Applied) << applied.reason;
    ASSERT_TRUE(applied.accepted.has_value());
    EXPECT_EQ(applied.accepted->key.publish_sequence, sequence);
  }
  EXPECT_EQ(BackendSystemTestPeer::Watermark(system), kBurstCount + 1);

  // The receipt contract uses TRANSIENT_LOCAL + KEEP_LAST(1). Receipt ingress
  // stays independent of callback_mutex_, so a slow main callback cannot make
  // a contiguous burst coalesce before the gate consumes it.
  auto callback_lock =
      BackendSystemTestPeer::LockReceiptCallbackMutex(system);
  constexpr std::uint64_t kContiguousLast = 15;
  publish_zero(10, 10);
  std::this_thread::sleep_for(std::chrono::milliseconds(25));
  for (std::uint64_t sequence = 11; sequence <= kContiguousLast; ++sequence)
  {
    publish_zero(sequence, sequence);
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
  }
  callback_lock.unlock();
  const auto ingress_deadline = std::chrono::steady_clock::now() +
      std::chrono::seconds(2);
  constexpr std::size_t kExpectedIngress = kContiguousLast - 9;
  while (BackendSystemTestPeer::ReceiptIngressQueueSize(system) < kExpectedIngress &&
         std::chrono::steady_clock::now() < ingress_deadline)
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
  EXPECT_EQ(BackendSystemTestPeer::ReceiptIngressQueueSize(system), kExpectedIngress);
  BackendSystemTestPeer::DrainReceiptIngress(system);
  ASSERT_EQ(BackendSystemTestPeer::ReceiptQueueSize(system), kExpectedIngress);
  while (BackendSystemTestPeer::ReceiptQueueSize(system) > 0)
  {
    const auto applied = BackendSystemTestPeer::ConsumeReceipt(
        system, 1'000'000'000LL +
            static_cast<std::int64_t>(kContiguousLast) * 10'000'000LL,
        BackendSystemTestPeer::SteadyNow(system));
    EXPECT_EQ(applied.disposition, GateDisposition::Applied) << applied.reason;
  }
  EXPECT_EQ(BackendSystemTestPeer::Watermark(system), kContiguousLast);
  EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(system));
  const auto timeout_path_returns_early = [&]() {
    auto timeout_cleanup = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) {
          if (busy_timer) busy_timer->cancel();
          publisher.reset();
          publisher_node.reset();
          BackendSystemTestPeer::Shutdown(system);
        });
    const auto expired_deadline = std::chrono::steady_clock::now();
    return std::chrono::steady_clock::now() < expired_deadline;
  };
  EXPECT_FALSE(timeout_path_returns_early());
  EXPECT_TRUE(BackendSystemTestPeer::ShutdownStarted(system));
  cleanup.release();
}

TEST(BackendSystemLifecycle, StructuredDiagnosticRecordsAreNotInterleaved)
{
  BackendSystem system;
  std::string captured;
  auto write = [&](const std::string &record) {
    BackendSystemTestPeer::EmitStructuredDiagnostic(system, [&] {
      for (const char byte : record)
      {
        captured.push_back(byte);
        std::this_thread::yield();
      }
    });
  };
  std::thread first([&] { for (int i = 0; i < 100; ++i) write("A\n"); });
  std::thread second([&] { for (int i = 0; i < 100; ++i) write("B\n"); });
  first.join();
  second.join();

  std::istringstream lines(captured);
  std::string line;
  std::uint32_t count_a = 0, count_b = 0, total = 0;
  while (std::getline(lines, line))
  {
    EXPECT_TRUE(line == "A" || line == "B");
    count_a += line == "A";
    count_b += line == "B";
    ++total;
  }
  EXPECT_EQ(count_a, 100u);
  EXPECT_EQ(count_b, 100u);
  EXPECT_EQ(total, 200u);
}

TEST(BackendInvariants, BodyFrameConversionPreservesVyAndMeasuredVerticalComponents)
{
  const double h=0.7071067811865476;
  MeasuredWorldTwist3D measured{{0,1,0.2},{0.1,0.2,0.3}}; std::string reason;
  auto body=ComposeBodyPlanarCommand(measured,{0,0,h,h},0.2,-0.1,0.4,reason);
  ASSERT_TRUE(body.has_value()) << reason;
  EXPECT_NEAR(body->linear[0],0.2,1e-12); EXPECT_NEAR(body->linear[1],-0.1,1e-12);
  EXPECT_NEAR(body->linear[2],0.2,1e-12); EXPECT_NEAR(body->angular[0],0.2,1e-12);
  EXPECT_NEAR(body->angular[1],-0.1,1e-12); EXPECT_NEAR(body->angular[2],0.4,1e-12);
}

TEST(BackendInvariants, SafeStopDuringContactRequiresHealthyCoveredExactZero)
{
  ContactDecision contact;
  contact.healthy = true;
  contact.coverage_complete = true;
  contact.contact_active = true;
  const std::array<double, 6> zero{};

  EXPECT_TRUE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, contact, 0, true));

  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      false, Receipt::SOURCE_SAFE_STOP, zero, contact, 0, true));
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_POLICY, zero, contact, 0, true));
  auto moving = zero;
  moving[0] = 0.001;
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, moving, contact, 0, true));
  auto incomplete = contact;
  incomplete.coverage_complete = false;
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, incomplete, 0, true));
  auto unhealthy = contact;
  unhealthy.healthy = false;
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, unhealthy, 0, true));
  auto no_contact = contact;
  no_contact.contact_active = false;
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, no_contact, 0, true));
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, contact,
      BackendState::FAULT_COMMAND_SEQUENCE, true));
  EXPECT_FALSE(backend_detail::MayApplySafeStopDuringContact(
      true, Receipt::SOURCE_SAFE_STOP, zero, contact, 0, false));
}

TEST(BackendInvariants, PhysicsEngineFingerprintResolvesSelectedBinary)
{
  const char *ament_prefixes = std::getenv("AMENT_PREFIX_PATH");
  ASSERT_NE(ament_prefixes, nullptr);
  std::vector<std::filesystem::path> engine_libraries;
  std::stringstream prefixes(ament_prefixes);
  std::string prefix;
  while (std::getline(prefixes, prefix, ':'))
  {
    const auto vendor_lib = std::filesystem::path(prefix) /
        "opt/gz_physics_vendor/lib";
    if (!std::filesystem::is_directory(vendor_lib)) continue;
    for (const auto &entry : std::filesystem::recursive_directory_iterator(
             vendor_lib))
    {
      if (!entry.is_regular_file() ||
          entry.path().parent_path().filename() != "engine-plugins")
        continue;
      const auto filename = entry.path().filename().string();
      if (filename.find("dartsim-plugin.so") != std::string::npos)
        engine_libraries.push_back(std::filesystem::canonical(entry.path()));
    }
  }
  std::sort(engine_libraries.begin(), engine_libraries.end());
  engine_libraries.erase(
      std::unique(engine_libraries.begin(), engine_libraries.end()),
      engine_libraries.end());
  ASSERT_EQ(engine_libraries.size(), 1u)
      << "the pinned Gazebo dependency must resolve exactly one default DART engine";

  const char *old_path = std::getenv("GZ_SIM_PHYSICS_ENGINE_PATH");
  const bool had_old_path = old_path != nullptr;
  const std::string old_path_value = had_old_path ? old_path : "";
  ASSERT_EQ(setenv("GZ_SIM_PHYSICS_ENGINE_PATH",
                   engine_libraries.front().parent_path().c_str(), 1), 0);
  struct RestoreEnginePath
  {
    bool had_value;
    std::string value;
    ~RestoreEnginePath()
    {
      if (had_value) setenv("GZ_SIM_PHYSICS_ENGINE_PATH", value.c_str(), 1);
      else unsetenv("GZ_SIM_PHYSICS_ENGINE_PATH");
    }
  } restore{had_old_path, old_path_value};

  gz::sim::EntityComponentManager logical_ecm;
  BackendSystem logical_system;
  const auto logical = BackendSystemTestPeer::CapturePhysicsEngine(
      logical_system, logical_ecm, "gz-physics-dartsim-plugin");
  EXPECT_EQ(logical.first, engine_libraries.front().string());
  EXPECT_EQ(logical.second, BackendSystemTestPeer::FingerprintBytes(
      ReadFileBytes(engine_libraries.front())));

  gz::sim::EntityComponentManager absolute_ecm;
  BackendSystem absolute_system;
  const auto absolute = BackendSystemTestPeer::CapturePhysicsEngine(
      absolute_system, absolute_ecm, engine_libraries.front().string());
  EXPECT_EQ(absolute.first, engine_libraries.front().string());
  EXPECT_EQ(absolute.second, logical.second);

  gz::sim::EntityComponentManager unknown_ecm;
  BackendSystem unknown_system;
  const auto unknown = BackendSystemTestPeer::CapturePhysicsEngine(
      unknown_system, unknown_ecm, "unknown-physics-engine-plugin");
  EXPECT_TRUE(unknown.first.empty());
  EXPECT_TRUE(unknown.second.empty());
}

TEST(BackendInvariants, ConvertsYawPlusMinusNinetyWithoutDoubleRotation)
{
  std::string reason; MeasuredWorldTwist3D m{{0,1,0},{0,0,0}};
  auto positive=ComposeBodyPlanarCommand(m,{0,0,0.7071067811865476,0.7071067811865476},0.25,-0.20,0.80,reason);
  ASSERT_TRUE(positive); EXPECT_DOUBLE_EQ(positive->linear[0],0.25); EXPECT_DOUBLE_EQ(positive->linear[1],-0.20);
  auto negative=ComposeBodyPlanarCommand(m,{0,0,-0.7071067811865476,0.7071067811865476},0.25,-0.20,0.80,reason);
  ASSERT_TRUE(negative); EXPECT_DOUBLE_EQ(negative->linear[0],0.25); EXPECT_DOUBLE_EQ(negative->linear[1],-0.20);
}

TEST(BackendInvariants, RollPitchOrientationAndMissingMeasurementFailClosed)
{
  std::string reason; MeasuredWorldTwist3D m{{0.2,0.3,0.4},{0.1,0.2,0.3}};
  auto body=ComposeBodyPlanarCommand(m,{0.2,0.3,0.1,0.9},0.25,0.2,0.8,reason);
  ASSERT_TRUE(body); EXPECT_DOUBLE_EQ(body->linear[0],0.25); EXPECT_DOUBLE_EQ(body->linear[1],0.2);
  m.linear[2]=std::numeric_limits<double>::quiet_NaN();
  EXPECT_FALSE(ComposeBodyPlanarCommand(m,{0,0,0,1},0.1,0.1,0.1,reason));
  EXPECT_EQ(reason,"missing_or_non_finite_linear_measurement");
}

TEST(BackendInvariants, ZeroCommandIsNotAZeroMeasurement)
{
  MeasuredWorldTwist3D missing{{NAN,0,0},{0,0,0}}; std::string reason;
  EXPECT_FALSE(ComposeBodyPlanarCommand(missing,{0,0,0,1},0,0,0,reason));
}

TEST(BackendInvariants, PostPhysicsPoseDeltaRejectsStaleVelocityAtStandstill)
{
  // Gazebo 8.11 only refreshes velocity components for links in the changed-
  // pose set. A stationary pose therefore must not inherit a prior twist.
  const auto measured = DerivePostPhysicsTwistFromPoseDelta(
      {1.0, -2.0, 0.1}, {0.0, 0.0, 0.0, 1.0},
      {1.0, -2.0, 0.1}, {0.0, 0.0, 0.0, 1.0},
      1'000'000'000, 1'010'000'000);
  ASSERT_TRUE(measured);
  for (const auto value : measured->linear) EXPECT_NEAR(value, 0.0, 1e-12);
  for (const auto value : measured->angular) EXPECT_NEAR(value, 0.0, 1e-12);
}

TEST(BackendInvariants, PostPhysicsPoseDeltaMeasuresBodyTwistAndRejectsBadTime)
{
  const double half_angle = 0.001;
  const auto measured = DerivePostPhysicsTwistFromPoseDelta(
      {0.0, 0.0, 0.0}, {0.0, 0.0, 0.0, 1.0},
      {0.01, 0.0, 0.0}, {0.0, 0.0, std::sin(half_angle), std::cos(half_angle)},
      2'000'000'000, 2'010'000'000);
  ASSERT_TRUE(measured);
  EXPECT_NEAR(measured->linear[0], std::cos(0.002), 1e-9);
  EXPECT_NEAR(measured->linear[1], -std::sin(0.002), 1e-9);
  EXPECT_NEAR(measured->angular[0], 0.0, 1e-9);
  EXPECT_NEAR(measured->angular[1], 0.0, 1e-9);
  EXPECT_NEAR(measured->angular[2], 0.2, 1e-9);
  EXPECT_FALSE(DerivePostPhysicsTwistFromPoseDelta(
      {0, 0, 0}, {0, 0, 0, 1}, {0, 0, 0}, {0, 0, 0, 1}, 5, 5));
  EXPECT_FALSE(DerivePostPhysicsTwistFromPoseDelta(
      {0, 0, 0}, {0, 0, 0, 0}, {0, 0, 0}, {0, 0, 0, 1}, 5, 6));
}

TEST(BackendInvariants, ContactPairsUseCollisionEntityIdsAndExactFloorPair)
{
  const std::unordered_map<std::uint64_t, std::string> tracked{
      {11, "world::mecanum_b2::Wheel_LF_1::wheel_collision"},
      {12, "world::mecanum_b2::base_link::chassis_collision"},
  };
  const std::unordered_set<std::string> wheel_floor{
      "world::mecanum_b2::Wheel_LF_1::wheel_collision",
  };
  const auto wheel = ClassifyContactPair(11, 99, 99, tracked, wheel_floor);
  EXPECT_TRUE(wheel.tracked);
  EXPECT_TRUE(wheel.exact_floor_pair);
  EXPECT_TRUE(wheel.wheel_floor_ignore);
  const auto chassis = ClassifyContactPair(12, 99, 99, tracked, wheel_floor);
  EXPECT_TRUE(chassis.tracked);
  EXPECT_TRUE(chassis.exact_floor_pair);
  EXPECT_FALSE(chassis.wheel_floor_ignore);
  const auto other_floor = ClassifyContactPair(11, 98, 99, tracked, wheel_floor);
  EXPECT_TRUE(other_floor.tracked);
  EXPECT_FALSE(other_floor.exact_floor_pair);
  EXPECT_FALSE(other_floor.wheel_floor_ignore);
  EXPECT_FALSE(ClassifyContactPair(98, 97, 99, tracked, wheel_floor).tracked);
}

TEST(BackendInvariants, ServerSceneRequiresOneExpectedRobotInExpectedWorld)
{
  EXPECT_TRUE(IsUniqueWorldModel(10, 1, {{10, 1}}));
  EXPECT_FALSE(IsUniqueWorldModel(10, 1, {}));
  EXPECT_FALSE(IsUniqueWorldModel(10, 1, {{10, 1}, {11, 1}}));
  EXPECT_FALSE(IsUniqueWorldModel(10, 2, {{10, 1}}));
  EXPECT_FALSE(IsUniqueWorldModel(0, 1, {{10, 1}}));
}

TEST(BackendSystemLifecycle, MissingModelAndEarlyCallbackRemainInhibited)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::ConfigureMissingModel(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
  EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);

  Receipt receipt;
  BackendSystemTestPeer::EarlyReceipt(system, receipt);
  BackendSystemTestPeer::CallUpdateHooks(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
  EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
  EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
}

TEST(BackendSystemLifecycle, MissingWorldAndLinkStayInhibitedAcrossHooks)
{
  for (const bool create_world : {false, true})
  {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    ASSERT_TRUE(BackendSystemTestPeer::ConfigureInvalidModel(
        system, ecm, create_world));
    BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
    Receipt receipt;
    BackendSystemTestPeer::EarlyReceipt(system, receipt);
    BackendSystemTestPeer::CallUpdateHooks(system, ecm);
    BackendSystemTestPeer::CallUpdateHooks(system, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
    BackendSystemTestPeer::Shutdown(system);
    BackendSystemTestPeer::Shutdown(system);
    BackendSystemTestPeer::CallUpdateHooks(system, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
  }
}

TEST(BackendSystemLifecycle, SdfEntityCreatorDefersBackendInitializationUntilParentExists)
{
  sdf::Root root;
  const auto world_path = BackendSystemTestPeer::DescriptionFile(
      "worlds/b2_training_arena.sdf");
  const auto models_path = BackendSystemTestPeer::DescriptionFile("models");
  sdf::ParserConfig parser_config;
  parser_config.SetFindCallback([models_path](const std::string &uri) {
    constexpr char kModelPrefix[] = "model://";
    if (uri.rfind(kModelPrefix, 0) != 0) return std::string{};
    return (models_path / uri.substr(sizeof(kModelPrefix) - 1)).string();
  });
  ASSERT_TRUE(root.Load(world_path.string(), parser_config).empty());
  auto *sdf_world = root.WorldByName("b2_training_arena");
  ASSERT_NE(sdf_world, nullptr);
  auto *robot = sdf_world->ModelByName("mecanum_b2");
  ASSERT_NE(robot, nullptr);
  bool bound_backend_plugin = false;
  for (auto &plugin : robot->Plugins())
  {
    if (plugin.Name() != "mecanum_sim_backend::BackendSystem") continue;
    const auto element = plugin.Element();
    ASSERT_NE(element, nullptr);
    ASSERT_TRUE(element->GetElement("session_id")->Set<std::string>(
        "sdf-creator-deferred-session"));
    ASSERT_TRUE(element->GetElement("config_hash")->Set<std::string>(
        std::string(64, 'a')));
    ASSERT_TRUE(element->GetElement("asset_manifest_sha256")->Set<std::string>(
        std::string(64, 'b')));
    ASSERT_TRUE(element->GetElement("coordinator_ingress_instance_id")
        ->Set<std::uint64_t>(71));
    bound_backend_plugin = true;
  }
  ASSERT_TRUE(bound_backend_plugin);

  gz::sim::EntityComponentManager ecm;
  gz::sim::EventManager events;
  BackendSystem system;
  const auto io = std::make_shared<DeferredInitializationIo>();
  BackendSystemTestPeer::InjectDeferredInitializationIo(system, io);
  bool configure_callback_seen = false;
  bool parent_missing_during_callback = false;
  gz::sim::Entity backend_model = gz::sim::kNullEntity;
  auto connection = events.Connect<gz::sim::events::LoadSdfPlugins>(
      [&](gz::sim::Entity entity, sdf::Plugins plugins) {
        for (const auto &plugin : plugins)
        {
          if (plugin.Name() != "mecanum_sim_backend::BackendSystem") continue;
          configure_callback_seen = true;
          backend_model = entity;
          parent_missing_during_callback =
              gz::sim::worldEntity(entity, ecm) == gz::sim::kNullEntity;
          system.Configure(entity, plugin.Element(), ecm, events);
        }
      });

  gz::sim::SdfEntityCreator creator(ecm, events);
  const auto world_entity = creator.CreateEntities(sdf_world);
  ASSERT_NE(world_entity, gz::sim::kNullEntity);
  ASSERT_TRUE(configure_callback_seen);
  EXPECT_TRUE(parent_missing_during_callback);
  EXPECT_EQ(io->runtime_creates, 0u);
  ASSERT_NE(backend_model, gz::sim::kNullEntity);
  EXPECT_EQ(gz::sim::worldEntity(backend_model, ecm), world_entity);

  BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
  EXPECT_TRUE(BackendSystemTestPeer::Configured(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(io->runtime_creates, backend_detail::kRuntimeResourceOrder.size());
  EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
  ASSERT_FALSE(io->applied_commands.empty());
  const auto &paused_command = io->applied_commands.back();
  EXPECT_DOUBLE_EQ(paused_command.linear[0], 0.0);
  EXPECT_DOUBLE_EQ(paused_command.linear[1], 0.0);
  EXPECT_DOUBLE_EQ(paused_command.linear[2], 0.0);
  EXPECT_DOUBLE_EQ(paused_command.angular[0], 0.0);
  EXPECT_DOUBLE_EQ(paused_command.angular[1], 0.0);
  EXPECT_DOUBLE_EQ(paused_command.angular[2], 0.0);
  ASSERT_FALSE(io->statuses.empty());
  EXPECT_EQ(io->statuses.back().session_id, "sdf-creator-deferred-session");
  EXPECT_EQ(io->statuses.back().config_hash, std::string(64, 'a'));
  EXPECT_TRUE(io->statuses.back().paused);
  EXPECT_TRUE(io->statuses.back().actuator_inhibited);
  EXPECT_FALSE(io->statuses.back().applied_receipt_valid);
  EXPECT_NE(BackendSystemTestPeer::FaultReason(system),
            "parent_world_missing");
  BackendSystemTestPeer::Shutdown(system);
  EXPECT_EQ(io->runtime_releases, backend_detail::kRuntimeResourceOrder.size());
  BackendSystemTestPeer::Shutdown(system);
  EXPECT_EQ(io->runtime_releases, backend_detail::kRuntimeResourceOrder.size());
}

TEST(BackendSystemLifecycle, FirstPausedUpdateLatchesMissingParentWithoutRetry)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<DeferredInitializationIo>();
  BackendSystemTestPeer::InjectDeferredInitializationIo(system, io);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureInvalidModel(
      system, ecm, false));
  BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
  EXPECT_EQ(BackendSystemTestPeer::FaultReason(system), "parent_world_missing");
  EXPECT_EQ(io->runtime_creates, 0u);

  const auto model = ecm.EntityByComponents(
      gz::sim::components::Name("mecanum_b2"),
      gz::sim::components::Model());
  const auto world = ecm.CreateEntity();
  ecm.CreateComponent(world,
      gz::sim::components::Name("b2_training_arena"));
  ecm.CreateComponent(world, gz::sim::components::World());
  ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
  BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
  EXPECT_EQ(BackendSystemTestPeer::FaultReason(system), "parent_world_missing");
  EXPECT_EQ(io->runtime_creates, 0u);
}

TEST(BackendSystemLifecycle, ShutdownBeforeFirstUpdateCancelsPendingInitialization)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<DeferredInitializationIo>();
  BackendSystemTestPeer::InjectDeferredInitializationIo(system, io);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureInvalidModel(
      system, ecm, false));
  BackendSystemTestPeer::Shutdown(system);
  const auto model = ecm.EntityByComponents(
      gz::sim::components::Name("mecanum_b2"),
      gz::sim::components::Model());
  const auto world = ecm.CreateEntity();
  ecm.CreateComponent(world,
      gz::sim::components::Name("b2_training_arena"));
  ecm.CreateComponent(world, gz::sim::components::World());
  ecm.CreateComponent(model, gz::sim::components::ParentEntity(world));
  BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
  EXPECT_EQ(io->runtime_creates, 0u);
  EXPECT_TRUE(io->statuses.empty());
}

TEST(BackendSystemLifecycle, FirstUpdateRejectsWrongIdentityDuplicateAndMissingLink)
{
  struct Case
  {
    std::string world_name;
    std::string model_name;
    bool create_base_link;
    bool duplicate_model;
    std::string expected_reason;
  };
  const std::vector<Case> cases{
    {"wrong_world", "mecanum_b2", true, false,
      "world_or_robot_identity_mismatch"},
    {"b2_training_arena", "wrong_robot", true, false,
      "world_or_robot_identity_mismatch"},
    {"b2_training_arena", "mecanum_b2", false, false,
      "base_link_missing"},
    {"b2_training_arena", "mecanum_b2", true, true,
      "robot_model_cardinality_or_world_mismatch"},
  };
  for (const auto &test_case : cases)
  {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    ASSERT_TRUE(BackendSystemTestPeer::ConfigureInvalidModel(
        system, ecm, true, test_case.world_name, test_case.model_name,
        test_case.create_base_link, test_case.duplicate_model));
    BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_EQ(BackendSystemTestPeer::FaultReason(system),
              test_case.expected_reason);
    BackendSystemTestPeer::CallPausedUpdateHooks(system, ecm);
    EXPECT_EQ(BackendSystemTestPeer::FaultReason(system),
              test_case.expected_reason);
  }
}

TEST(BackendSystemLifecycle, NativeResourceFactoryFailureRollsBackExactlyOnce)
{
  for (std::size_t fail_after = 1; fail_after <= backend_detail::kRuntimeResourceOrder.size(); ++fail_after)
  {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    const auto counters = std::make_shared<NativeFactoryCounters>();
    ASSERT_TRUE(BackendSystemTestPeer::ConfigureWithInjectedRuntimeFailure(
        system, ecm, counters, fail_after));

    EXPECT_EQ(counters->contact_created, 1u);
    EXPECT_EQ(counters->runtime_boundary_calls, 1u);
    EXPECT_EQ(counters->context_created, 1u);
    EXPECT_EQ(counters->context_released, 1u);
    EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system),
              static_cast<std::uint32_t>(BackendState::FAULT_CONTEXT |
                                         BackendState::FAULT_CONTACT_COVERAGE));
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));

    std::uint32_t created = 0;
    std::uint32_t released = 0;
    for (std::size_t index = 0; index < backend_detail::kRuntimeResourceOrder.size(); ++index)
    {
      const auto expected = index < fail_after ? 1u : 0u;
      EXPECT_EQ(counters->runtime_created[index], expected);
      EXPECT_EQ(counters->runtime_released[index], expected);
      created += counters->runtime_created[index];
      released += counters->runtime_released[index];
    }
    EXPECT_EQ(created, fail_after);
    EXPECT_EQ(released, fail_after);
    EXPECT_EQ(counters->context_created, 1u);
    EXPECT_EQ(counters->context_released, 1u);
    EXPECT_EQ(counters->contact_released, 1u);

    Receipt early_receipt;
    BackendSystemTestPeer::EarlyReceipt(system, early_receipt);
    EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u);
    BackendSystemTestPeer::CallUpdateHooks(system, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    EXPECT_EQ(counters->actuator_calls, 0u);
    EXPECT_EQ(counters->backend_state_calls, 0u);
    EXPECT_EQ(counters->ground_truth_calls, 0u);

    BackendSystemTestPeer::Shutdown(system);
    EXPECT_EQ(counters->contact_released, 1u);
    for (std::size_t index = 0; index < backend_detail::kRuntimeResourceOrder.size(); ++index)
      EXPECT_EQ(counters->runtime_released[index], index < fail_after ? 1u : 0u);
    BackendSystemTestPeer::Shutdown(system);
    BackendSystemTestPeer::CallUpdateHooks(system, ecm);
    EXPECT_EQ(counters->contact_released, 1u);
    for (std::size_t index = 0; index < backend_detail::kRuntimeResourceOrder.size(); ++index)
      EXPECT_EQ(counters->runtime_released[index], index < fail_after ? 1u : 0u);
    EXPECT_FALSE(BackendSystemTestPeer::Configured(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    EXPECT_EQ(counters->actuator_calls, 0u);
    EXPECT_EQ(counters->backend_state_calls, 0u);
    EXPECT_EQ(counters->ground_truth_calls, 0u);
  }
}

static void RunNativeResetObservation0Chain(
    bool mismatch_confirmation_context, bool missing_measurement_on_apply,
    bool reset_between_application_and_confirmation = false,
    bool inhibit_before_confirmation_apply = false,
    bool contact_gap_after_application = false,
    bool positive_policy_admission = false,
    int safety_freshness_case = 0, int query_revocation_case = 0,
    int admission_case = 0, int pause_case = 0, int closing_case = 0,
    bool lifecycle_heartbeat = false, bool inhibit_cache_revocation = false,
    bool pause_cache_revocation = false, bool policy_velocity_hold = false,
    bool simulation_reset_revocation = false)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<NativeResetChainIo>();
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'000);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(
      system, ecm, io));

  auto bind = BindSessionRequest();
  BindTestRequestToConfiguredBackend(bind, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, bind).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 200'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 1).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  auto start = ProbeStartRequest();
  if (lifecycle_heartbeat) SetStamp(start.lifecycle_header_stamp, 200'000'000);
  BindTestRequestToConfiguredBackend(start, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 2, 210'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED)
      << "reason=" << BackendSystemTestPeer::Cached(system, 2).reason_code;
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  ASSERT_EQ(io->spawn_calls, 1u);

  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
      ecm, BackendSystemTestPeer::WorldEntity(system)));
  const auto probe_collision = gz::sim::entitiesFromScopedName(
      "b2_training_arena::b2_capability_probe::link::collision", ecm);
  const auto floor_collision = gz::sim::entitiesFromScopedName(
      "b2_training_arena::ground_plane::link::collision", ecm);
  ASSERT_EQ(probe_collision.size(), 1u);
  ASSERT_EQ(floor_collision.size(), 1u);
  for (std::uint64_t iteration = 3; iteration <= 5; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, *probe_collision.begin(), *probe_collision.begin(),
        *floor_collision.begin(), true);
    BackendSystemTestPeer::RunProductionTick(
        system, ecm, iteration, 210'000'000 +
            static_cast<std::int64_t>(iteration - 1) * 10'000'000);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  }
  ASSERT_EQ(io->lift_calls, 0u);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 6, 260'000'000);
  EXPECT_EQ(io->lift_calls, 1u);
  BackendSystemTestPeer::SetProbePose(
      ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  BackendSystemTestPeer::SetProbeContact(
      ecm, *probe_collision.begin(), *probe_collision.begin(),
      *floor_collision.begin(), false);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 7, 270'000'000);
  for (std::uint64_t iteration = 8; iteration <= 11; ++iteration)
    BackendSystemTestPeer::RunProductionTick(
        system, ecm, iteration, 270'000'000 +
            static_cast<std::int64_t>(iteration - 7) * 10'000'000);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemoval);
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u)
      << BackendSystemTestPeer::ProbeReason(system);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

  BackendSystemTestPeer::RunProductionTick(system, ecm, 12, 320'000'000);
  ASSERT_EQ(io->remove_calls, 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  BackendSystemTestPeer::RemoveProbeFixture(ecm);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 13, 330'000'000);
  ASSERT_TRUE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "after probe";
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(io->spawn_calls, 1u);
  EXPECT_EQ(io->lift_calls, 1u);
  EXPECT_EQ(io->remove_calls, 1u);

  auto query = BaseControlRequest(3);
  BindTestRequestToConfiguredBackend(query, system);
  query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
  query.expected_binding_revision = 1;
  query.probe_start_request_sequence = 2;
  const auto queued_query = BackendSystemTestPeer::Receive(system, query);
  ASSERT_EQ(queued_query.result, ControlResponse::RESULT_QUEUED)
      << "reason=" << queued_query.reason_code
      << " revision=" << queued_query.binding_revision
      << " cached_start=" << BackendSystemTestPeer::Cached(system, 2).result
      << " capability=" << BackendSystemTestPeer::CapabilityVerified(system);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 14, 340'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).contact_capability_state,
            ControlResponse::CAPABILITY_VERIFIED);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

  if (simulation_reset_revocation)
  {
    const auto original_backend_instance = BackendSystemTestPeer::Cached(
        system, 3).backend_instance_id;
    gz::sim::UpdateInfo reset_info;
    reset_info.iterations = 14;
    reset_info.simTime = std::chrono::nanoseconds(0);
    BackendSystemTestPeer::SimulationReset(system, reset_info, ecm);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    EXPECT_NE(BackendSystemTestPeer::FaultFlags(system) &
              BackendState::FAULT_CLOCK, 0u);
    const auto query_replay = BackendSystemTestPeer::Receive(system, query);
    EXPECT_NE(query_replay.contact_capability_state,
              ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_EQ(query_replay.proof_backend_instance_id, 0u);
    EXPECT_TRUE(query_replay.proof_session_id.empty());

    auto inhibit = BaseControlRequest(4);
    BindTestRequestToConfiguredBackend(inhibit, system);
    inhibit.operation = ControlRequest::OP_INHIBIT;
    inhibit.expected_binding_revision = 1;
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, inhibit).result,
              ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 15, 10'000'000);
    const auto inhibit_ack = BackendSystemTestPeer::Cached(system, 4);
    EXPECT_EQ(inhibit_ack.result, ControlResponse::RESULT_APPLIED)
        << "reason=" << inhibit_ack.reason_code;
    EXPECT_EQ(inhibit_ack.backend_instance_id, original_backend_instance);
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
    EXPECT_EQ(io->spawn_calls, 1u);
    return;
  }

  if (pause_cache_revocation)
  {
    auto pause = BaseControlRequest(4);
    BindTestRequestToConfiguredBackend(pause, system);
    pause.operation = ControlRequest::OP_PREPARE_RESET_PAUSE;
    pause.expected_binding_revision = 1;
    pause.episode_generation = 2;
    pause.reset_epoch = 3;
    pause.runtime_generation = 4;
    pause.lifecycle_sequence = 1;
    pause.primary_state = ControlRequest::PRIMARY_ACTIVE;
    pause.barrier_state = ControlRequest::BARRIER_NON_READY;
    SetStamp(pause.lifecycle_header_stamp, 200'000'000);
    pause.lifecycle_frame_id = "b2_training_arena";
    SetStamp(pause.barrier_stamp, 90);
    pause.final_publisher_instance_id = 11;
    pause.pause_fence_final_publish_sequence = 5;
    pause.pause_enter_budget_ms = 100;
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, pause).result,
              ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 15, 350'000'000);
    const auto terminal_pause = BackendSystemTestPeer::Cached(system, 4);
    ASSERT_EQ(terminal_pause.result, ControlResponse::RESULT_REJECTED);
    ASSERT_EQ(terminal_pause.reason_code,
              ControlResponse::REASON_BARRIER_INVALID);
    ASSERT_EQ(terminal_pause.contact_capability_state,
              ControlResponse::CAPABILITY_VERIFIED);

    ecm.SetComponentData<gz::sim::components::PhysicsEnginePlugin>(
        BackendSystemTestPeer::WorldEntity(system), "missing-engine");
    BackendSystemTestPeer::RunProductionTick(system, ecm, 16, 360'000'000);
    ASSERT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    auto pause_after_fault = pause;
    pause_after_fault.request_sequence = 5;
    const auto rejected_after_fault = BackendSystemTestPeer::Receive(
        system, pause_after_fault);
    EXPECT_EQ(rejected_after_fault.result, ControlResponse::RESULT_REJECTED);
    EXPECT_EQ(rejected_after_fault.reason_code,
              ControlResponse::REASON_BARRIER_INVALID);
    EXPECT_NE(rejected_after_fault.contact_capability_state,
              ControlResponse::CAPABILITY_VERIFIED);
    const auto replay = BackendSystemTestPeer::Receive(system, pause);
    EXPECT_EQ(replay.result, terminal_pause.result);
    EXPECT_EQ(replay.reason_code, terminal_pause.reason_code);
    EXPECT_NE(replay.contact_capability_state,
              ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_TRUE(replay.proof_session_id.empty());
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_EQ(io->spawn_calls, 1u);
    return;
  }

  if (inhibit_cache_revocation)
  {
    auto inhibit = BaseControlRequest(4);
    BindTestRequestToConfiguredBackend(inhibit, system);
    inhibit.operation = ControlRequest::OP_INHIBIT;
    inhibit.expected_binding_revision = 1;
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, inhibit).result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 15, 350'000'000);
    const auto applied = BackendSystemTestPeer::Cached(system, 4);
    ASSERT_EQ(applied.result, ControlResponse::RESULT_APPLIED);
    ASSERT_EQ(applied.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
    ecm.SetComponentData<gz::sim::components::PhysicsEnginePlugin>(
        BackendSystemTestPeer::WorldEntity(system), "missing-engine");
    BackendSystemTestPeer::RunProductionTick(system, ecm, 16, 360'000'000);
    ASSERT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    const auto replay = BackendSystemTestPeer::Receive(system, inhibit);
    EXPECT_EQ(replay.result, ControlResponse::RESULT_APPLIED) << replay.reason_code;
    EXPECT_EQ(replay.applied_binding_revision, applied.applied_binding_revision);
    EXPECT_EQ(replay.applied_physics_iteration, applied.applied_physics_iteration);
    EXPECT_NE(replay.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_TRUE(replay.proof_session_id.empty());
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_EQ(io->spawn_calls, 1u);
    const auto stale_query = BackendSystemTestPeer::Receive(system, query);
    EXPECT_NE(stale_query.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_TRUE(stale_query.proof_session_id.empty());
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
    auto next = inhibit;
    next.request_sequence = 5;
    next.expected_binding_revision = 2;
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, next).result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 17, 370'000'000);
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, next).result, ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 3u);
    auto pending = BaseControlRequest(6);
    BindTestRequestToConfiguredBackend(pending, system);
    pending.operation = ControlRequest::OP_BIND_PENDING_STEP;
    pending.expected_binding_revision = 3;
    pending.pending_step_index = 1;
    pending.pending_source_sequence = 1;
    pending.pending_transition_id = "policy-uuid-after-revocation";
    SetStamp(pending.action_barrier_stamp, 380'000'000);
    auto attempt = BackendSystemTestPeer::Receive(system, pending);
    if (attempt.result == ControlResponse::RESULT_QUEUED)
    {
      BackendSystemTestPeer::RunProductionTick(system, ecm, 18, 380'000'000);
      attempt = BackendSystemTestPeer::Receive(system, pending);
    }
    EXPECT_NE(attempt.result, ControlResponse::RESULT_APPLIED);
    EXPECT_TRUE(std::all_of(attempt.pending_admission_token.begin(),
                            attempt.pending_admission_token.end(), [](auto value) { return value == 0; }));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    auto foreign = inhibit;
    foreign.session_id = "foreign";
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, foreign).reason_code,
              ControlResponse::REASON_IDENTITY_MISMATCH);
    auto conflict = inhibit;
    conflict.expected_binding_revision = 99;
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, conflict).reason_code,
              ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    return;
  }

  if (query_revocation_case != 0)
  {
    const auto verified = BackendSystemTestPeer::Receive(system, query);
    ASSERT_EQ(verified.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, query), verified);
    const auto original_start = BackendSystemTestPeer::Receive(system, start);
    if (query_revocation_case == 2)
      ecm.SetComponentData<gz::sim::components::PhysicsEnginePlugin>(
          BackendSystemTestPeer::WorldEntity(system), "missing-engine");
    BackendSystemTestPeer::RunProductionTick(
        system, ecm, 15, query_revocation_case == 1 ? 339'000'000 : 350'000'000);
    ASSERT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    const auto no_proof = [](const ControlResponse &response) {
      EXPECT_NE(response.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
      EXPECT_EQ(response.proof_backend_instance_id, 0u);
      EXPECT_TRUE(response.proof_session_id.empty());
      EXPECT_TRUE(response.proof_config_hash.empty());
      EXPECT_TRUE(response.proof_asset_manifest_sha256.empty());
      EXPECT_EQ(response.contact_sample_count, 0u);
      EXPECT_EQ(response.covered_empty_sample_count, 0u);
      EXPECT_EQ(response.probe_model_entity_id, 0u);
    };
    no_proof(BackendSystemTestPeer::Receive(system, query));
    query.request_sequence = 4;
    const auto submitted = BackendSystemTestPeer::Receive(system, query);
    if (submitted.result == ControlResponse::RESULT_QUEUED)
      BackendSystemTestPeer::RunProductionTick(system, ecm, 16, 360'000'000);
    no_proof(BackendSystemTestPeer::Receive(system, query));
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, start), original_start);
    EXPECT_EQ(io->spawn_calls, 1u);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    return;
  }

  for (std::uint64_t iteration = 15; iteration <= 16; ++iteration)
    BackendSystemTestPeer::RunProductionTick(
        system, ecm, iteration, 340'000'000 +
            static_cast<std::int64_t>(iteration - 14) * 10'000'000);
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "before reset";

  auto reset = ResetContextRequest();
  BindTestRequestToConfiguredBackend(reset, system);
  reset.request_sequence = 4;
  reset.expected_binding_revision = 1;
  reset.next_safe_stop_sequence = 1;
  reset.episode_generation = 3;
  reset.reset_epoch = 4;
  reset.runtime_generation = 4;
  reset.lifecycle_sequence = 2;
  SetStamp(reset.lifecycle_header_stamp, 370'000'000);
  SetStamp(reset.barrier_stamp, 360'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, reset).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 17, 380'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 4).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  if (missing_measurement_on_apply)
    BackendSystemTestPeer::RemoveBaseLinkVelocityComponents(ecm);
  BackendSystemTestPeer::EarlyReceipt(
      system, SafeStopReceipt(1, 1, 3, 4, 361'000'000));
  BackendSystemTestPeer::RunProductionTick(system, ecm, 18, 390'000'000);
  EXPECT_GT(io->actuator_calls, 0u);
  const auto selected_application =
      BackendSystemTestPeer::ApplicationHistory(system);
  ASSERT_EQ(selected_application.size(), missing_measurement_on_apply ? 0u : 1u);
  if (!missing_measurement_on_apply)
  {
    EXPECT_EQ(selected_application.front().publisher_instance_id, 11u);
    EXPECT_EQ(selected_application.front().publish_sequence, 1u);
    EXPECT_TRUE(selected_application.front().receipt_valid);
    EXPECT_FALSE(selected_application.front().local_zero_override);
  }
  EXPECT_EQ(io->ground_truth_calls, missing_measurement_on_apply ? 17u : 18u);
  EXPECT_EQ(io->backend_state_calls, 18u);
  EXPECT_EQ(BackendSystemTestPeer::MeasurementHealthy(system),
            !missing_measurement_on_apply);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  if (contact_gap_after_application)
    BackendSystemTestPeer::RemoveOneRegisteredContactComponent(system, ecm);
  if (reset_between_application_and_confirmation)
  {
    auto next_reset = ResetContextRequest();
    BindTestRequestToConfiguredBackend(next_reset, system);
    next_reset.request_sequence = 5;
    next_reset.expected_binding_revision = 2;
    next_reset.next_safe_stop_sequence = 2;
    next_reset.episode_generation = 4;
    next_reset.reset_epoch = 5;
    next_reset.lifecycle_sequence = 3;
    SetStamp(next_reset.lifecycle_header_stamp, 400'000'000);
    SetStamp(next_reset.barrier_stamp, 395'000'000);
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, next_reset).result,
              ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 19, 400'000'000);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 5).result,
              ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 3u);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
    BackendSystemTestPeer::EarlyReceipt(
        system, SafeStopReceipt(2, 2, 3, 4, 410'000'000));
    BackendSystemTestPeer::RunProductionTick(system, ecm, 20, 420'000'000);
  }
  else
  {
    BackendSystemTestPeer::RunProductionTick(system, ecm, 19, 400'000'000);
    BackendSystemTestPeer::EarlyReceipt(
        system, SafeStopReceipt(2, 2, 3, 4, 410'000'000));
    BackendSystemTestPeer::RunProductionTick(system, ecm, 20, 420'000'000);
  }

  auto confirm = Observation0Request(
      reset_between_application_and_confirmation ? 6 : 5);
  BindTestRequestToConfiguredBackend(confirm, system);
  confirm.expected_binding_revision =
      reset_between_application_and_confirmation ? 3 : 2;
  confirm.episode_generation = 3;
  confirm.reset_epoch = mismatch_confirmation_context ? 5 : 4;
  confirm.runtime_generation = 4;
  confirm.lifecycle_sequence = 2;
  SetStamp(confirm.lifecycle_header_stamp, lifecycle_heartbeat ? 420'000'000 : 370'000'000);
  SetStamp(confirm.barrier_stamp, 360'000'000);
  SetStamp(confirm.observation0_cutoff, 400'000'000);
  confirm.selected_zero_final_publish_sequence = 1;
  confirm.adjacent_boundary_final_publish_sequence = 2;
  const auto confirm_queued = BackendSystemTestPeer::Receive(system, confirm);
  ASSERT_EQ(confirm_queued.result,
            ControlResponse::RESULT_QUEUED);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
  if (inhibit_before_confirmation_apply)
  {
    auto inhibit = BaseControlRequest(6);
    inhibit.operation = ControlRequest::OP_INHIBIT;
    BindTestRequestToConfiguredBackend(inhibit, system);
    const auto inhibit_queued = BackendSystemTestPeer::Receive(system, inhibit);
    ASSERT_EQ(inhibit_queued.result, ControlResponse::RESULT_QUEUED);
  }
  BackendSystemTestPeer::RunProductionTick(system, ecm, 21, 430'000'000);
  const auto confirm_sequence =
      reset_between_application_and_confirmation ? 6u : 5u;
  const auto applied = BackendSystemTestPeer::Cached(system, confirm_sequence);
  if (inhibit_before_confirmation_apply)
  {
    EXPECT_EQ(applied.result, ControlResponse::RESULT_REJECTED);
    EXPECT_EQ(applied.reason_code, ControlResponse::REASON_CANCELLED);
    EXPECT_EQ(BackendSystemTestPeer::Cached(system, 6).result,
              ControlResponse::RESULT_APPLIED);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 3u);
    return;
  }
  const bool reject_confirmation = mismatch_confirmation_context ||
      missing_measurement_on_apply || reset_between_application_and_confirmation ||
      contact_gap_after_application;
  EXPECT_EQ(applied.result, reject_confirmation ?
      ControlResponse::RESULT_REJECTED : ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(applied.reason_code, reject_confirmation ?
      ControlResponse::REASON_OBSERVATION0_PROOF_MISMATCH :
      ControlResponse::REASON_NONE);
  EXPECT_EQ(applied.applied_binding_revision,
      reject_confirmation ? 0u : 3u);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system),
      reset_between_application_and_confirmation ? 3u :
      reject_confirmation ? 2u : 3u);
  EXPECT_EQ(BackendSystemTestPeer::ObservationAuthorized(system),
      !reject_confirmation);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  const auto final_applications =
      BackendSystemTestPeer::ApplicationHistory(system);
  ASSERT_EQ(final_applications.size(), missing_measurement_on_apply ? 0u :
      (reset_between_application_and_confirmation || contact_gap_after_application) ?
          1u : 2u);
  if (!missing_measurement_on_apply)
  {
    EXPECT_EQ(final_applications[0].publish_sequence, 1u);
    if (!reset_between_application_and_confirmation &&
        !contact_gap_after_application)
      EXPECT_EQ(final_applications[1].publish_sequence, 2u);
  }

  if (positive_policy_admission && !reject_confirmation)
  {
    auto pending = BaseControlRequest(6);
    pending.operation = ControlRequest::OP_BIND_PENDING_STEP;
    pending.expected_binding_revision = 3;
    pending.pending_step_index = 1;
    pending.pending_source_sequence = 1;
    pending.pending_transition_id = "policy-uuid-first";
    SetStamp(pending.action_barrier_stamp, 450'000'000);
    BindTestRequestToConfiguredBackend(pending, system);
    const auto pending_queued = BackendSystemTestPeer::Receive(system, pending);
    ASSERT_EQ(pending_queued.result, ControlResponse::RESULT_QUEUED)
        << "reason=" << pending_queued.reason_code
        << " revision=" << pending_queued.binding_revision;
    BackendSystemTestPeer::RunProductionTick(system, ecm, 22, 440'000'000);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 6).result,
              ControlResponse::RESULT_APPLIED);

    const auto admission_ack = BackendSystemTestPeer::Receive(system, pending);
    if (admission_case != 0)
    {
      EXPECT_TRUE(std::all_of(pending_queued.pending_admission_token.begin(),
          pending_queued.pending_admission_token.end(), [](auto v) { return v == 0; }));
      EXPECT_TRUE(std::any_of(admission_ack.pending_admission_token.begin(),
          admission_ack.pending_admission_token.end(), [](auto v) { return v != 0; }));
      EXPECT_EQ(BackendSystemTestPeer::Receive(system, pending).pending_admission_token,
                admission_ack.pending_admission_token);
    }
    SafetyInput safety;
    safety.admission_token = admission_ack.pending_admission_token;
    safety.header.frame_id = "base_link";
    SetStamp(safety.header.stamp, 460'000'000);
    safety.schema_version = SafetyInput::SCHEMA_VERSION;
    safety.session_id = "native-reset-chain";
    safety.config_hash = std::string(64, 'a');
    safety.ingress_instance_id = 7;
    safety.sample_sequence = 1;
    safety.episode_generation = 3;
    safety.reset_epoch = 4;
    safety.runtime_generation = 4;
    safety.odometry_status = SafetyInput::ODOM_VALID;
    safety.measured_twist = {0.0, 0.0, 0.0};
    safety.admission_state = SafetyInput::ADMISSION_POLICY_OPEN;
    SetStamp(safety.observation0_cutoff, 400'000'000);
    safety.observation0_final_publisher_instance_id = 11;
    safety.observation0_final_publish_sequence = 1;
    if (admission_case == 3) SetStamp(safety.header.stamp, 430'000'000);
    if (admission_case != 1) BackendSystemTestPeer::ReceiveSafetyInput(system, safety);

    Receipt policy;
    policy.header.frame_id = "base_link";
    SetStamp(policy.header.stamp, 460'000'000);
    policy.episode_generation = 3;
    policy.reset_epoch = 4;
    policy.runtime_generation = 4;
    policy.step_index = 1;
    policy.transition_id = "policy-uuid-first";
    policy.source = Receipt::SOURCE_POLICY;
    policy.sequence = 1;
    policy.source_instance_id = 22;
    policy.final_publisher_instance_id = 11;
    policy.final_publish_sequence = 3;
    policy.final_command.linear.x = 0.12;
    BackendSystemTestPeer::EarlyReceipt(system, policy);
    BackendSystemTestPeer::RunProductionTick(system, ecm, 23, 470'000'000);
    if (admission_case == 1 || admission_case == 3)
    {
      EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 2u);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), 2u);
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      if (admission_case == 3)
      {
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'040'000'001);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 24, 480'000'000);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), 2u);
        return;
      }
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'010'000'000);
      BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 24, 480'000'000);
    }
    EXPECT_TRUE(BackendSystemTestPeer::AdmissionCandidate(system))
        << "faults=" << BackendSystemTestPeer::FaultFlags(system)
        << " policy=" << BackendSystemTestPeer::PolicyOpen(system)
        << " capability=" << BackendSystemTestPeer::CapabilityVerified(system);
    EXPECT_TRUE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_TRUE(BackendSystemTestPeer::MeasurementHealthy(system));
    EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system));
    const auto admitted_applications =
        BackendSystemTestPeer::ApplicationHistory(system);
    ASSERT_EQ(admitted_applications.size(), 3u);
    EXPECT_EQ(admitted_applications.back().publish_sequence, 3u);
    EXPECT_TRUE(admitted_applications.back().receipt_valid);
    EXPECT_FALSE(admitted_applications.back().local_zero_override);
    ASSERT_FALSE(io->applied_commands.empty());
    EXPECT_NEAR(io->applied_commands.back().linear[0], 0.12, 1.0e-9);

    if (policy_velocity_hold)
    {
      const auto command_count = io->applied_commands.size();
      const auto application_count = BackendSystemTestPeer::ApplicationHistory(system).size();
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'020'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 24, 480'000'000);
      EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_EQ(io->applied_commands.size(), command_count + 1u);
      EXPECT_NEAR(io->applied_commands.back().linear[0], 0.12, 1.0e-9);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), application_count)
          << "holding a command must not fabricate another receipt application";

      BackendSystemTestPeer::SetSteadyClockNow(system, 2'030'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 25, 490'000'000);
      EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_EQ(io->applied_commands.size(), command_count + 2u);
      EXPECT_NEAR(io->applied_commands.back().linear[0], 0.12, 1.0e-9);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), application_count);

      safety.sample_sequence = 2;
      safety.admission_state = SafetyInput::ADMISSION_INHIBITED;
      SetStamp(safety.header.stamp, 500'000'000);
      BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'040'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 26, 500'000'000);
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_EQ(io->applied_commands.size(), command_count + 3u);
      EXPECT_DOUBLE_EQ(io->applied_commands.back().linear[0], 0.0);
      EXPECT_DOUBLE_EQ(io->applied_commands.back().linear[1], 0.0);
      EXPECT_DOUBLE_EQ(io->applied_commands.back().angular[2], 0.0);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'050'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 27, 510'000'000);
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_EQ(io->applied_commands.size(), command_count + 4u);
      EXPECT_DOUBLE_EQ(io->applied_commands.back().linear[0], 0.0);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), application_count);
      return;
    }

    if (closing_case != 0)
    {
      const int path = (closing_case - 1) / 3;
      const int token_state = (closing_case - 1) % 3;
      ASSERT_TRUE(BackendSystemTestPeer::InjectCurrentTokenState(system, token_state));
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'010'000'000);
      if (path == 0)
      {
        // Payload receipt không có token: chỉ thay trạng thái token của gate.
        BackendSystemTestPeer::EarlyReceipt(system, SafeStopReceipt(4, 3, 3, 4, 480'000'000));
      }
      else if (path == 1 || path == 2)
      {
        safety.sample_sequence = 2;
        safety.admission_state = path == 1 ? SafetyInput::ADMISSION_INHIBITED : SafetyInput::ADMISSION_ZERO_ONLY;
        if (token_state == 0) safety.admission_token.fill(0);
        else if (token_state == 1) safety.admission_token.fill(255);
        // state 2 giữ token gốc đã thu hồi, không tạo token giả thay thế.
        SetStamp(safety.header.stamp, 480'000'000);
        BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
      }
      else
      {
        auto inhibit = BaseControlRequest(7);
        BindTestRequestToConfiguredBackend(inhibit, system);
        inhibit.operation = ControlRequest::OP_INHIBIT;
        ASSERT_EQ(BackendSystemTestPeer::Receive(system, inhibit).result, ControlResponse::RESULT_QUEUED);
      }
      BackendSystemTestPeer::RunProductionTick(system, ecm, 24, 490'000'000);
      ASSERT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_FALSE(io->applied_commands.empty());
      EXPECT_EQ(io->applied_commands.back().linear, (std::array<double, 3>{0, 0, 0}));
      EXPECT_EQ(io->applied_commands.back().angular, (std::array<double, 3>{0, 0, 0}));
      if (path == 3)
        EXPECT_EQ(BackendSystemTestPeer::Cached(system, 7).result, ControlResponse::RESULT_APPLIED);
      const auto applied_count = BackendSystemTestPeer::ApplicationHistory(system).size();
      safety.sample_sequence = 3;
      safety.admission_state = SafetyInput::ADMISSION_POLICY_OPEN;
      safety.admission_token = admission_ack.pending_admission_token;
      SetStamp(safety.header.stamp, 500'000'000);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'020'000'000);
      BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
      auto late = policy;
      late.final_publish_sequence = path == 0 ? 5 : 4;
      SetStamp(late.header.stamp, 500'000'000);
      BackendSystemTestPeer::EarlyReceipt(system, late);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 25, 510'000'000);
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applied_count);
      EXPECT_EQ(io->applied_commands.back().linear, (std::array<double, 3>{0, 0, 0}));
      return;
    }

    if (pause_case != 0)
    {
      auto pause_io = std::make_shared<NativePauseIo>();
      BackendSystemTestPeer::InjectPauseTransport(system, pause_io);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'010'000'000);
      safety.sample_sequence = 2;
      safety.admission_state = SafetyInput::ADMISSION_INHIBITED;
      safety.admission_token.fill(0);
      SetStamp(safety.header.stamp, 480'000'000);
      BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
      const auto w0 = SafeStopReceipt(4, 3, 3, 4, 480'000'000);
      BackendSystemTestPeer::EarlyReceipt(system, w0);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 24, 490'000'000);
      ASSERT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
      ASSERT_EQ(BackendSystemTestPeer::ApplicationHistory(system).back().publish_sequence, 4u);

      auto l1 = ResetContextRequest();
      BindTestRequestToConfiguredBackend(l1, system);
      l1.request_sequence = 7; l1.expected_binding_revision = 4;
      l1.episode_generation = 4; l1.reset_epoch = 5; l1.runtime_generation = 4;
      l1.lifecycle_sequence = 3; l1.barrier_state = ControlRequest::BARRIER_NON_READY;
      l1.next_safe_stop_sequence = 4;
      SetStamp(l1.lifecycle_header_stamp, 500'000'000);
      SetStamp(l1.barrier_stamp, 495'000'000);
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, l1).result, ControlResponse::RESULT_QUEUED);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'020'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 25, 510'000'000);
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, l1).result, ControlResponse::RESULT_APPLIED);
      const auto w1 = SafeStopReceipt(5, 4, 4, 5, 520'000'000);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'030'000'000);
      BackendSystemTestPeer::EarlyReceipt(system, w1);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 26, 530'000'000);
      ASSERT_EQ(BackendSystemTestPeer::ApplicationHistory(system).back().publish_sequence, 5u);
      const auto applications_before_pause = BackendSystemTestPeer::ApplicationHistory(system).size();
      const auto accepted_ns = BackendSystemTestPeer::LastGateReceiptNs(system);

      auto pause = BaseControlRequest(8);
      BindTestRequestToConfiguredBackend(pause, system);
      pause.operation = ControlRequest::OP_PREPARE_RESET_PAUSE;
      pause.expected_binding_revision = 5;
      pause.episode_generation = l1.episode_generation; pause.reset_epoch = l1.reset_epoch;
      pause.runtime_generation = l1.runtime_generation; pause.lifecycle_sequence = l1.lifecycle_sequence;
      pause.primary_state = l1.primary_state; pause.barrier_state = l1.barrier_state;
      pause.lifecycle_header_stamp = l1.lifecycle_header_stamp;
      pause.lifecycle_frame_id = l1.lifecycle_frame_id; pause.barrier_stamp = l1.barrier_stamp;
      pause.final_publisher_instance_id = 11;
      pause.pause_fence_final_publish_sequence = 5; pause.pause_enter_budget_ms = 100;
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_QUEUED);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'040'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, pause_case == 6 ? 26 : 27,
          pause_case == 6 ? 530'000'000 : 540'000'000, pause_case == 6);
      if (pause_case == 6)
      {
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_REJECTED);
        EXPECT_EQ(pause_io->dispatches, 0u);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        return;
      }
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_QUEUED);
      ASSERT_EQ(pause_io->dispatches, 0u);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'050'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, pause_case == 5 ? 27 : 28,
          pause_case == 5 ? 540'000'000 : 550'000'000, pause_case == 5);
      if (pause_case == 5)
      {
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_REJECTED);
        EXPECT_EQ(pause_io->dispatches, 0u);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system),
                  BackendState::FAULT_CONTEXT)
            << BackendSystemTestPeer::FaultReason(system);
        Receipt late_policy;
        late_policy.source = Receipt::SOURCE_POLICY;
        late_policy.final_publisher_instance_id = 11;
        late_policy.final_publish_sequence = 6;
        late_policy.source_instance_id = 22;
        late_policy.sequence = 2;
        late_policy.step_index = 2;
        late_policy.transition_id = "late-after-unexpected-pause";
        SetStamp(late_policy.header.stamp, 560'000'000);
        BackendSystemTestPeer::EarlyReceipt(system, late_policy);
        EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u)
            << "receipt rejected by already-invalidated gate must not be reclassified as queue fault";
        EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system),
                  BackendState::FAULT_CONTEXT)
            << BackendSystemTestPeer::FaultReason(system);
        return;
      }
      ASSERT_EQ(pause_io->dispatches, 1u);
      ASSERT_TRUE(pause_io->completion);
      EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_QUEUED);
      if (pause_case == 10)
      {
        for (int n = 0; n < 9; ++n)
        {
          EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u);
          pause_io->completion(true, 2'051'000'000);
        }
        EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), BackendState::FAULT_QUEUE);
        return;
      }
      if (pause_case == 8)
      {
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'060'000'000);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
        ASSERT_TRUE(BackendSystemTestPeer::PauseHeld(system));
        const auto applications_at_pause = BackendSystemTestPeer::ApplicationHistory(system).size();
        ASSERT_FALSE(io->statuses.empty());
        const auto statuses_at_pause = io->statuses.size();
        const auto status_at_pause = io->statuses.back();
        BackendSystemTestPeer::SetSteadyClockNow(system, 3'051'000'001);
        // Mô phỏng world đã pause: chỉ wall watchdog chạy, không có Physics update.
        BackendSystemTestPeer::ExpireOrCompleteResetPause(system);
        const auto expired = BackendSystemTestPeer::Receive(system, pause);
        EXPECT_EQ(expired.result, ControlResponse::RESULT_REJECTED);
        EXPECT_EQ(expired.reason_code, ControlResponse::REASON_CONTROL_EXPIRED);
        EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
        EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
        ASSERT_GT(io->statuses.size(), statuses_at_pause);
        const auto fault_status = io->statuses.back();
        EXPECT_GT(fault_status.status_sequence, status_at_pause.status_sequence);
        EXPECT_EQ(fault_status.physics_iteration, status_at_pause.physics_iteration);
        EXPECT_TRUE(fault_status.paused);
        EXPECT_NE(fault_status.fault_flags, 0u);
        EXPECT_TRUE(fault_status.local_zero_override);
        EXPECT_TRUE(fault_status.actuator_inhibited);
        EXPECT_FALSE(fault_status.applied_receipt_valid);
        EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applications_at_pause);
        pause_io->completion(true, 3'060'000'000);
        BackendSystemTestPeer::SetSteadyClockNow(system, 3'070'000'000);
        BackendSystemTestPeer::ExpireOrCompleteResetPause(system);
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause), expired);
        EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applications_at_pause);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        return;
      }
      if (pause_case == 7)
      {
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'130'000'001);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 29, 560'000'000);
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_REJECTED);
        EXPECT_EQ(pause_io->dispatches, 1u);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        return;
      }
      if (pause_case == 1) pause_io->completion(true, 2'055'000'000);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'060'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
      if (pause_case == 2)
      {
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause).result, ControlResponse::RESULT_QUEUED);
        pause_io->completion(true, 2'070'000'000);
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'080'000'000);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
      }
      if (pause_case == 3 || pause_case == 4 || pause_case == 9)
      {
        if (pause_case == 4) pause_io->completion(true, 3'051'000'000);
        if (pause_case == 9) pause_io->completion(false, 2'055'000'000);
        BackendSystemTestPeer::SetSteadyClockNow(system, 3'052'000'000);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
        const auto failed = BackendSystemTestPeer::Receive(system, pause);
        EXPECT_EQ(failed.result, ControlResponse::RESULT_REJECTED);
        EXPECT_EQ(failed.reason_code, ControlResponse::REASON_CONTROL_EXPIRED);
        pause_io->completion(true, 3'060'000'000);
        BackendSystemTestPeer::SetSteadyClockNow(system, 3'070'000'000);
        BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
        EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause), failed);
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applications_before_pause);
        return;
      }
      const auto applied_pause = BackendSystemTestPeer::Receive(system, pause);
      ASSERT_EQ(applied_pause.result, ControlResponse::RESULT_APPLIED);
      EXPECT_EQ(BackendSystemTestPeer::Receive(system, pause), applied_pause);
      EXPECT_EQ(pause_io->dispatches, 1u);
      EXPECT_TRUE(BackendSystemTestPeer::PauseHeld(system));
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'330'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 28, 550'000'000, true);
      EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u);
      EXPECT_EQ(BackendSystemTestPeer::LastGateReceiptNs(system), accepted_ns);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applications_before_pause);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'340'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 29, 560'000'000);
      BackendSystemTestPeer::EarlyReceipt(system, w1);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'350'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 30, 570'000'000);
      EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 5u);
      EXPECT_EQ(BackendSystemTestPeer::LastGateReceiptNs(system), accepted_ns);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).size(), applications_before_pause);
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

      auto l2 = l1;
      l2.request_sequence = 9; l2.expected_binding_revision = applied_pause.binding_revision;
      l2.runtime_generation = 5; l2.lifecycle_sequence = 4;
      l2.barrier_state = ControlRequest::BARRIER_READY;
      l2.next_safe_stop_sequence = 5;
      SetStamp(l2.lifecycle_header_stamp, 580'000'000);
      SetStamp(l2.barrier_stamp, 575'000'000);
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, l2).result, ControlResponse::RESULT_QUEUED);
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'360'000'000);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 31, 590'000'000);
      ASSERT_EQ(BackendSystemTestPeer::Receive(system, l2).result, ControlResponse::RESULT_APPLIED);
      EXPECT_FALSE(BackendSystemTestPeer::PauseHeld(system));
      auto new_anchor = SafeStopReceipt(6, 5, 4, 5, 600'000'000);
      new_anchor.runtime_generation = 5;
      BackendSystemTestPeer::SetSteadyClockNow(system, 2'370'000'000);
      BackendSystemTestPeer::EarlyReceipt(system, new_anchor);
      BackendSystemTestPeer::RunProductionTick(system, ecm, 32, 610'000'000);
      EXPECT_EQ(BackendSystemTestPeer::ApplicationHistory(system).back().publish_sequence, 6u);
      EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u);
      return;
    }

    if (safety_freshness_case != 0)
    {
      const auto enqueue_current_policy = [&](
          std::int64_t stamp_ns, std::uint64_t sequence,
          std::uint64_t publish_sequence) {
        Receipt next_policy;
        next_policy.header.frame_id = "base_link";
        SetStamp(next_policy.header.stamp, stamp_ns);
        next_policy.episode_generation = 3;
        next_policy.reset_epoch = 4;
        next_policy.runtime_generation = 4;
        next_policy.step_index = 1;
        next_policy.transition_id = "policy-uuid-first";
        next_policy.source = Receipt::SOURCE_POLICY;
        next_policy.sequence = sequence;
        next_policy.source_instance_id = 22;
        next_policy.final_publisher_instance_id = 11;
        next_policy.final_publish_sequence = publish_sequence;
        next_policy.final_command.linear.x = 0.12;
        BackendSystemTestPeer::EarlyReceipt(system, next_policy);
      };
      if (safety_freshness_case == 1)
      {
        enqueue_current_policy(710'000'001, 1, 4);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 24, 710'000'001);
      }
      else if (safety_freshness_case == 2)
      {
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'090'000'000);
        enqueue_current_policy(520'000'000, 1, 4);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 24, 520'000'000);
        EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system))
            << "after fresh steady tick: "
            << BackendSystemTestPeer::ReceiptGateFaultReason(system) << " "
            << BackendSystemTestPeer::RetainedSafetyClockFacts(
                system, 520'000'000, 2'090'000'000);
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'180'000'000);
        enqueue_current_policy(550'000'000, 1, 5);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 25, 550'000'000);
        EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system))
            << "before steady expiry";
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'251'000'000);
        enqueue_current_policy(580'000'000, 1, 6);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 26, 580'000'000);
      }
      else if (safety_freshness_case == 3)
      {
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'090'000'000);
        enqueue_current_policy(520'000'000, 1, 4);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 24, 520'000'000);
        EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system))
            << "after fresh boundary prelude: "
            << BackendSystemTestPeer::ReceiptGateFaultReason(system);
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'180'000'000);
        enqueue_current_policy(610'000'000, 1, 5);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 25, 610'000'000);
        EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system))
            << "before exact boundary";
        BackendSystemTestPeer::SetSteadyClockNow(system, 2'250'000'000);
        enqueue_current_policy(710'000'000, 1, 6);
        BackendSystemTestPeer::RunProductionTick(
            system, ecm, 26, 710'000'000);
      }
      EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u)
          << "receipt enqueue failed before update";

      if (safety_freshness_case == 3)
      {
        EXPECT_TRUE(BackendSystemTestPeer::PolicyOpen(system));
        EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u)
            << "fault flags at exact 250 ms boundary";
        ASSERT_FALSE(io->applied_commands.empty());
        EXPECT_NEAR(io->applied_commands.back().linear[0], 0.12, 1.0e-9);
      }
      else
      {
        EXPECT_FALSE(BackendSystemTestPeer::AdmissionCandidate(system));
        EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
        EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
        ASSERT_FALSE(io->applied_commands.empty());
        EXPECT_DOUBLE_EQ(io->applied_commands.back().linear[0], 0.0);
        EXPECT_DOUBLE_EQ(io->applied_commands.back().linear[1], 0.0);
      }
    }
  }
}

TEST(BackendSystemControlReceiver, NativeResetObservation0ChainUsesProductionFacts)
{
  RunNativeResetObservation0Chain(false, false);
}

TEST(BackendSystemControlReceiver,
     PolicyReceiptTraversesReceiverObservationProofAndActuatorSeam)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true);
}

TEST(BackendSystemControlReceiver,
     PolicyVelocityCommandPersistsAcrossPhysicsTicksAndStopsOnInhibit)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true,
      0, 0, 0, 0, 0, false, false, false, true);
}

TEST(BackendSystemControlReceiver,
     RetainedSafetyInputRosAgeExpiryClosesPolicyAtActuator)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 1);
}

TEST(BackendSystemControlReceiver,
     RetainedSafetyInputSteadyAgeExpiryClosesPolicyAtActuator)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 2);
}

TEST(BackendSystemControlReceiver,
     RetainedSafetyInputExactAgeBoundaryRemainsAdmissible)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 3);
}

TEST(BackendSystemControlReceiver,
     NativeResetObservation0ChainRejectsConfirmationContextMismatch)
{
  RunNativeResetObservation0Chain(true, false);
}

TEST(BackendSystemControlReceiver,
     NativeResetObservation0ChainRejectsReceiptWithoutMeasurementApplication)
{
  RunNativeResetObservation0Chain(false, true);
}

TEST(BackendSystemControlReceiver,
     NativeResetObservation0ChainRejectsAfterNewResetContext)
{
  RunNativeResetObservation0Chain(false, false, true);
}

TEST(BackendSystemControlReceiver,
     NativeResetObservation0ChainInhibitCancelsQueuedConfirmation)
{
  RunNativeResetObservation0Chain(false, false, false, true);
}

TEST(BackendSystemControlReceiver,
     NativeResetObservation0ChainRejectsContactCoverageGap)
{
  RunNativeResetObservation0Chain(false, false, false, false, true);
}

TEST(BackendInvariants, ResetContextMustAdvanceWithoutRewindingIdentity)
{
  EXPECT_TRUE(IsForwardResetContext(5, 6, 100, 101, 2, 3, 4, 4, 7, 7, 9, 9));
  EXPECT_FALSE(IsForwardResetContext(5, 5, 100, 101, 2, 3, 4, 4, 7, 7, 9, 9));
  EXPECT_FALSE(IsForwardResetContext(5, 6, 100, 100, 2, 3, 4, 4, 7, 7, 9, 9));
  EXPECT_FALSE(IsForwardResetContext(5, 6, 100, 101, 2, 1, 4, 5, 7, 7, 9, 9));
  EXPECT_FALSE(IsForwardResetContext(5, 6, 100, 101, 2, 3, 4, 4, 7, 7, 9, 10));
}

TEST(BackendSystemControlReceiver, ResetContextKeepsPublicationWatermark)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));

  ReceiptFacts first_anchor;
  first_anchor.session_id = "test-session";
  first_anchor.config_hash = std::string(64, 'a');
  first_anchor.key = {11, 1};
  first_anchor.episode_generation = 2;
  first_anchor.reset_epoch = 3;
  first_anchor.runtime_generation = 4;
  first_anchor.source = Receipt::SOURCE_SAFE_STOP;
  first_anchor.sequence = 1;
  first_anchor.source_instance_id = 33;
  first_anchor.stamp_ns = 101;
  first_anchor.frame_id = "base_link";
  EXPECT_EQ(BackendSystemTestPeer::ConsumeGateReceipt(
      system, first_anchor, 110, 10).disposition,
      GateDisposition::Anchored);
  ASSERT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);

  const auto request = ResetContextRequest();
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, request).result,
            ControlResponse::RESULT_QUEUED);
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  const auto applied = BackendSystemTestPeer::Cached(system, 2);
  EXPECT_EQ(applied.result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(applied.applied_binding_revision, 2u);
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
  EXPECT_EQ(BackendSystemTestPeer::ExpectedSafeStopSequence(system), 2u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  auto old_context_receipt = first_anchor;
  old_context_receipt.key.publish_sequence = 2;
  old_context_receipt.sequence = 2;
  EXPECT_EQ(BackendSystemTestPeer::ConsumeGateReceipt(
      system, old_context_receipt, 130, 20).disposition,
      GateDisposition::Faulted);
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
}

TEST(BackendSystemControlReceiver,
     PendingPolicyReceiptMustBeStrictlyAfterItsActionBarrier)
{
  const auto run_receipt = [](std::int64_t receipt_stamp_ns) {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    EXPECT_TRUE(BindThroughProductionReceiver(system, ecm));

    ReceiptFacts anchor;
    anchor.session_id = "test-session";
    anchor.config_hash = std::string(64, 'a');
    anchor.key = {11, 1};
    anchor.episode_generation = 2;
    anchor.reset_epoch = 3;
    anchor.runtime_generation = 4;
    anchor.source = Receipt::SOURCE_SAFE_STOP;
    anchor.sequence = 1;
    anchor.source_instance_id = 33;
    anchor.stamp_ns = 91;
    anchor.frame_id = "base_link";
    const auto anchored = BackendSystemTestPeer::ConsumeGateReceipt(
        system, anchor, 100, 2'000'000'000);
    EXPECT_EQ(anchored.disposition, GateDisposition::Anchored);

    auto pending = BaseControlRequest(2);
    pending.operation = ControlRequest::OP_BIND_PENDING_STEP;
    pending.expected_binding_revision = 1;
    pending.pending_step_index = 1;
    pending.pending_source_sequence = 1;
    pending.pending_transition_id = "pending-policy";
    SetStamp(pending.action_barrier_stamp, 110);
    EXPECT_EQ(BackendSystemTestPeer::Receive(system, pending).result,
              ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::Tick(system, ecm, 100, 21, 2'000'000'000);
    const auto ack = BackendSystemTestPeer::Receive(system, pending);
    EXPECT_EQ(ack.result, ControlResponse::RESULT_APPLIED);
    // Fixture chỉ đo biên receipt: cấp admission hợp lệ từ ACK thật, cùng clock.
    EXPECT_TRUE(BackendSystemTestPeer::AdmitGateSample(
        system, ack.pending_admission_token, 101, 2'000'000'001));

    ReceiptFacts policy = anchor;
    policy.key.publish_sequence = 2;
    policy.step_index = 1;
    policy.transition_id = "pending-policy";
    policy.source = Receipt::SOURCE_POLICY;
    policy.sequence = 1;
    policy.source_instance_id = 22;
    policy.stamp_ns = receipt_stamp_ns;
    policy.twist[0] = 0.1;
    const auto result = BackendSystemTestPeer::ConsumeGateReceipt(
        system, policy, receipt_stamp_ns + 1, 2'000'000'100);
    return std::pair{result.disposition, BackendSystemTestPeer::GateWatermark(system)};
  };

  const auto before = run_receipt(109);
  EXPECT_EQ(before.first, GateDisposition::Rejected);
  EXPECT_EQ(before.second, 1u);
  const auto equal = run_receipt(110);
  EXPECT_EQ(equal.first, GateDisposition::Rejected);
  EXPECT_EQ(equal.second, 1u);
  const auto after = run_receipt(111);
  EXPECT_EQ(after.first, GateDisposition::Applied);
  EXPECT_EQ(after.second, 2u);
}

TEST(BackendSystemControlReceiver,
     PriorPolicyReceiptIsConsumedBeforeClosingAdmissionInput)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::SeedPolicyAdmissionGateForOrdering(system);
  AdmissionToken token{};
  token.fill(7);

  mecanum_nav_rl_interfaces::msg::FinalIssuedCommandReceipt receipt;
  SetStamp(receipt.header.stamp, 130);
  receipt.header.frame_id = "base_link";
  receipt.episode_generation = 2;
  receipt.reset_epoch = 3;
  receipt.runtime_generation = 4;
  receipt.step_index = 1;
  receipt.transition_id = "policy-step-1";
  receipt.source = receipt.SOURCE_POLICY;
  receipt.sequence = 1;
  receipt.source_instance_id = 22;
  receipt.final_publisher_instance_id = 11;
  receipt.final_publish_sequence = 2;
  receipt.final_command.linear.x = 0.05;
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'010);
  BackendSystemTestPeer::EarlyReceipt(system, receipt);

  SafetyInput close;
  SetStamp(close.header.stamp, 140);
  close.header.frame_id = "base_link";
  close.schema_version = SafetyInput::SCHEMA_VERSION;
  close.session_id = "test-session";
  close.config_hash = std::string(64, 'a');
  close.ingress_instance_id = 7;
  close.sample_sequence = 1;
  close.episode_generation = 2;
  close.reset_epoch = 3;
  close.runtime_generation = 4;
  close.admission_state = SafetyInput::ADMISSION_INHIBITED;
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'020);
  BackendSystemTestPeer::ReceiveSafetyInput(system, close);

  BackendSystemTestPeer::ProcessCallbackInputs(
      system, 150, 2'000'000'030);
  EXPECT_EQ(BackendSystemTestPeer::SafetyQueueSize(system), 1u);
  const auto receipt_result = BackendSystemTestPeer::ConsumeNextGateReceipt(
      system, 150, 2'000'000'030);
  ASSERT_EQ(receipt_result.disposition, GateDisposition::Applied)
      << receipt_result.reason;
  EXPECT_EQ(receipt_result.accepted->key.publish_sequence, 2u);

  BackendSystemTestPeer::ProcessCallbackInputs(
      system, 150, 2'000'000'040);
  EXPECT_EQ(BackendSystemTestPeer::SafetyQueueSize(system), 0u);
  EXPECT_FALSE(BackendSystemTestPeer::AdmitGateSample(
      system, token, 150, 2'000'000'040));
  EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaultReason(system).empty());
}

TEST(BackendSystemControlReceiver, MutationDeadlineStartsAtReceiverIngress)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  const auto request = BindSessionRequest();
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, request).result,
            ControlResponse::RESULT_QUEUED);
  const auto after_ingress_ns = 2'000'000'000LL;
  BackendSystemTestPeer::Tick(
      system, ecm, 200, 20, after_ingress_ns + 1'100'000'000);
  const auto response = BackendSystemTestPeer::Cached(system, 1);
  EXPECT_EQ(response.result, ControlResponse::RESULT_REJECTED);
  EXPECT_EQ(response.reason_code, ControlResponse::REASON_CONTROL_EXPIRED);
  EXPECT_FALSE(BackendSystemTestPeer::SessionBound(system));
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 0u);

  BackendSystem boundary_system;
  gz::sim::EntityComponentManager boundary_ecm;
  BackendSystemTestPeer::SeedRunDescriptor(boundary_system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(
      boundary_system, BindSessionRequest()).result,
      ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(
      boundary_system, boundary_ecm, 200, 20, 3'000'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(boundary_system, 1).result,
            ControlResponse::RESULT_APPLIED);
}

TEST(BackendSystemControlReceiver, ProbeDeadlineIncludesIngressAndQueueDelay)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      });
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);

  const auto start = ProbeStartRequest();
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result,
            ControlResponse::RESULT_QUEUED);
  const auto after_ingress_ns = 2'000'000'000LL;
  BackendSystemTestPeer::Tick(
      system, ecm, 200, 20, after_ingress_ns + 200'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_LE(BackendSystemTestPeer::ProbeDeadline(system),
            after_ingress_ns + ContactProbeMachine::kDeadlineNs);
}

TEST(BackendInvariants, Observation0RequiresSelectedAppliedZeroAndAdjacentBoundary)
{
  ReceiptFacts selected;
  selected.session_id = "run";
  selected.config_hash = std::string(64, 'a');
  selected.key = {17, 41};
  selected.episode_generation = 3;
  selected.reset_epoch = 2;
  selected.runtime_generation = 5;
  selected.source = 4;
  selected.sequence = 9;
  selected.source_instance_id = 29;
  selected.stamp_ns = 120;
  selected.frame_id = "base_link";
  selected.twist = {0, 0, 0, 0, 0, 0};

  ReceiptFacts adjacent = selected;
  adjacent.key.publish_sequence = 42;
  adjacent.source = 1;
  adjacent.sequence = 8;
  adjacent.step_index = 8;
  adjacent.transition_id = "next-policy-transition";
  adjacent.source_instance_id = 31;
  adjacent.stamp_ns = 151;
  adjacent.twist = {0.1, 0.0, 0, 0, 0, 0};

  const std::vector<ReceiptFacts> publications{selected, adjacent};
  const std::vector<AppliedReceiptFact> applications{{17, 41, 12, 130, true, false}};
  const std::vector<ContactHistoryFact> contacts{
      {12, 130, true, true, false}, {13, 140, true, true, false},
      {14, 150, true, true, true}};
  const auto valid = ValidateObservation0Proof(
      publications, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155);
  EXPECT_TRUE(valid.valid) << valid.reason;

  const auto wrong_adjacent = ValidateObservation0Proof(
      publications, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 43, 145, 155);
  EXPECT_FALSE(wrong_adjacent.valid);
  const auto missing_application = ValidateObservation0Proof(
      publications, {}, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155);
  EXPECT_FALSE(missing_application.valid);
  auto foreign_session = publications;
  foreign_session[0].session_id = "other-run";
  EXPECT_FALSE(ValidateObservation0Proof(
      foreign_session, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155).valid);
  auto foreign_config = publications;
  foreign_config[0].config_hash = std::string(64, 'b');
  EXPECT_FALSE(ValidateObservation0Proof(
      foreign_config, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155).valid);
}

TEST(BackendInvariants, Observation0RejectsOverrideContactAndHistoryGaps)
{
  ReceiptFacts selected;
  selected.session_id = "run";
  selected.config_hash = std::string(64, 'a');
  selected.key = {17, 41};
  selected.episode_generation = 3;
  selected.reset_epoch = 2;
  selected.runtime_generation = 5;
  selected.source = 4;
  selected.source_instance_id = 29;
  selected.stamp_ns = 120;
  selected.frame_id = "base_link";
  selected.twist = {0, 0, 0, 0, 0, 0};
  ReceiptFacts adjacent = selected;
  adjacent.key.publish_sequence = 42;
  adjacent.source = 4;
  adjacent.sequence = 10;
  adjacent.stamp_ns = 151;
  const std::vector<ReceiptFacts> publications{selected, adjacent};
  const std::vector<ContactHistoryFact> healthy{
      {12, 130, true, true, false}, {13, 140, true, true, false},
      {14, 150, true, true, false}};
  const AppliedReceiptFact applied{17, 41, 12, 130, true, false};

  auto override_fact = applied;
  override_fact.local_zero_override = true;
  EXPECT_FALSE(ValidateObservation0Proof(
      publications, {override_fact}, healthy, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155).valid);
  auto active = healthy;
  active[1].contact_active = true;
  EXPECT_FALSE(ValidateObservation0Proof(
      publications, {applied}, active, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155).valid);
  auto gap = healthy;
  gap[1].physics_iteration = 15;
  EXPECT_FALSE(ValidateObservation0Proof(
      publications, {applied}, gap, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 155).valid);
}

TEST(BackendInvariants, Observation0RejectsStaleAndFutureBoundaryReceipts)
{
  ReceiptFacts selected;
  selected.session_id = "run";
  selected.config_hash = std::string(64, 'a');
  selected.key = {17, 41};
  selected.episode_generation = 3;
  selected.reset_epoch = 2;
  selected.runtime_generation = 5;
  selected.source = 4;
  selected.source_instance_id = 29;
  selected.stamp_ns = 120;
  selected.frame_id = "base_link";
  selected.twist = {0, 0, 0, 0, 0, 0};
  ReceiptFacts adjacent = selected;
  adjacent.key.publish_sequence = 42;
  adjacent.source = 1;
  adjacent.stamp_ns = 151;
  const std::vector<AppliedReceiptFact> applications{{17, 41, 12, 130, true, false}};
  const std::vector<ContactHistoryFact> contacts{
      {12, 130, true, true, false}, {13, 140, true, true, false},
      {14, 150, true, true, false}};
  EXPECT_FALSE(ValidateObservation0Proof(
      {selected, adjacent}, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 600'000'121).valid);
  adjacent.stamp_ns = 601;
  EXPECT_FALSE(ValidateObservation0Proof(
      {selected, adjacent}, applications, contacts, "run", std::string(64, 'a'),
      17, 29, 3, 2, 5, 100, 41, 42, 145, 600).valid);
}

TEST(ContactProbeMachine, RequiresContactSeparationAndOwnedTeardown)
{
  ContactProbeMachine probe;
  ASSERT_TRUE(probe.Start(11, 1'000'000));
  EXPECT_EQ(probe.Phase(), ProbePhase::AwaitSpawn);
  ASSERT_TRUE(probe.SpawnCompleted(true));
  ASSERT_TRUE(probe.BindFixture(21, 22, 23));
  for (std::uint64_t i = 1; i <= 3; ++i)
    ASSERT_TRUE(probe.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
        true, true, false, true, false, true, false}));
  EXPECT_EQ(probe.Phase(), ProbePhase::AwaitLift);
  ASSERT_TRUE(probe.LiftRequested());
  ASSERT_TRUE(probe.LiftCompleted(true));
  ASSERT_TRUE(probe.Observe({4, 40'000'000, true, true, false,
      false, false, true, true}));
  for (std::uint64_t i = 5; i <= 7; ++i)
    ASSERT_TRUE(probe.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
        true, true, false, false, false, true, false}));
  EXPECT_EQ(probe.Phase(), ProbePhase::AwaitRemove);
  EXPECT_FALSE(probe.IsVerified());
  ASSERT_TRUE(probe.RemoveRequested());
  ASSERT_TRUE(probe.RemoveCompleted(true));
  ASSERT_TRUE(probe.ObserveRemoval(true));
  EXPECT_TRUE(probe.IsVerified());
  EXPECT_EQ(probe.StartSequence(), 11u);
  EXPECT_EQ(probe.ContactSampleCount(), 3u);
  EXPECT_EQ(probe.EmptySampleCount(), 3u);
}

TEST(ContactProbeMachine, RejectsMissingDataGapsRobotContactAndBadTeardown)
{
  ContactProbeMachine missing;
  ASSERT_TRUE(missing.Start(1, 0));
  ASSERT_TRUE(missing.SpawnCompleted(true));
  ASSERT_TRUE(missing.BindFixture(3, 4, 5));
  EXPECT_FALSE(missing.Observe({1, 1, false, false, false,
      false, false, false, false}));
  EXPECT_TRUE(missing.NeedsCleanup());
  EXPECT_FALSE(missing.IsVerified());

  ContactProbeMachine gap;
  ASSERT_TRUE(gap.Start(1, 0));
  ASSERT_TRUE(gap.SpawnCompleted(true));
  ASSERT_TRUE(gap.BindFixture(3, 4, 5));
  ASSERT_TRUE(gap.Observe({1, 1, true, true, false,
      true, false, true, false}));
  EXPECT_FALSE(gap.Observe({3, 20'000'001, true, true, false,
      true, false, true, false}));

  ContactProbeMachine invalid_normal;
  ASSERT_TRUE(invalid_normal.Start(1, 0));
  ASSERT_TRUE(invalid_normal.SpawnCompleted(true));
  ASSERT_TRUE(invalid_normal.BindFixture(3, 4, 5));
  EXPECT_FALSE(invalid_normal.Observe({1, 10'000'000, true, true, false,
      true, false, false, false}));

  ContactProbeMachine duplicate;
  ASSERT_TRUE(duplicate.Start(1, 0));
  ASSERT_TRUE(duplicate.SpawnCompleted(true));
  ASSERT_TRUE(duplicate.BindFixture(3, 4, 5));
  ASSERT_TRUE(duplicate.Observe({1, 10'000'000, true, true, false,
      true, false, true, false}));
  EXPECT_FALSE(duplicate.Observe({1, 10'000'000, true, true, false,
      true, false, true, false}));

  ContactProbeMachine robot_contact;
  ASSERT_TRUE(robot_contact.Start(1, 0));
  ASSERT_TRUE(robot_contact.SpawnCompleted(true));
  ASSERT_TRUE(robot_contact.BindFixture(3, 4, 5));
  EXPECT_FALSE(robot_contact.Observe({1, 1, true, true, false,
      false, true, true, false}));

  ContactProbeMachine teardown;
  ASSERT_TRUE(teardown.Start(1, 0));
  ASSERT_TRUE(teardown.SpawnCompleted(true));
  ASSERT_TRUE(teardown.BindFixture(3, 4, 5));
  for (std::uint64_t i = 1; i <= 3; ++i)
    ASSERT_TRUE(teardown.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
        true, true, false, true, false, true, false}));
  ASSERT_TRUE(teardown.LiftRequested());
  ASSERT_TRUE(teardown.LiftCompleted(true));
  ASSERT_TRUE(teardown.Observe({4, 40'000'000, true, true, false,
      false, false, true, true}));
  for (std::uint64_t i = 5; i <= 7; ++i)
    ASSERT_TRUE(teardown.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
        true, true, false, false, false, true, false}));
  ASSERT_TRUE(teardown.RemoveRequested());
  EXPECT_FALSE(teardown.RemoveCompleted(false));
  EXPECT_FALSE(teardown.ObserveRemoval(false));
  EXPECT_FALSE(teardown.IsVerified());
}

TEST(ContactProbeMachine, DeadlineAbortAndInvalidationNeverVerify)
{
  ContactProbeMachine timeout;
  ASSERT_TRUE(timeout.Start(1, 10));
  EXPECT_TRUE(timeout.Expire(10 + ContactProbeMachine::kDeadlineNs -
                             ContactProbeMachine::kCleanupReserveNs));
  EXPECT_EQ(timeout.Phase(), ProbePhase::Failed);
  EXPECT_FALSE(timeout.IsVerified());

  ContactProbeMachine abort;
  ASSERT_TRUE(abort.Start(1, 0));
  ASSERT_TRUE(abort.SpawnCompleted(true));
  ASSERT_TRUE(abort.BindFixture(3, 4, 5));
  abort.Abort();
  EXPECT_TRUE(abort.NeedsCleanup());
  EXPECT_EQ(abort.Phase(), ProbePhase::Cancelled);
  ASSERT_TRUE(abort.RemoveRequested());
  ASSERT_TRUE(abort.RemoveCompleted(true));
  EXPECT_FALSE(abort.ObserveRemoval(false));
  EXPECT_FALSE(abort.IsVerified());

  ContactProbeMachine rollback;
  ASSERT_TRUE(rollback.Start(1, 0));
  ASSERT_TRUE(rollback.SpawnCompleted(true));
  ASSERT_TRUE(rollback.BindFixture(3, 4, 5));
  ASSERT_TRUE(rollback.Observe({2, 20'000'000, true, true, false,
      true, false, true, false}));
  EXPECT_FALSE(rollback.Observe({1, 10'000'000, true, true, false,
      true, false, true, false}));
  EXPECT_FALSE(rollback.IsVerified());
}

TEST(ContactProbeAdmission, UsesProductionFailClosedPreconditions)
{
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, false, false,
      false, false, false, true), ProbeAdmission::Ready);
  EXPECT_EQ(EvaluateProbeAdmission(false, true, false, false, false, false,
      false, false, false, true), ProbeAdmission::NotReady);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, true, false, false, false,
      false, false, false, true), ProbeAdmission::NotReady);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, true, false,
      false, false, false, true), ProbeAdmission::NotReady);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, false, true,
      false, false, false, true), ProbeAdmission::NotReady);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, false, false,
      true, false, false, true), ProbeAdmission::NotReady);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, false, false,
      false, false, true, true), ProbeAdmission::FixtureConflict);
  EXPECT_EQ(EvaluateProbeAdmission(true, true, false, false, false, false,
      false, false, false, false), ProbeAdmission::NotReady);
}

TEST(ContactProbeMachine, LateRemoveCompletionAfterAbortOrDeadlineCannotVerify)
{
  const auto prepare_remove = [](ContactProbeMachine &probe) {
    EXPECT_TRUE(probe.Start(8, 0));
    EXPECT_TRUE(probe.SpawnCompleted(true));
    EXPECT_TRUE(probe.BindFixture(31, 32, 33));
    for (std::uint64_t i = 1; i <= 3; ++i)
      EXPECT_TRUE(probe.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
          true, true, false, true, false, true, false}));
    EXPECT_TRUE(probe.LiftRequested());
    EXPECT_TRUE(probe.LiftCompleted(true));
    EXPECT_TRUE(probe.Observe({4, 40'000'000, true, true, false,
        false, false, true, true}));
    for (std::uint64_t i = 5; i <= 7; ++i)
      EXPECT_TRUE(probe.Observe({i, static_cast<std::int64_t>(i) * 10'000'000,
          true, true, false, false, false, true, false}));
    EXPECT_TRUE(probe.RemoveRequested());
  };

  ContactProbeMachine aborted;
  prepare_remove(aborted);
  aborted.Abort();
  ASSERT_TRUE(aborted.RemoveCompleted(true));
  EXPECT_FALSE(aborted.ObserveRemoval(true));
  EXPECT_EQ(aborted.Phase(), ProbePhase::Cancelled);
  EXPECT_FALSE(aborted.IsVerified());

  ContactProbeMachine expired;
  prepare_remove(expired);
  EXPECT_TRUE(expired.Expire(ContactProbeMachine::kDeadlineNs));
  ASSERT_TRUE(expired.RemoveCompleted(true));
  EXPECT_FALSE(expired.ObserveRemoval(true));
  EXPECT_EQ(expired.Phase(), ProbePhase::Failed);
  EXPECT_FALSE(expired.IsVerified());
}

TEST(BackendSystemControlReceiver, Observation0AppliesOnlyOnUpdateAndCachesResult)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  gz::sim::EntityComponentManager ecm;
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  ASSERT_TRUE(BackendSystemTestPeer::SessionBound(system));
  ASSERT_EQ(BackendSystemTestPeer::Revision(system), 1u);
  BackendSystemTestPeer::SeedObservationHistory(system);

  const auto request = Observation0Request();
  const auto queued = BackendSystemTestPeer::Receive(system, request);
  ASSERT_EQ(queued.result, ControlResponse::RESULT_QUEUED);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 1u);

  const auto duplicate_before_tick = BackendSystemTestPeer::Receive(
      system, request);
  EXPECT_EQ(duplicate_before_tick.result, ControlResponse::RESULT_QUEUED);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  BackendSystemTestPeer::Tick(system, ecm, 200, 20);
  const auto applied = BackendSystemTestPeer::Cached(system, 2);
  EXPECT_EQ(applied.result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(applied.applied_binding_revision, 2u);
  EXPECT_TRUE(BackendSystemTestPeer::ObservationAuthorized(system));
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);

  const auto duplicate_after_tick = BackendSystemTestPeer::Receive(
      system, request);
  EXPECT_EQ(duplicate_after_tick.result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
}

TEST(BackendSystemControlReceiver, AdmissionEnumCannotOpenPolicyWithoutProof)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<NativeResetChainIo>();
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(
      system, ecm, io));
  auto bind = BindSessionRequest();
  BindTestRequestToConfiguredBackend(bind, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, bind).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 200'000'000);

  SafetyInput safety;
  safety.header.frame_id = "base_link";
  SetStamp(safety.header.stamp, 210'000'000);
  safety.schema_version = SafetyInput::SCHEMA_VERSION;
  safety.session_id = "native-reset-chain";
  safety.config_hash = std::string(64, 'a');
  safety.ingress_instance_id = 7;
  safety.sample_sequence = 1;
  safety.episode_generation = 2;
  safety.reset_epoch = 3;
  safety.runtime_generation = 4;
  safety.odometry_status = SafetyInput::ODOM_VALID;
  safety.measured_twist = {0.0, 0.0, 0.0};
  safety.admission_state = SafetyInput::ADMISSION_POLICY_OPEN;
  BackendSystemTestPeer::ReceiveSafetyInput(system, safety);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 2, 220'000'000);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_TRUE(std::none_of(
      io->applied_commands.begin(), io->applied_commands.end(),
      [](const BodyCommand3D &command) {
        return std::any_of(command.linear.begin(), command.linear.end(),
                           [](double value) { return value != 0.0; }) ||
            std::any_of(command.angular.begin(), command.angular.end(),
                        [](double value) { return value != 0.0; });
      }));
}

TEST(BackendSystemControlReceiver, Observation0RejectsInvalidApplicationAndBoundary)
{
  const auto run_case = [](
      bool local_override, std::uint64_t adjacent_seq,
      std::uint64_t selected_seq = 41, bool selected_zero = true,
      std::int64_t selected_stamp = 120,
      bool contact_history_complete = true) {
    BackendSystem system;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    gz::sim::EntityComponentManager ecm;
    if (!BindThroughProductionReceiver(system, ecm)) return false;
    BackendSystemTestPeer::SeedObservationHistory(
        system, local_override, adjacent_seq, selected_seq, selected_zero,
        selected_stamp, contact_history_complete);
    auto request = Observation0Request();
    const auto response = BackendSystemTestPeer::Receive(system, request);
    if (response.result != ControlResponse::RESULT_QUEUED) return false;
    BackendSystemTestPeer::Tick(system, ecm, 200, 20);
    return BackendSystemTestPeer::Cached(system, 2).result ==
            ControlResponse::RESULT_REJECTED &&
        !BackendSystemTestPeer::ObservationAuthorized(system) &&
        BackendSystemTestPeer::Revision(system) == 1;
  };
  EXPECT_TRUE(run_case(true, 42));
  EXPECT_TRUE(run_case(false, 43));
  EXPECT_TRUE(run_case(false, 42, 40));
  EXPECT_TRUE(run_case(false, 42, 41, false));
  EXPECT_TRUE(run_case(false, 42, 41, true, 700'000'000));
  EXPECT_TRUE(run_case(false, 42, 41, true, 120, false));
}

TEST(BackendSystemControlReceiver, Observation0RejectsApplicationAndContextMismatch)
{
  for (int mutation = 0; mutation <= 6; ++mutation)
  {
    BackendSystem system;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    gz::sim::EntityComponentManager ecm;
    ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
    BackendSystemTestPeer::SeedObservationHistory(system);
    BackendSystemTestPeer::MutateObservationHistory(system, mutation);

    const auto queued = BackendSystemTestPeer::Receive(
        system, Observation0Request());
    ASSERT_EQ(queued.result, ControlResponse::RESULT_QUEUED);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
    BackendSystemTestPeer::Tick(system, ecm, 200, 20);
    EXPECT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
              ControlResponse::RESULT_REJECTED);
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
  }
}

TEST(BackendSystemControlReceiver, InhibitCancelsQueuedMutationBeforeApply)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  gz::sim::EntityComponentManager ecm;
  auto bind = BindSessionRequest();
  const auto queued_bind = BackendSystemTestPeer::Receive(system, bind);
  ASSERT_EQ(queued_bind.result, ControlResponse::RESULT_QUEUED);
  EXPECT_FALSE(BackendSystemTestPeer::SessionBound(system));

  auto inhibit = BaseControlRequest(2);
  inhibit.operation = ControlRequest::OP_INHIBIT;
  const auto queued_inhibit = BackendSystemTestPeer::Receive(system, inhibit);
  ASSERT_EQ(queued_inhibit.result, ControlResponse::RESULT_QUEUED);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 1).reason_code,
            ControlResponse::REASON_CANCELLED);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 1u);

  BackendSystemTestPeer::Tick(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::SessionBound(system));
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED);
}

TEST(BackendSystemControlReceiver, CasIsRecheckedAtUpdateAndCacheEvictsOldReplay)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  gz::sim::EntityComponentManager ecm;
  auto bind = BindSessionRequest();
  const auto queued = BackendSystemTestPeer::Receive(system, bind);
  ASSERT_EQ(queued.result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::ChangeRevision(system, 9);
  BackendSystemTestPeer::Tick(system, ecm);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 1).reason_code,
            ControlResponse::REASON_REVISION_MISMATCH);
  EXPECT_FALSE(BackendSystemTestPeer::SessionBound(system));

  BackendSystem cache_system;
  BackendSystemTestPeer::SeedRunDescriptor(cache_system);
  for (std::uint64_t sequence = 1; sequence <= 129; ++sequence)
  {
    auto inhibit = BaseControlRequest(sequence);
    inhibit.operation = ControlRequest::OP_INHIBIT;
    const auto response = BackendSystemTestPeer::Receive(cache_system, inhibit);
    ASSERT_EQ(response.result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::Tick(cache_system, ecm);
  }
  auto evicted = BaseControlRequest(1);
  evicted.operation = ControlRequest::OP_INHIBIT;
  const auto replay = BackendSystemTestPeer::Receive(cache_system, evicted);
  EXPECT_EQ(replay.reason_code, ControlResponse::REASON_REQUEST_REPLAY);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(cache_system), 0u);
}

TEST(BackendSystemControlReceiver, ExactDuplicateConflictGapAndQueueOverflow)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  auto query = BaseControlRequest(1);
  query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
  query.probe_start_request_sequence = 77;
  const auto first = BackendSystemTestPeer::Receive(system, query);
  ASSERT_EQ(first.result, ControlResponse::RESULT_QUEUED);
  const auto duplicate = BackendSystemTestPeer::Receive(system, query);
  EXPECT_EQ(duplicate.result, ControlResponse::RESULT_QUEUED);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 1u);

  auto conflict = query;
  conflict.probe_start_request_sequence = 78;
  const auto changed = BackendSystemTestPeer::Receive(system, conflict);
  EXPECT_EQ(changed.reason_code,
            ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT);

  BackendSystem gap_system;
  BackendSystemTestPeer::SeedRunDescriptor(gap_system);
  auto gap = query;
  gap.request_sequence = 2;
  const auto gap_response = BackendSystemTestPeer::Receive(
      gap_system, gap);
  EXPECT_EQ(gap_response.reason_code, ControlResponse::REASON_REQUEST_GAP);

  BackendSystem full_system;
  BackendSystemTestPeer::SeedRunDescriptor(full_system);
  for (std::uint64_t sequence = 1; sequence <= 8; ++sequence)
  {
    auto request = query;
    request.request_sequence = sequence;
    const auto response = BackendSystemTestPeer::Receive(full_system, request);
    ASSERT_EQ(response.result, ControlResponse::RESULT_QUEUED);
  }
  auto overflow = query;
  overflow.request_sequence = 9;
  const auto overflow_response = BackendSystemTestPeer::Receive(
      full_system, overflow);
  EXPECT_EQ(overflow_response.reason_code, ControlResponse::REASON_QUEUE_OVERFLOW);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(full_system), 8u);
}

TEST(BackendSystemReceiptFault, LateHeldPolicyReceiptDoesNotAddQueueFault)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::SeedPolicyAdmissionGateForOrdering(system);
  BackendSystemTestPeer::HoldPolicyReceiptUntilSafeStop(system);

  Receipt policy;
  policy.header.frame_id = "base_link";
  SetStamp(policy.header.stamp, 130);
  policy.final_publisher_instance_id = 11;
  policy.final_publish_sequence = 2;
  policy.episode_generation = 2;
  policy.reset_epoch = 3;
  policy.runtime_generation = 4;
  policy.step_index = 1;
  policy.transition_id = "policy-step-1";
  policy.source = Receipt::SOURCE_POLICY;
  policy.sequence = 1;
  policy.source_instance_id = 22;
  BackendSystemTestPeer::EarlyReceipt(system, policy);
  ASSERT_TRUE(BackendSystemTestPeer::HeldPolicyReceipt(system));

  BackendSystemTestPeer::InvalidateReceiptGate(system, "actuator_watchdog_expired");
  BackendSystemTestPeer::EarlyReceipt(
      system, SafeStopReceipt(3, 2, 2, 3, 140));

  EXPECT_FALSE(BackendSystemTestPeer::HeldPolicyReceipt(system));
  EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
  EXPECT_EQ(BackendSystemTestPeer::ReceiptGateFaultReason(system),
            "actuator_watchdog_expired");
  EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u)
      << "từ chối receipt muộn dự kiến không được nâng thành FAULT_QUEUE";
}

TEST(BackendSystemReceiptFault,
     R02cSafeStopGapFaultsThroughReceiverAndLateHeldPolicyCannotReopen)
{
  BackendSystem system;
  BackendSystemTestPeer::CreateReceiptIngressRuntime(system);
  auto cleanup = std::unique_ptr<void, std::function<void(void *)>>(
      reinterpret_cast<void *>(1), [&](void *) {
        BackendSystemTestPeer::Shutdown(system);
      });
  std::atomic<std::int64_t> now_ns{2'000'000'000};
  BackendSystemTestPeer::SetSteadyClockNow(system,
      [&]() { return now_ns.load(); });
  const auto make_receipt = [](std::uint64_t final_sequence,
      std::uint64_t source_sequence, std::uint8_t source,
      std::int64_t stamp_ns) {
    Receipt receipt;
    receipt.header.frame_id = "base_link";
    SetStamp(receipt.header.stamp, stamp_ns);
    receipt.final_publisher_instance_id = 11;
    receipt.final_publish_sequence = final_sequence;
    receipt.episode_generation = 1;
    receipt.reset_epoch = 1;
    receipt.runtime_generation = 1;
    receipt.source = source;
    receipt.sequence = source_sequence;
    receipt.source_instance_id = source == Receipt::SOURCE_POLICY ? 22 : 33;
    if (source == Receipt::SOURCE_POLICY)
    {
      receipt.step_index = source_sequence;
      receipt.transition_id = "r02c-policy-step";
    }
    return receipt;
  };

  BackendSystemTestPeer::ReceiveReceipt(system,
      make_receipt(1, 1, Receipt::SOURCE_SAFE_STOP, 1'000'000'010));
  BackendSystemTestPeer::ProcessCallbackTick(system, 1'000'000'010, now_ns.load());
  EXPECT_EQ(BackendSystemTestPeer::ProcessReceiptGateTick(
      system, 1'000'000'010, 1).disposition, GateDisposition::Anchored);
  ASSERT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);

  BackendSystemTestPeer::HoldPolicyReceiptUntilSafeStop(system);
  const auto held_policy = make_receipt(
      2, 1, Receipt::SOURCE_POLICY, 1'000'000'020);
  BackendSystemTestPeer::ReceiveReceipt(system, held_policy);
  BackendSystemTestPeer::ProcessCallbackTick(system, 1'000'000'020, now_ns.load());
  ASSERT_TRUE(BackendSystemTestPeer::HeldPolicyReceipt(system));
  const auto safe_stop = make_receipt(
      3, 2, Receipt::SOURCE_SAFE_STOP, 1'000'000'030);
  BackendSystemTestPeer::ReceiveReceipt(system, safe_stop);
  BackendSystemTestPeer::ProcessCallbackTick(system, 1'000'000'030, now_ns.load());
  ASSERT_FALSE(BackendSystemTestPeer::HeldPolicyReceipt(system));

  const auto gap = BackendSystemTestPeer::ProcessReceiptGateTick(
      system, 1'000'000'030, 3);
  EXPECT_EQ(gap.disposition, GateDisposition::Faulted);
  EXPECT_EQ(gap.reason, "final_publication_sequence_gap");
  EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
  EXPECT_EQ(BackendSystemTestPeer::ReceiptGateFaultReason(system),
      "final_publication_sequence_gap");
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
  EXPECT_EQ(BackendSystemTestPeer::ExpectedSafeStopSequence(system), 2u);
  EXPECT_EQ(BackendSystemTestPeer::ReceiptHistoryDepth(system), 1u)
      << "held POLICY/SAFE_STOP gap must not enter accepted application history";
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system),
      BackendState::FAULT_COMMAND_SEQUENCE | BackendState::FAULT_COMMAND_STALE);
  EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u);

  // Re-deliver the held POLICY after the gate has already closed. The real
  // receiver/gate path must leave the segment faulted and preserve watermarks.
  BackendSystemTestPeer::ReceiveReceipt(system, held_policy);
  BackendSystemTestPeer::ProcessCallbackTick(system, 1'000'000'040, now_ns.load());
  const auto late = BackendSystemTestPeer::ProcessReceiptGateTick(
      system, 1'000'000'040, 4);
  EXPECT_NE(late.disposition, GateDisposition::Applied);
  EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
  EXPECT_EQ(BackendSystemTestPeer::GateWatermark(system), 1u);
  EXPECT_EQ(BackendSystemTestPeer::ExpectedSafeStopSequence(system), 2u);
  EXPECT_EQ(BackendSystemTestPeer::ReceiptHistoryDepth(system), 1u);
}

TEST(BackendSystemReceiptFault, InhibitHoldSuppressesLaterPolicyUntilClose)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::SeedPolicyAdmissionGateForOrdering(system);
  BackendSystemTestPeer::HoldPolicyReceiptUntilInhibit(system);

  Receipt policy;
  policy.header.frame_id = "base_link";
  SetStamp(policy.header.stamp, 130);
  policy.final_publisher_instance_id = 11;
  policy.final_publish_sequence = 2;
  policy.episode_generation = 2;
  policy.reset_epoch = 3;
  policy.runtime_generation = 4;
  policy.step_index = 1;
  policy.transition_id = "policy-step-1";
  policy.source = Receipt::SOURCE_POLICY;
  policy.sequence = 1;
  policy.source_instance_id = 22;
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'010);
  BackendSystemTestPeer::EarlyReceipt(system, policy);
  ASSERT_TRUE(BackendSystemTestPeer::HeldPolicyReceipt(system));

  auto later_policy = policy;
  later_policy.final_publish_sequence = 3;
  later_policy.sequence = 2;
  later_policy.step_index = 2;
  later_policy.transition_id = "policy-step-2";
  SetStamp(later_policy.header.stamp, 140);
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'020);
  BackendSystemTestPeer::EarlyReceipt(system, later_policy);

  const auto before_close = BackendSystemTestPeer::ConsumeNextGateReceipt(
      system, 150, 2'000'000'030);
  EXPECT_EQ(before_close.disposition, GateDisposition::Inhibited)
      << before_close.reason;
  EXPECT_FALSE(BackendSystemTestPeer::ReceiptGateFaulted(system));
  EXPECT_TRUE(BackendSystemTestPeer::HeldPolicyReceipt(system));
  EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u);

  SafetyInput close;
  SetStamp(close.header.stamp, 150);
  close.header.frame_id = "base_link";
  close.schema_version = SafetyInput::SCHEMA_VERSION;
  close.session_id = "test-session";
  close.config_hash = std::string(64, 'a');
  close.ingress_instance_id = 7;
  close.sample_sequence = 1;
  close.episode_generation = 2;
  close.reset_epoch = 3;
  close.runtime_generation = 4;
  close.admission_state = SafetyInput::ADMISSION_INHIBITED;
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'040);
  BackendSystemTestPeer::ReceiveSafetyInput(system, close);
  BackendSystemTestPeer::ProcessCallbackInputs(system, 150, 2'000'000'050);

  EXPECT_FALSE(BackendSystemTestPeer::HeldPolicyReceipt(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u)
      << "the deliberate late release is not a callback queue failure";
  const auto after_close = BackendSystemTestPeer::ConsumeNextGateReceipt(
      system, 160, 2'000'000'060);
  EXPECT_EQ(after_close.disposition, GateDisposition::Faulted);
  EXPECT_EQ(after_close.reason, "policy_issuance_binding_mismatch");
  EXPECT_TRUE(BackendSystemTestPeer::ReceiptGateFaulted(system));
}

TEST(BackendSystemReceiptFault, DropRepeatedPolicyReceiptsUntilWatchdog)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::DropPolicyReceiptsUntilWatchdog(system);

  Receipt policy;
  policy.header.frame_id = "base_link";
  SetStamp(policy.header.stamp, 130);
  policy.final_publisher_instance_id = 11;
  policy.episode_generation = 2;
  policy.reset_epoch = 3;
  policy.runtime_generation = 4;
  policy.step_index = 1;
  policy.transition_id = "policy-step-1";
  policy.source = Receipt::SOURCE_POLICY;
  policy.sequence = 1;
  policy.source_instance_id = 22;

  policy.final_publish_sequence = 51;
  BackendSystemTestPeer::EarlyReceipt(system, policy);
  policy.final_publish_sequence = 52;
  SetStamp(policy.header.stamp, 140);
  BackendSystemTestPeer::EarlyReceipt(system, policy);

  EXPECT_EQ(BackendSystemTestPeer::CallbackFaultFlags(system), 0u)
      << "repeated publications for the pending POLICY step are deliberately dropped";
}

TEST(BackendSystemControlReceiver, ResetBindReanchorsOnlyAppliedZeroWatchdogFault)
{
  const auto exercise = [](bool applied_zero, const std::string &fault_reason,
                           bool selected_zero = true) {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    BackendSystemTestPeer::SeedExpiredZeroWatchdogForReset(
        system, applied_zero, fault_reason, selected_zero);

    const auto queued = BackendSystemTestPeer::Receive(
        system, ResetContextRequest());
    EXPECT_EQ(queued.result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'100'000'000);
    EXPECT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
        ControlResponse::RESULT_APPLIED);
    const auto flags = BackendSystemTestPeer::FaultFlags(system);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_TRUE(BackendSystemTestPeer::LocalOverride(system));
    return flags;
  };

  EXPECT_EQ(exercise(true, "actuator_watchdog_expired"), 0u)
      << "a bound reset may clear only the stale watchdog caused after the "
         "exact applied W0 zero; the new gate remains unanchored and inhibited";
  EXPECT_EQ(exercise(false, "actuator_watchdog_expired"),
      BackendState::FAULT_COMMAND_STALE)
      << "missing native application evidence must retain the fault";
  EXPECT_EQ(exercise(true, "other_fault_source"),
      BackendState::FAULT_COMMAND_STALE)
      << "reset binding must not clear a different gate fault";
  EXPECT_EQ(exercise(true, "actuator_watchdog_expired", false),
      BackendState::FAULT_COMMAND_STALE)
      << "a selected nonzero receipt cannot be re-anchored as reset W0";
}

TEST(BackendSystemReceiptFault, RepeatedZeroWatchdogDoesNotBecomeSequenceFault)
{
  GateResult repeated_watchdog;
  repeated_watchdog.disposition = GateDisposition::Faulted;
  repeated_watchdog.reason = "actuator_watchdog_expired";

  EXPECT_TRUE(backend_detail::IsRepeatedZeroWatchdogFault(
      repeated_watchdog, BackendState::FAULT_COMMAND_STALE,
      "actuator_watchdog_expired"));
  EXPECT_FALSE(backend_detail::IsRepeatedZeroWatchdogFault(
      repeated_watchdog,
      BackendState::FAULT_COMMAND_STALE | BackendState::FAULT_COMMAND_SEQUENCE,
      "actuator_watchdog_expired"))
      << "an independently latched sequence fault must not be cleared by reset";

  repeated_watchdog.reason = "receipt_sequence_invalid";
  EXPECT_FALSE(backend_detail::IsRepeatedZeroWatchdogFault(
      repeated_watchdog, BackendState::FAULT_COMMAND_STALE,
      "actuator_watchdog_expired"));
  repeated_watchdog.disposition = GateDisposition::Applied;
  repeated_watchdog.reason = "actuator_watchdog_expired";
  EXPECT_FALSE(backend_detail::IsRepeatedZeroWatchdogFault(
      repeated_watchdog, BackendState::FAULT_COMMAND_STALE,
      "actuator_watchdog_expired"));
}

TEST(BackendSystemControlReceiver, ProbeStartUsesReceiverUpdateAndInjectedTransport)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);

  std::vector<ros_gz_interfaces::srv::SpawnEntity::Request> spawn_requests;
  std::vector<std::function<void(bool)>> spawn_completions;
  std::size_t pose_calls = 0;
  std::size_t remove_calls = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &request, std::function<void(bool)> completion) {
        spawn_requests.push_back(request);
        spawn_completions.push_back(std::move(completion));
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++pose_calls;
        completion(true);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++remove_calls;
        completion(true);
      });

  const auto request = ProbeStartRequest();
  const auto queued = BackendSystemTestPeer::Receive(system, request);
  ASSERT_EQ(queued.result, ControlResponse::RESULT_QUEUED);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);

  const auto applied = BackendSystemTestPeer::Cached(system, 2);
  ASSERT_EQ(applied.result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(applied.contact_capability_state,
            ControlResponse::CAPABILITY_RUNNING);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitSpawn);

  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_EQ(spawn_requests.size(), 1u);
  EXPECT_EQ(spawn_requests.front().entity_factory.name,
            "b2_capability_probe");
  EXPECT_FALSE(spawn_requests.front().entity_factory.allow_renaming);
  EXPECT_DOUBLE_EQ(spawn_requests.front().entity_factory.pose.position.x, -2.0);
  EXPECT_DOUBLE_EQ(spawn_requests.front().entity_factory.pose.position.y, 0.0);
  EXPECT_DOUBLE_EQ(spawn_requests.front().entity_factory.pose.position.z, 0.07);
  EXPECT_EQ(pose_calls, 0u);
  EXPECT_EQ(remove_calls, 0u);

  const auto duplicate = BackendSystemTestPeer::Receive(system, request);
  EXPECT_EQ(duplicate.result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(spawn_requests.size(), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));

  ASSERT_EQ(spawn_completions.size(), 1u);
  spawn_completions.front()(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitFixture);
  EXPECT_TRUE(BackendSystemTestPeer::ProbeRunning(system));
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, ProbeSpawnReplyRequiresOwnedEcmEntity)
{
  for (const bool service_success : {false, true})
  {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
    BackendSystemTestPeer::PrepareProbe(system);
    std::function<void(bool)> spawn_completion;
    std::size_t spawn_calls = 0;
    BackendSystemTestPeer::InjectProbeTransport(
        system,
        [&](const auto &, std::function<void(bool)> completion) {
          ++spawn_calls;
          spawn_completion = std::move(completion);
        },
        [](const auto &, std::function<void(bool)> completion) {
          completion(true);
        },
        [](const auto &, std::function<void(bool)> completion) {
          completion(true);
        });
    BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);

    ASSERT_EQ(BackendSystemTestPeer::Receive(
        system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
              ControlResponse::RESULT_APPLIED);
    BackendSystemTestPeer::RequestSpawn(system, ecm);
    ASSERT_EQ(spawn_calls, 1u);
    spawn_completion(service_success);
    BackendSystemTestPeer::ProcessProbeResults(system);
    BackendSystemTestPeer::AdvanceProbe(
        system, ecm, 201, 30, 2'010'000'000);

    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    if (service_success)
    {
      EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
                ProbePhase::AwaitFixture);
      EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 0u);
    }
    else
    {
      EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
                ProbePhase::Failed);
      EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 0u);
    }
  }
}

TEST(BackendSystemControlReceiver, ProbeLiftAndCleanupFailuresStayInhibited)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> lift_completion;
  std::size_t remove_calls = 0;
  std::function<void(bool)> remove_completion;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        lift_completion = std::move(completion);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++remove_calls;
        remove_completion = std::move(completion);
      });
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);
  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  BackendSystemTestPeer::ProcessProbeResults(system);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm));
  ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));
  const auto collision = BackendSystemTestPeer::ProbeCollision(system);
  const auto floor = BackendSystemTestPeer::ProbeFloor(system);
  for (std::uint64_t iteration = 1; iteration <= 3; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, collision, collision, floor, true);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration,
        static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitLift);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 4, 40'000'000, 2'040'000'000);
  ASSERT_TRUE(static_cast<bool>(lift_completion));
  lift_completion(false);
  BackendSystemTestPeer::ProcessProbeResults(system);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Failed);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 5, 50'000'000, 2'050'000'000);
  ASSERT_EQ(remove_calls, 1u);
  remove_completion(false);
  BackendSystemTestPeer::ProcessProbeResults(system);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 6, 60'000'000, 2'060'000'000);
  EXPECT_NE(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Verified);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, ProbeRemoveAckDoesNotVerifyWhileFixtureRemains)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);
  std::function<void(bool)> lift_completion;
  std::function<void(bool)> remove_completion;
  std::size_t remove_calls = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        lift_completion = std::move(completion);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++remove_calls;
        remove_completion = std::move(completion);
      });

  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm));
  BackendSystemTestPeer::ProcessProbeResults(system);
  ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));
  const auto collision = BackendSystemTestPeer::ProbeCollision(system);
  const auto floor = BackendSystemTestPeer::ProbeFloor(system);
  for (std::uint64_t iteration = 1; iteration <= 3; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, collision, collision, floor, true);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration,
        static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitLift);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 4, 40'000'000, 2'040'000'000);
  ASSERT_TRUE(static_cast<bool>(lift_completion));
  lift_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  BackendSystemTestPeer::SetProbePose(
      ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  for (std::uint64_t iteration = 4; iteration <= 8; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, collision, collision, floor, false);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration,
        static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemove);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 9, 90'000'000, 2'090'000'000);
  ASSERT_EQ(remove_calls, 1u);
  remove_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 10, 100'000'000, 2'100'000'000);

  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemoval);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, ProbeRemoveFailureAfterValidCoverageStaysInhibited)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> lift_completion;
  std::function<void(bool)> remove_completion;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        lift_completion = std::move(completion);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        remove_completion = std::move(completion);
      });
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);
  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm));
  BackendSystemTestPeer::ProcessProbeResults(system);
  ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));
  const auto collision = BackendSystemTestPeer::ProbeCollision(system);
  const auto floor = BackendSystemTestPeer::ProbeFloor(system);
  for (std::uint64_t iteration = 1; iteration <= 3; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, collision, collision, floor, true);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration,
        static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 4, 40'000'000, 2'040'000'000);
  ASSERT_TRUE(static_cast<bool>(lift_completion));
  lift_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  BackendSystemTestPeer::SetProbePose(
      ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  for (std::uint64_t iteration = 4; iteration <= 8; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, collision, collision, floor, false);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration,
        static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemove);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 9, 90'000'000, 2'090'000'000);
  ASSERT_TRUE(static_cast<bool>(remove_completion));
  remove_completion(false);
  BackendSystemTestPeer::ProcessProbeResults(system);
  BackendSystemTestPeer::AdvanceProbe(
      system, ecm, 10, 100'000'000, 2'100'000'000);

  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Failed);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, ProbeNameConflictNeverRemovesUnownedFixture)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  gz::sim::Entity existing_model = ecm.CreateEntity();
  ecm.CreateComponent(existing_model,
      gz::sim::components::Name("b2_capability_probe"));
  ecm.CreateComponent(existing_model,
      gz::sim::components::Model());
  ecm.CreateComponent(existing_model, gz::sim::components::ParentEntity(
      BackendSystemTestPeer::ProbeWorld(system)));
  std::size_t spawn_calls = 0;
  std::size_t remove_calls = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &, std::function<void(bool)>) { ++spawn_calls; },
      [](const auto &, std::function<void(bool)>) {},
      [&](const auto &, std::function<void(bool)>) { ++remove_calls; });
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);

  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);

  EXPECT_EQ(spawn_calls, 0u);
  EXPECT_EQ(remove_calls, 0u);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, ProbeRejectsMalformedAndDiscontinuousSamples)
{
  for (int failure = 0; failure < 3; ++failure)
  {
    BackendSystem system;
    gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
    BackendSystemTestPeer::PrepareProbe(system);
    BackendSystemTestPeer::InjectProbeTransport(
        system,
        [](const auto &, std::function<void(bool)> completion) {
          completion(true);
        },
        [](const auto &, std::function<void(bool)> completion) {
          completion(true);
        },
        [](const auto &, std::function<void(bool)> completion) {
          completion(true);
        });
    BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);
    ASSERT_EQ(BackendSystemTestPeer::Receive(
        system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
    BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
    BackendSystemTestPeer::RequestSpawn(system, ecm);
    ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm));
    BackendSystemTestPeer::ProcessProbeResults(system);
    ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));
    const auto collision = BackendSystemTestPeer::ProbeCollision(system);
    const auto floor = BackendSystemTestPeer::ProbeFloor(system);
    if (failure == 0)
    {
      BackendSystemTestPeer::SetProbeContact(
          ecm, collision, collision, floor, true, false);
      BackendSystemTestPeer::ObserveProbe(system, ecm, 1, 10'000'000);
    }
    else
    {
      BackendSystemTestPeer::SetProbeContact(
          ecm, collision, collision, floor, true);
      BackendSystemTestPeer::ObserveProbe(
          system, ecm, 1, failure == 1 ? 10'000'000 : 20'000'000);
      BackendSystemTestPeer::SetProbeContact(
          ecm, collision, collision, floor, true);
      BackendSystemTestPeer::ObserveProbe(
          system, ecm, failure == 1 ? 3 : 2,
          failure == 1 ? 30'000'000 : 10'000'000);
    }
    EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
              ProbePhase::Failed);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  }
}

TEST(BackendSystemControlReceiver, ProbeReadsCollisionEcmAndWaitsForOwnedTeardown)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::SeedProbeWorld(system, ecm);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> spawn_completion;
  std::function<void(bool)> lift_completion;
  std::function<void(bool)> remove_completion;
  std::size_t spawn_calls = 0;
  std::size_t lift_calls = 0;
  std::size_t remove_calls = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &, std::function<void(bool)> completion) {
        ++spawn_calls;
        spawn_completion = std::move(completion);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++lift_calls;
        lift_completion = std::move(completion);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++remove_calls;
        remove_completion = std::move(completion);
      });

  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  ASSERT_EQ(spawn_calls, 0u);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_EQ(spawn_calls, 1u);
  spawn_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitFixture);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(
      system, ecm, false, false, false));
  const auto probe_link = BackendSystemTestPeer::ProbeLink(system, ecm);
  ASSERT_NE(probe_link, gz::sim::kNullEntity);
  EXPECT_EQ(ecm.Component<gz::sim::components::WorldPose>(probe_link), nullptr);
  ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));
  ASSERT_NE(ecm.Component<gz::sim::components::WorldPose>(probe_link), nullptr)
      << "production must request the probe link measurement component";
  EXPECT_EQ(ecm.ComponentState(
      probe_link, gz::sim::components::WorldPose::typeId),
      gz::sim::ComponentState::OneTimeChange)
      << "initialization must not be treated as achieved physics measurement";
  EXPECT_EQ(BackendSystemTestPeer::NamedProbeScope(ecm),
            "b2_training_arena::b2_capability_probe");
  EXPECT_EQ(ecm.Component<gz::sim::components::WorldPose>(
                BackendSystemTestPeer::ProbeModel(system)), nullptr);
  ASSERT_NE(ecm.Component<gz::sim::components::WorldPose>(
                BackendSystemTestPeer::ProbeLink(system, ecm)), nullptr);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
  EXPECT_TRUE(BackendSystemTestPeer::IsProbeInBoundWorld(system, ecm));
  const auto collision_entities = ecm.EntitiesByComponents(
      gz::sim::components::Name("collision"),
      gz::sim::components::Collision());
  ASSERT_EQ(collision_entities.size(), 1u);
  EXPECT_EQ(gz::sim::scopedName(collision_entities.front(), ecm, "::", false),
      "b2_training_arena::b2_capability_probe::link::collision");
  const auto sensor_entity = BackendSystemTestPeer::ProbeSensor(system);
  const auto collision_entity = collision_entities.front();
  ASSERT_NE(ecm.Component<gz::sim::components::Name>(sensor_entity), nullptr);
  EXPECT_EQ(ecm.Component<gz::sim::components::Name>(sensor_entity)->Data(),
            "contact_sensor");
  ASSERT_NE(ecm.Component<gz::sim::components::ContactSensor>(sensor_entity),
            nullptr);
  ASSERT_NE(ecm.Component<gz::sim::components::Collision>(collision_entity),
            nullptr);
  EXPECT_EQ(ecm.Component<gz::sim::components::ParentEntity>(sensor_entity)->Data(),
            ecm.Component<gz::sim::components::ParentEntity>(collision_entity)->Data());
  EXPECT_EQ(ecm.Component<gz::sim::components::ContactSensorData>(sensor_entity),
            nullptr);
  ASSERT_NE(ecm.Component<gz::sim::components::ContactSensorData>(collision_entity),
            nullptr);
  EXPECT_EQ(gz::sim::scopedName(sensor_entity, ecm, "::", false),
      "b2_training_arena::b2_capability_probe::link::contact_sensor");
  ASSERT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitContact);
  const auto collision = BackendSystemTestPeer::ProbeCollision(system);
  const auto floor = BackendSystemTestPeer::ProbeFloor(system);
  for (std::uint64_t iteration = 1; iteration <= 3; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(ecm, collision, collision, floor, true);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration, static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitLift);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));

  BackendSystemTestPeer::AdvanceProbe(system, ecm, 4, 40'000'000,
                                      2'040'000'000);
  ASSERT_EQ(lift_calls, 1u);
  lift_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system, 4);
  BackendSystemTestPeer::SetProbePose(
      ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  for (std::uint64_t iteration = 4; iteration <= 8; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(ecm, collision, collision, floor, false);
    BackendSystemTestPeer::ObserveProbe(
        system, ecm, iteration, static_cast<std::int64_t>(iteration) * 10'000'000);
  }
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemove);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));

  BackendSystemTestPeer::AdvanceProbe(system, ecm, 8, 80'000'000,
                                      2'080'000'000);
  ASSERT_EQ(remove_calls, 1u);
  remove_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  const auto model = BackendSystemTestPeer::ProbeModel(system);
  const auto sensor = BackendSystemTestPeer::ProbeSensor(system);
  const auto link = ecm.Component<gz::sim::components::ParentEntity>(
      collision)->Data();
  BackendSystemTestPeer::RemoveProbeEntities(
      ecm, model, link, collision, sensor);
  BackendSystemTestPeer::AdvanceProbe(system, ecm, 9, 90'000'000,
                                      2'090'000'000);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Verified) << BackendSystemTestPeer::ProbeReason(system);
  EXPECT_TRUE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemControlReceiver, SensorEntityDataCannotProveProbeContact)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> spawn_completion;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &, std::function<void(bool)> completion) {
        spawn_completion = std::move(completion);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      });
  BackendSystemTestPeer::SetCapabilityPrerequisites(system, ecm);
  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_TRUE(static_cast<bool>(spawn_completion));
  spawn_completion(true);
  BackendSystemTestPeer::ProcessProbeResults(system);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm, true));
  ASSERT_TRUE(BackendSystemTestPeer::ResolveProbeFixture(system, ecm));

  const auto sensor = BackendSystemTestPeer::ProbeSensor(system);
  const auto collision = BackendSystemTestPeer::ProbeCollision(system);
  const auto floor = BackendSystemTestPeer::ProbeFloor(system);
  ASSERT_NE(ecm.Component<gz::sim::components::ContactSensorData>(sensor), nullptr);
  EXPECT_EQ(ecm.Component<gz::sim::components::ContactSensorData>(collision),
            nullptr);
  BackendSystemTestPeer::SetProbeContact(ecm, sensor, collision, floor, true);
  BackendSystemTestPeer::ObserveProbe(system, ecm, 1, 10'000'000);

  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system), ProbePhase::Failed);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendSystemContactBinding, RegisteredCoverageReadsCollisionEntity)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::PrepareProbe(system);
  ASSERT_TRUE(BackendSystemTestPeer::SeedProbeEntities(system, ecm, true));
  const auto sensor = BackendSystemTestPeer::ProbeSensor(system);
  const auto collisions = ecm.EntitiesByComponents(
      gz::sim::components::Name("collision"),
      gz::sim::components::Collision());
  ASSERT_EQ(collisions.size(), 1u);
  const auto collision = collisions.front();
  ASSERT_NE(ecm.Component<gz::sim::components::ContactSensorData>(sensor), nullptr);
  EXPECT_EQ(ecm.Component<gz::sim::components::ContactSensorData>(collision),
            nullptr);

  const auto missing = BackendSystemTestPeer::BuildRegisteredCollisionSample(
      system, ecm, collision, 1);
  EXPECT_FALSE(missing.component_present);
  EXPECT_EQ(missing.observed_mask, 0u);

  ecm.CreateComponent(collision,
      gz::sim::components::ContactSensorData(gz::msgs::Contacts()));
  const auto covered_empty =
      BackendSystemTestPeer::BuildRegisteredCollisionSample(
          system, ecm, collision, 2);
  EXPECT_TRUE(covered_empty.component_present);
  EXPECT_EQ(covered_empty.observed_mask, 1u);
}

TEST(BackendSystemControlReceiver, ProbeQueryDoesNotExtendDeadlineAndLateSpawnCannotReviveAbort)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::SeedProbeWorld(system, ecm);
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> spawn_completion;
  std::size_t spawn_count = 0;
  std::size_t remove_count = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &, std::function<void(bool)> completion) {
        ++spawn_count;
        spawn_completion = std::move(completion);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [&](const auto &request, std::function<void(bool)> completion) {
        ++remove_count;
        BackendSystemTestPeer::RemoveProbeModelById(ecm, request.entity.id);
        completion(true);
      });

  const auto start = ProbeStartRequest();
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED);
  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
      ecm, BackendSystemTestPeer::WorldEntity(system)));
  const auto foreign_model = ecm.EntityByComponents(
      gz::sim::components::Name("b2_capability_probe"),
      gz::sim::components::Model());
  ASSERT_NE(foreign_model, gz::sim::kNullEntity);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_EQ(spawn_count, 1u);
  const auto original_deadline = BackendSystemTestPeer::ProbeDeadline(system);

  auto query = BaseControlRequest(3);
  query.expected_binding_revision = 1;
  query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
  query.probe_start_request_sequence = 2;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, query).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 210, 21, 2'100'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::ProbeDeadline(system), original_deadline);

  auto abort = BaseControlRequest(4);
  abort.expected_binding_revision = 1;
  abort.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  abort.probe_action = ControlRequest::PROBE_ACTION_ABORT;
  abort.probe_start_request_sequence = 2;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, abort).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 220, 22, 2'200'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 4).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Cancelled);

  auto replacement_start = ProbeStartRequest();
  replacement_start.request_sequence = 5;
  replacement_start.expected_binding_revision = 1;
  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, replacement_start).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 221, 22, 2'210'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 5).result,
            ControlResponse::RESULT_REJECTED);

  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
      ecm, BackendSystemTestPeer::WorldEntity(system)));
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 2u);
  ASSERT_TRUE(static_cast<bool>(spawn_completion));
  spawn_completion(true);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 23, 230);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Cancelled);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(remove_count, 1u);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
  EXPECT_NE(ecm.Component<gz::sim::components::Model>(foreign_model), nullptr);
  EXPECT_EQ(spawn_count, 1u);
  EXPECT_EQ(BackendSystemTestPeer::ProbeDeadline(system), original_deadline);
}

TEST(BackendSystemControlReceiver, TimedOutLateSpawnReportsResidueAndKeepsInhibit)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  ASSERT_TRUE(BindThroughProductionReceiver(system, ecm));
  BackendSystemTestPeer::SeedProbeWorld(system, ecm);
  BackendSystemTestPeer::PrepareProbe(system);
  std::function<void(bool)> spawn_completion;
  std::size_t remove_count = 0;
  BackendSystemTestPeer::InjectProbeTransport(
      system,
      [&](const auto &, std::function<void(bool)> completion) {
        spawn_completion = std::move(completion);
      },
      [](const auto &, std::function<void(bool)> completion) {
        completion(true);
      },
      [&](const auto &, std::function<void(bool)> completion) {
        ++remove_count;
        completion(true);
      });

  ASSERT_EQ(BackendSystemTestPeer::Receive(
      system, ProbeStartRequest()).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED);
  BackendSystemTestPeer::RequestSpawn(system, ecm);
  ASSERT_TRUE(static_cast<bool>(spawn_completion));

  const auto deadline = BackendSystemTestPeer::ProbeDeadline(system);
  BackendSystemTestPeer::SetSteadyClockNow(
      system, deadline - ContactProbeMachine::kCleanupReserveNs);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 21, 210);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::Failed);

  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
      ecm, BackendSystemTestPeer::WorldEntity(system)));
  spawn_completion(true);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 22, 220);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_NE(BackendSystemTestPeer::FaultFlags(system), 0u);
  EXPECT_NE(BackendSystemTestPeer::ProbeReason(system).find("residue_possible"),
            std::string::npos);
  EXPECT_EQ(remove_count, 0u);
  EXPECT_EQ(BackendSystemTestPeer::ProbeModelCount(ecm), 1u);
}

TEST(BackendSystemLifecycle,
     SpawnPoseAndRemoveCallbacksRemainSafeAfterBackendDestruction)
{
  std::function<void(bool)> spawn_completion;
  std::function<void(bool)> pose_completion;
  std::function<void(bool)> remove_completion;
  std::shared_ptr<backend_detail::ProbeServiceMailbox> mailbox;
  {
    auto system = std::make_unique<BackendSystem>();
    gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(*system);
    BackendSystemTestPeer::PrepareProbe(*system);
    BackendSystemTestPeer::InjectProbeTransport(
        *system,
        [&](const auto &, std::function<void(bool)> completion) {
          spawn_completion = std::move(completion);
        },
        [&](const auto &, std::function<void(bool)> completion) {
          pose_completion = std::move(completion);
        },
        [&](const auto &, std::function<void(bool)> completion) {
          remove_completion = std::move(completion);
        });
    ASSERT_TRUE(BackendSystemTestPeer::PrepareMachineAtLift(*system));
    BackendSystemTestPeer::RequestSpawn(*system, ecm);
    BackendSystemTestPeer::RequestLift(*system);
    ASSERT_TRUE(BackendSystemTestPeer::AdvanceMachineToRemoval(*system));
    BackendSystemTestPeer::RequestRemoval(*system);
    mailbox = BackendSystemTestPeer::ProbeMailbox(*system);
    ASSERT_TRUE(spawn_completion);
    ASSERT_TRUE(pose_completion);
    ASSERT_TRUE(remove_completion);
    BackendSystemTestPeer::Shutdown(*system);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(*system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(*system));
    system.reset();
  }

  spawn_completion(true);
  pose_completion(true);
  remove_completion(true);
  ASSERT_TRUE(mailbox);
  std::lock_guard<std::mutex> lock(mailbox->mutex);
  EXPECT_TRUE(mailbox->closed);
  EXPECT_TRUE(mailbox->possible_fixture_residue);
  EXPECT_TRUE(mailbox->results.empty());
}

TEST(ContactOnlyMode, DefaultAndConfiguredHardLockUseProductionHooks)
{
  BackendSystem normal;
  EXPECT_FALSE(BackendSystemTestPeer::ContactOnly(normal));
  BackendSystem isolated;
  gz::sim::EntityComponentManager ecm;
  auto io = std::make_shared<NativeResetChainIo>();
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(isolated, ecm, io, true));
  EXPECT_TRUE(BackendSystemTestPeer::ContactOnly(isolated));
  EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(isolated));
  BackendSystemTestPeer::RunProductionTick(isolated, ecm, 1, 10'000'000);
  ASSERT_FALSE(io->applied_commands.empty());
  for (const auto &command : io->applied_commands) {
    for (const auto value : command.linear) EXPECT_DOUBLE_EQ(value, 0);
    for (const auto value : command.angular) EXPECT_DOUBLE_EQ(value, 0);
  }
}

TEST(ContactOnlyMode, RejectsAllActuatorBindingOperationsWithoutCreatingGate)
{
  for (auto operation : {ControlRequest::OP_BIND_SESSION, ControlRequest::OP_BIND_PENDING_STEP,
                         ControlRequest::OP_CONFIRM_OBSERVATION0, ControlRequest::OP_BIND_RESET_CONTEXT}) {
    BackendSystem system;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    BackendSystemTestPeer::EnableContactOnly(system);
    auto request = BaseControlRequest(1); request.operation = operation;
    const auto response = BackendSystemTestPeer::Receive(system, request);
    EXPECT_EQ(response.result, ControlResponse::RESULT_REJECTED);
    EXPECT_EQ(response.reason_code, ControlResponse::REASON_BAD_OPERATION);
    EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(system));
    EXPECT_FALSE(BackendSystemTestPeer::SessionBound(system));
  }
}

TEST(ContactOnlyMode, StartAndInhibitRequireRealDescriptorButNoLifecycle)
{
  BackendSystem system; gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  BackendSystemTestPeer::EnableContactOnly(system);
  BackendSystemTestPeer::SeedProbeWorld(system, ecm);
  BackendSystemTestPeer::PrepareProbe(system);
  BackendSystemTestPeer::InjectProbeTransport(system,
      [](const auto &, auto done) { done(true); },
      [](const auto &, auto done) { done(true); },
      [](const auto &, auto done) { done(true); });
  auto start = BaseControlRequest(1); start.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  start.probe_action = ControlRequest::PROBE_ACTION_START;
  EXPECT_EQ(BackendSystemTestPeer::Receive(system, start).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 1).result, ControlResponse::RESULT_APPLIED);
  EXPECT_TRUE(BackendSystemTestPeer::ProbeRunning(system));
  EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(system));
  auto inhibit = BaseControlRequest(2); inhibit.operation = ControlRequest::OP_INHIBIT;
  BackendSystemTestPeer::Receive(system, inhibit); BackendSystemTestPeer::Tick(system, ecm);
  EXPECT_FALSE(BackendSystemTestPeer::ProbeRunning(system));
  EXPECT_FALSE(BackendSystemTestPeer::ContactVerified(system));
}

TEST(ContactOnlyMode, InvalidatesProofForIdentityEngineClockAndRestartWithoutGate)
{
  for (int change = 0; change < 9; ++change) {
    BackendSystem system; gz::sim::EntityComponentManager ecm;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    BackendSystemTestPeer::EnableContactOnly(system);
    BackendSystemTestPeer::SeedProbeWorld(system, ecm);
    BackendSystemTestPeer::SeedContactOnlyProof(system);
    BackendSystemTestPeer::CheckContactContext(system, ecm, 101);
    ASSERT_TRUE(BackendSystemTestPeer::ContactVerified(system));
    if (change < 6) BackendSystemTestPeer::MutateContactIdentity(system, change);
    if (change == 6) ecm.SetComponentData<gz::sim::components::PhysicsEnginePlugin>(
        BackendSystemTestPeer::ProbeWorld(system), "missing-engine");
    if (change == 8) BackendSystemTestPeer::StopContactOnly(system);
    else BackendSystemTestPeer::CheckContactContext(system, ecm, change == 7 ? 99 : 102);
    EXPECT_FALSE(BackendSystemTestPeer::ContactVerified(system)) << change;
    EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(system));
  }
  BackendSystem restarted;
  EXPECT_FALSE(BackendSystemTestPeer::ContactVerified(restarted));
}

TEST(ContactOnlyMode, ShutdownSeparatesRetainedProofIdentityFromFixtureResidue)
{
  for (const bool removal_observed : {false, true})
  {
    BackendSystem system;
    BackendSystemTestPeer::SeedRunDescriptor(system);
    BackendSystemTestPeer::EnableContactOnly(system);
    ASSERT_TRUE(BackendSystemTestPeer::PrepareMachineAtLift(system));
    if (removal_observed)
      ASSERT_TRUE(BackendSystemTestPeer::CompleteMachineRemoval(system));
    const auto mailbox = BackendSystemTestPeer::ProbeMailbox(system);
    ASSERT_TRUE(mailbox);
    BackendSystemTestPeer::Shutdown(system);
    std::lock_guard<std::mutex> lock(mailbox->mutex);
    EXPECT_TRUE(mailbox->closed);
    EXPECT_EQ(mailbox->possible_fixture_residue, !removal_observed);
    EXPECT_FALSE(BackendSystemTestPeer::ContactVerified(system));
  }
}

namespace
{
// Fixture chỉ giả Physics/transport; START, QUERY và proof đi qua production.
void PrepareCachedContactOnlyQuery(
    BackendSystem &system, gz::sim::EntityComponentManager &ecm,
    const std::shared_ptr<NativeResetChainIo> &io,
    ControlRequest &start, ControlRequest &query, ControlResponse &verified,
    bool expect_ack_gated_fault = false)
{
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'000);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(system, ecm, io, true));
  if (expect_ack_gated_fault)
    BackendSystemTestPeer::SetContactCoverageFaultMode(
        system, "mask_coverage_after_verified");
  start = BaseControlRequest(1);
  BindTestRequestToConfiguredBackend(start, system);
  start.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  start.probe_action = ControlRequest::PROBE_ACTION_START;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 200'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result, ControlResponse::RESULT_APPLIED);
  ASSERT_EQ(io->spawn_calls, 1u);
  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(ecm, BackendSystemTestPeer::WorldEntity(system)));
  const auto collision = gz::sim::entitiesFromScopedName("b2_training_arena::b2_capability_probe::link::collision", ecm);
  const auto floor = gz::sim::entitiesFromScopedName("b2_training_arena::ground_plane::link::collision", ecm);
  ASSERT_EQ(collision.size(), 1u);
  ASSERT_EQ(floor.size(), 1u);
  for (std::uint64_t i = 2; i <= 4; ++i)
  {
    BackendSystemTestPeer::SetProbeContact(ecm, *collision.begin(), *collision.begin(), *floor.begin(), true);
    BackendSystemTestPeer::RunProductionTick(system, ecm, i, 190'000'000 + i * 10'000'000);
  }
  BackendSystemTestPeer::RunProductionTick(system, ecm, 5, 240'000'000);
  ASSERT_EQ(io->lift_calls, 1u);
  BackendSystemTestPeer::SetProbePose(ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  BackendSystemTestPeer::SetProbeContact(ecm, *collision.begin(), *collision.begin(), *floor.begin(), false);
  for (std::uint64_t i = 6; i <= 11; ++i)
    BackendSystemTestPeer::RunProductionTick(system, ecm, i, 190'000'000 + i * 10'000'000);
  ASSERT_EQ(io->remove_calls, 1u);
  BackendSystemTestPeer::RemoveProbeFixture(ecm);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 12, 310'000'000);
  ASSERT_TRUE(BackendSystemTestPeer::ContactVerified(system));
  query = BaseControlRequest(2);
  BindTestRequestToConfiguredBackend(query, system);
  query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
  query.probe_start_request_sequence = 1;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, query).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 13, 320'000'000);
  if (expect_ack_gated_fault)
    EXPECT_EQ(BackendSystemTestPeer::ContactCoverageFaultQueryAckNs(system), 0);
  verified = BackendSystemTestPeer::Receive(system, query);
  ASSERT_EQ(verified.result, ControlResponse::RESULT_APPLIED);
  ASSERT_EQ(verified.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
  if (expect_ack_gated_fault)
    EXPECT_EQ(BackendSystemTestPeer::ContactCoverageFaultQueryAckNs(system), 2'000'000'000);
  ASSERT_FALSE(verified.proof_session_id.empty());
  ASSERT_GT(verified.probe_model_entity_id, 0u);
  EXPECT_EQ(BackendSystemTestPeer::Receive(system, query), verified);
  EXPECT_EQ(io->spawn_calls, 1u);
  EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(system));
}

TEST(BackendSystemContactBinding,
     R05CoverageMaskWaitsForVerifiedQueryAckAndPreservesGazeboComponent)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  auto io = std::make_shared<NativeResetChainIo>();
  ControlRequest start, query;
  ControlResponse verified;
  ASSERT_NO_FATAL_FAILURE(PrepareCachedContactOnlyQuery(
      system, ecm, io, start, query, verified, true));

  const auto collision = ecm.CreateEntity();
  ecm.CreateComponent(collision,
      gz::sim::components::ContactSensorData(gz::msgs::Contacts()));
  BackendSystemTestPeer::PreparePinnedCoverageMask(system, collision);

  // Physics keeps advancing during the 500 ms steady-time delay. The mask
  // must target the iteration at the trigger, not an iteration from before
  // the delay that has already passed by the time masking begins.
  for (std::uint64_t iteration = 14; iteration < 64; ++iteration)
  {
    const auto steady_ns = 2'000'000'000 +
        static_cast<std::int64_t>(iteration - 14) * 10'000'000;
    const auto sample = BackendSystemTestPeer::RunCoverageMaskSample(
        system, ecm, iteration, steady_ns);
    EXPECT_TRUE(sample.healthy) << "iteration=" << iteration;
    EXPECT_TRUE(sample.coverage_complete) << "iteration=" << iteration;
    EXPECT_FALSE(BackendSystemTestPeer::CoverageFaultWasApplied(system))
        << "iteration=" << iteration;
    ASSERT_NE(ecm.Component<gz::sim::components::ContactSensorData>(collision), nullptr);
  }

  const auto after_deadline = BackendSystemTestPeer::RunCoverageMaskSample(
      system, ecm, 64, 2'500'000'000);
  EXPECT_TRUE(BackendSystemTestPeer::CoverageFaultWasApplied(system));
  EXPECT_EQ(BackendSystemTestPeer::CoverageFaultTargetIteration(system), 64u);
  EXPECT_NE(ecm.Component<gz::sim::components::ContactSensorData>(collision), nullptr)
      << "R05 must not remove an ECS component read by Gazebo's Contact system";
  EXPECT_FALSE(after_deadline.healthy);
  EXPECT_FALSE(after_deadline.coverage_complete);
  EXPECT_EQ(after_deadline.observed_mask, 0u);
  EXPECT_EQ(after_deadline.fault_flags, 16u);
  EXPECT_EQ(after_deadline.reason, "missing_contact_component");
}

void ExpectNoContactProof(const ControlResponse &response)
{
  EXPECT_NE(response.contact_capability_state, ControlResponse::CAPABILITY_VERIFIED);
  EXPECT_EQ(response.proof_backend_instance_id, 0u);
  for (const auto &field : {response.proof_session_id, response.proof_config_hash,
       response.proof_asset_manifest_sha256, response.proof_collision_registry_sha256,
       response.proof_world_name, response.proof_physics_engine_plugin,
       response.proof_gz_sim_version, response.proof_physics_engine_fingerprint_sha256,
       response.probe_model_scoped_name, response.probe_collision_scoped_name,
       response.floor_collision_scoped_name}) EXPECT_TRUE(field.empty()) << field;
  EXPECT_EQ(response.probe_model_entity_id, 0u);
  EXPECT_EQ(response.probe_collision_entity_id, 0u);
  EXPECT_EQ(response.floor_collision_entity_id, 0u);
  EXPECT_EQ(response.contact_sample_count, 0u);
  EXPECT_EQ(response.covered_empty_sample_count, 0u);
  EXPECT_EQ(response.contact_first_iteration, 0u);
  EXPECT_EQ(response.contact_last_iteration, 0u);
  EXPECT_EQ(response.empty_first_iteration, 0u);
  EXPECT_EQ(response.empty_last_iteration, 0u);
  for (const auto &stamp : {response.contact_first_stamp, response.contact_last_stamp,
       response.empty_first_stamp, response.empty_last_stamp})
  {
    EXPECT_EQ(stamp.sec, 0);
    EXPECT_EQ(stamp.nanosec, 0u);
  }
}

void CheckCachedQueryRevocation(bool engine_change)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  auto io = std::make_shared<NativeResetChainIo>();
  ControlRequest start, query;
  ControlResponse verified;
  ASSERT_NO_FATAL_FAILURE(PrepareCachedContactOnlyQuery(system, ecm, io, start, query, verified));
  const auto original_start = BackendSystemTestPeer::Receive(system, start);
  if (engine_change)
    ecm.SetComponentData<gz::sim::components::PhysicsEnginePlugin>(BackendSystemTestPeer::WorldEntity(system), "missing-engine");
  BackendSystemTestPeer::RunProductionTick(system, ecm, 14, engine_change ? 330'000'000 : 319'000'000);
  ASSERT_FALSE(BackendSystemTestPeer::ContactVerified(system));
  ExpectNoContactProof(BackendSystemTestPeer::Receive(system, query));
  query.request_sequence = 3;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, query).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 15, 340'000'000);
  ExpectNoContactProof(BackendSystemTestPeer::Receive(system, query));
  EXPECT_EQ(BackendSystemTestPeer::Receive(system, start), original_start);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 0u);
  EXPECT_EQ(io->spawn_calls, 1u);
  EXPECT_FALSE(BackendSystemTestPeer::HasActuatorGate(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}
}

TEST(ContactOnlyMode, CachedQueryRevokedAfterClockRollback)
{
  CheckCachedQueryRevocation(false);
}

TEST(ContactOnlyMode, CachedQueryRevokedAfterEngineChange)
{
  CheckCachedQueryRevocation(true);
}

TEST(ContactOnlyMode, CallbackWaitingOnControlMutexSeesProofRevocation)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  auto io = std::make_shared<NativeResetChainIo>();
  ControlRequest start, query;
  ControlResponse verified, replay;
  ASSERT_NO_FATAL_FAILURE(PrepareCachedContactOnlyQuery(system, ecm, io, start, query, verified));
  auto lock = BackendSystemTestPeer::LockControl(system);
  std::promise<void> entered, finished;
  auto ready = entered.get_future();
  auto done = finished.get_future();
  std::thread callback([&] {
    entered.set_value();
    replay = BackendSystemTestPeer::Receive(system, query);
    finished.set_value();
  });
  ready.wait();
  const bool blocked = done.wait_for(std::chrono::seconds(0)) == std::future_status::timeout;
  // Đây là bước validation đầu PreUpdate, không giữ mutex callback.
  BackendSystemTestPeer::CheckContactContext(system, ecm, 319'000'000);
  lock.unlock();
  callback.join();
  EXPECT_TRUE(blocked);
  EXPECT_FALSE(BackendSystemTestPeer::ContactVerified(system));
  ExpectNoContactProof(replay);
  EXPECT_EQ(io->spawn_calls, 1u);
}

TEST(NormalContactQuery, CachedProofRevokedAfterClockRollback)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, false, 0, 1);
}

TEST(NormalContactQuery, GazeboResetHookRevokesProofAndKeepsPinnedBackendInhibited)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, false,
      0, 0, 0, 0, 0, false, false, false, false, true);
}

TEST(NormalContactQuery, CachedProofRevokedAfterEngineChange)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, false, 0, 2);
}

TEST(BackendSchema2, OldRequestSchemaRejectedBeforeQueue)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  auto request = BindSessionRequest();
  request.schema_version = 1;
  const auto response = BackendSystemTestPeer::Receive(system, request);
  EXPECT_EQ(response.result, ControlResponse::RESULT_REJECTED);
  EXPECT_EQ(response.reason_code, ControlResponse::REASON_BAD_SCHEMA);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 0u);
}

TEST(BackendSchema2, PauseFieldsCannotHideInOtherOperations)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  auto request = BindSessionRequest();
  request.pause_enter_budget_ms = 100;
  request.pause_fence_final_publish_sequence = 42;
  const auto response = BackendSystemTestPeer::Receive(system, request);
  EXPECT_EQ(response.result, ControlResponse::RESULT_REJECTED);
  EXPECT_EQ(response.reason_code, ControlResponse::REASON_UNUSED_FIELD_NONZERO);
  EXPECT_EQ(BackendSystemTestPeer::QueueSize(system), 0u);
}

TEST(NativeAdmissionToken, ReceiptWaitsWithoutPromotionUntilMatchingAdmission)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 1);
}

TEST(NativeAdmissionOrderFault, CutoffDeferredReceiptFitsBoundedTestHook)
{
  using mecanum_sim_backend::backend_detail::AdmissionOrderFaultHoldExpired;
  using mecanum_sim_backend::backend_detail::kAdmissionOrderFaultHoldLimitNs;
  EXPECT_EQ(kAdmissionOrderFaultHoldLimitNs, 60'000'000);
  EXPECT_FALSE(AdmissionOrderFaultHoldExpired(40'000'000));
  EXPECT_FALSE(AdmissionOrderFaultHoldExpired(60'000'000));
  EXPECT_TRUE(AdmissionOrderFaultHoldExpired(60'000'001));
}

TEST(NativeAdmissionToken, AdmissionBeforeReceiptAppliesOnceWithStableReplayToken)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 2);
}

TEST(NativeAdmissionToken, PreBindSourceSampleCannotOpenPendingSlot)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 3);
}

TEST(NativeResetPause, AckBeforeEdgeHoldResumeAndNewAnchor)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 1);
}

TEST(NativeResetPause, EdgeBeforeAck)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 2);
}

TEST(NativeResetPause, MissingAckCannotApplyOrRevive)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 3);
}

TEST(NativeResetPause, LateAckCannotApplyOrRevive)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 4);
}

TEST(NativeResetPause, NegativeAckCannotApplyOrRevive)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 9);
}

TEST(NativeResetPause, UnexpectedPauseWhileArmedNeverDispatches)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 5);
}

TEST(NativeResetPause, PausedBeforeIntentProcessingNeverDispatches)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 6);
}

TEST(NativeResetPause, MissingEdgeExpiresOriginalBudget)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 7);
}

TEST(NativeResetPause, WallWatchdogExpiresMissingAckWhileWorldPaused)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 8);
}

TEST(BackendSchema2, PauseOperationQueuesForSimulationThreadValidation)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  auto request = BaseControlRequest(1);
  request.operation = ControlRequest::OP_PREPARE_RESET_PAUSE;
  request.final_publisher_instance_id = 11;
  request.pause_fence_final_publish_sequence = 5;
  request.pause_enter_budget_ms = 100;
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, request).result,
            ControlResponse::RESULT_QUEUED);
  // Chưa bound L1: update thật từ chối, không suy QUEUED là quyền pause.
  BackendSystemTestPeer::Tick(system, ecm);
  const auto result = BackendSystemTestPeer::Receive(system, request);
  EXPECT_EQ(result.result, ControlResponse::RESULT_REJECTED);
  EXPECT_EQ(result.reason_code, ControlResponse::REASON_BARRIER_INVALID);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
}

TEST(BackendLifecycleFacts, RealReadyMotionFlagDoesNotOpenNativePolicy)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  auto request = BindSessionRequest();
  request.motion_permitted = true;  // SafetyLifecycle Active/READY thật, không giả false.
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, request).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm);
  const auto response = BackendSystemTestPeer::Receive(system, request);
  EXPECT_EQ(response.result, ControlResponse::RESULT_APPLIED);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));
}

TEST(NativeClosingAuthority, SafeStopWithEmptyTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 1);
}

TEST(NativeClosingAuthority, SafeStopWithWrongTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 2);
}

TEST(NativeClosingAuthority, SafeStopWithRevokedTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 3);
}

TEST(NativeClosingAuthority, AdmissionInhibitedWithEmptyTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 4);
}

TEST(NativeClosingAuthority, AdmissionInhibitedWithWrongTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 5);
}

TEST(NativeClosingAuthority, AdmissionInhibitedWithRevokedTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 6);
}

TEST(NativeClosingAuthority, ZeroOnlyWithEmptyTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 7);
}

TEST(NativeClosingAuthority, ZeroOnlyWithWrongTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 8);
}

TEST(NativeClosingAuthority, ZeroOnlyWithRevokedTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 9);
}

TEST(NativeClosingAuthority, ControlInhibitWithEmptyTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 10);
}

TEST(NativeClosingAuthority, ControlInhibitWithWrongTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 11);
}

TEST(NativeClosingAuthority, ControlInhibitWithRevokedTokenClosesAndCannotReopen)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 12);
}

TEST(BackendLifecycleFacts, FreshHeartbeatOfSameEventCanStartAndConfirm)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 0, 0, true);
}

TEST(BackendLifecycleFacts, StatusReportsAppliedBindingBeforeFirstSafetyInput)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<NativeResetChainIo>();
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'000);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(system, ecm, io));
  auto bind = BindSessionRequest();
  BindTestRequestToConfiguredBackend(bind, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, bind).result, ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 200'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 1).result, ControlResponse::RESULT_APPLIED);
  ASSERT_EQ(io->statuses.size(), 1u);
  EXPECT_EQ(io->statuses.back().episode_generation, bind.episode_generation);
  EXPECT_EQ(io->statuses.back().reset_epoch, bind.reset_epoch);
  EXPECT_EQ(io->statuses.back().runtime_generation, bind.runtime_generation);
  EXPECT_TRUE(io->statuses.back().actuator_inhibited);
  EXPECT_FALSE(io->statuses.back().applied_receipt_valid);
}

TEST(BackendLifecycleFacts, PausedStatusIsRateBoundedAndPauseResumeEdgesPublishImmediately)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<NativeResetChainIo>();
  std::int64_t now_ns = 2'000'000'000;
  BackendSystemTestPeer::SetSteadyClockNow(system, now_ns);
  ASSERT_TRUE(BackendSystemTestPeer::ConfigureForNativeResetChain(system, ecm, io));

  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 0, true);
  ASSERT_EQ(io->statuses.size(), 1u);
  EXPECT_TRUE(io->statuses.back().paused);

  now_ns += 9'999'999;
  BackendSystemTestPeer::SetSteadyClockNow(system, now_ns);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 0, true);
  EXPECT_EQ(io->statuses.size(), 1u);

  ++now_ns;
  BackendSystemTestPeer::SetSteadyClockNow(system, now_ns);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 0, true);
  ASSERT_EQ(io->statuses.size(), 2u);
  EXPECT_TRUE(io->statuses.back().paused);

  ++now_ns;
  BackendSystemTestPeer::SetSteadyClockNow(system, now_ns);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 10'000'000, false);
  ASSERT_EQ(io->statuses.size(), 3u);
  EXPECT_FALSE(io->statuses.back().paused);
  EXPECT_EQ(io->statuses.back().physics_iteration, 1u);

  ++now_ns;
  BackendSystemTestPeer::SetSteadyClockNow(system, now_ns);
  BackendSystemTestPeer::RunProductionTick(system, ecm, 1, 10'000'000, true);
  ASSERT_EQ(io->statuses.size(), 4u);
  EXPECT_TRUE(io->statuses.back().paused);
}

TEST(BackendSystemControlReceiver, InhibitReplayPreservesAppliedAckAfterProofRevoked)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, false,
                                  0, 0, 0, 0, 0, false, true);
}

TEST(BackendSystemControlReceiver, PauseReplayPreservesTerminalRejectionAfterProofRevoked)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, false,
                                  0, 0, 0, 0, 0, false, false, true);
}

TEST(BackendSystemControlReceiver, PolicyReceiptIsReissuedWithoutDuplicateApplication)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true,
                                  0, 0, 0, 0, 0, false, false, false, true);
}

TEST(BackendSystemControlReceiver, CallbackAfterTickSampleWaitsForNextTickWithoutExpiring)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  // PreUpdate đã lấy 2 s; callback đến trước khi tick lấy mutex.
  BackendSystemTestPeer::SetSteadyClockNow(system, 2'000'000'001);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, BindSessionRequest()).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 200, 20, 2'000'000'000);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 1).result,
            ControlResponse::RESULT_QUEUED);
  BackendSystemTestPeer::Tick(system, ecm, 210, 21, 2'000'000'002);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 1).result,
            ControlResponse::RESULT_APPLIED);
}

TEST(BackendSystemControlReceiver, UnexpectedPausePublishesPostLatchFaultAndZero)
{
  BackendSystem system;
  BackendSystemTestPeer::SeedRunDescriptor(system);
  const auto status = BackendSystemTestPeer::TriggerUnexpectedPause(system);

  EXPECT_TRUE(BackendSystemTestPeer::PauseFailureLatched(system));
  EXPECT_EQ(status.status_sequence, 10u);
  EXPECT_NE(status.fault_flags & BackendState::FAULT_CONTEXT, 0u);
  EXPECT_TRUE(status.local_zero_override);
  EXPECT_TRUE(status.actuator_inhibited);
  EXPECT_FALSE(status.applied_receipt_valid);
}

#include <sstream>

namespace
{
using Peer = BackendSystemTestPeer;
constexpr std::int64_t ms = 1'000'000;
constexpr std::int64_t H = 2'240'000'000;

enum class Input { Empty, Duplicate, Conflict, Next };
enum class Hook { None, AfterSwap, BeforeExchange, AfterExchange };

struct Scenario
{
  Input input;
  bool close;
  bool stop;
  std::int64_t target;
  Hook hook = Hook::None;
};

// Mỗi ca tạo ECM và phiên mới. Dùng cùng chuỗi xác minh probe của fixture gốc.
void CheckNative(const Scenario &test)
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  const auto io = std::make_shared<NativeResetChainIo>();
  Peer::SetSteadyClockNow(system, 2'000'000'000);
  ASSERT_TRUE(Peer::ConfigureForNativeResetChain(system, ecm, io));
  const auto tick = [&](int i) {
    Peer::SetSteadyClockNow(system, H + (i - 25) * 10 * ms);
    Peer::RunProductionTick(system, ecm, i, (220 + 10 * i) * ms);
  };
  auto bind = BindSessionRequest();
  BindTestRequestToConfiguredBackend(bind, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, bind).result,
            ControlResponse::RESULT_QUEUED);
  tick(1);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 1).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

  auto start = ProbeStartRequest();
  BindTestRequestToConfiguredBackend(start, system);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result,
            ControlResponse::RESULT_QUEUED);
  tick(2);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
            ControlResponse::RESULT_APPLIED)
      << "reason=" << BackendSystemTestPeer::Cached(system, 2).reason_code;
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  ASSERT_EQ(io->spawn_calls, 1u);

  ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
      ecm, BackendSystemTestPeer::WorldEntity(system)));
  const auto probe_collision = gz::sim::entitiesFromScopedName(
      "b2_training_arena::b2_capability_probe::link::collision", ecm);
  const auto floor_collision = gz::sim::entitiesFromScopedName(
      "b2_training_arena::ground_plane::link::collision", ecm);
  ASSERT_EQ(probe_collision.size(), 1u);
  ASSERT_EQ(floor_collision.size(), 1u);
  for (std::uint64_t iteration = 3; iteration <= 5; ++iteration)
  {
    BackendSystemTestPeer::SetProbeContact(
        ecm, *probe_collision.begin(), *probe_collision.begin(),
        *floor_collision.begin(), true);
    tick(iteration);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  }
  ASSERT_EQ(io->lift_calls, 0u);
  tick(6);
  EXPECT_EQ(io->lift_calls, 1u);
  BackendSystemTestPeer::SetProbePose(
      ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
  BackendSystemTestPeer::SetProbeContact(
      ecm, *probe_collision.begin(), *probe_collision.begin(),
      *floor_collision.begin(), false);
  tick(7);
  for (std::uint64_t iteration = 8; iteration <= 11; ++iteration)
    tick(iteration);
  EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
            ProbePhase::AwaitRemoval);
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u)
      << BackendSystemTestPeer::ProbeReason(system);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

  tick(12);
  ASSERT_EQ(io->remove_calls, 1u);
  EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
  BackendSystemTestPeer::RemoveProbeFixture(ecm);
  tick(13);
  ASSERT_TRUE(BackendSystemTestPeer::CapabilityVerified(system));
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "after probe";
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
  EXPECT_EQ(io->spawn_calls, 1u);
  EXPECT_EQ(io->lift_calls, 1u);
  EXPECT_EQ(io->remove_calls, 1u);

  auto query = BaseControlRequest(3);
  BindTestRequestToConfiguredBackend(query, system);
  query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
  query.expected_binding_revision = 1;
  query.probe_start_request_sequence = 2;
  const auto queued_query = BackendSystemTestPeer::Receive(system, query);
  ASSERT_EQ(queued_query.result, ControlResponse::RESULT_QUEUED)
      << "reason=" << queued_query.reason_code
      << " revision=" << queued_query.binding_revision
      << " cached_start=" << BackendSystemTestPeer::Cached(system, 2).result
      << " capability=" << BackendSystemTestPeer::CapabilityVerified(system);
  tick(14);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).contact_capability_state,
            ControlResponse::CAPABILITY_VERIFIED);
  EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

  for (std::uint64_t iteration = 15; iteration <= 16; ++iteration)
    tick(iteration);
  EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "before reset";

  auto reset = ResetContextRequest();
  BindTestRequestToConfiguredBackend(reset, system);
  reset.request_sequence = 4;
  reset.expected_binding_revision = 1;
  reset.next_safe_stop_sequence = 1;
  reset.episode_generation = 3;
  reset.reset_epoch = 4;
  reset.runtime_generation = 4;
  reset.lifecycle_sequence = 2;
  SetStamp(reset.lifecycle_header_stamp, 370'000'000);
  SetStamp(reset.barrier_stamp, 360'000'000);
  ASSERT_EQ(BackendSystemTestPeer::Receive(system, reset).result,
            ControlResponse::RESULT_QUEUED);
  tick(17);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 4).result,
            ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
  EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));


  // Hai STOP có stamp không vượt sim đã quan sát. Chỉ đi qua OnReceipt.
  Peer::ReceiveReceipt(system, SafeStopReceipt(1, 1, 3, 4, 390 * ms));
  tick(18);
  tick(19);
  Peer::ReceiveReceipt(system, SafeStopReceipt(2, 2, 3, 4, 410 * ms));
  tick(20);
  ASSERT_EQ(Peer::ApplicationHistory(system).size(), 2u);
  auto confirm = Observation0Request(5);
  BindTestRequestToConfiguredBackend(confirm, system);
  confirm.expected_binding_revision = 2;
  confirm.episode_generation = 3;
  confirm.reset_epoch = 4;
  confirm.runtime_generation = 4;
  confirm.lifecycle_sequence = 2;
  SetStamp(confirm.lifecycle_header_stamp, 370 * ms);
  SetStamp(confirm.barrier_stamp, 360 * ms);
  SetStamp(confirm.observation0_cutoff, 400 * ms);
  confirm.selected_zero_final_publish_sequence = 1;
  confirm.adjacent_boundary_final_publish_sequence = 2;
  ASSERT_EQ(Peer::Receive(system, confirm).result, ControlResponse::RESULT_QUEUED);
  tick(21);
  ASSERT_EQ(Peer::Cached(system, 5).result, ControlResponse::RESULT_APPLIED);
  ASSERT_TRUE(Peer::ObservationAuthorized(system));
  ASSERT_FALSE(Peer::PolicyOpen(system));
  auto pending = BaseControlRequest(6);
  pending.operation = ControlRequest::OP_BIND_PENDING_STEP;
  pending.expected_binding_revision = 3;
  pending.pending_step_index = 1;
  pending.pending_source_sequence = 1;
  pending.pending_transition_id = "policy-uuid-first";
  SetStamp(pending.action_barrier_stamp, 450'000'000);
  BindTestRequestToConfiguredBackend(pending, system);
  const auto pending_queued = BackendSystemTestPeer::Receive(system, pending);
  ASSERT_EQ(pending_queued.result, ControlResponse::RESULT_QUEUED)
      << "reason=" << pending_queued.reason_code
      << " revision=" << pending_queued.binding_revision;
  tick(22);
  ASSERT_EQ(BackendSystemTestPeer::Cached(system, 6).result,
            ControlResponse::RESULT_APPLIED);

  const auto admission_ack = BackendSystemTestPeer::Receive(system, pending);

  ASSERT_EQ(admission_ack.result, ControlResponse::RESULT_APPLIED);
  tick(23);
  tick(24);
  Peer::SetSteadyClockNow(system, H - 1);
  SafetyInput safety;
  safety.admission_token = admission_ack.pending_admission_token;
  safety.header.frame_id = "base_link";
  SetStamp(safety.header.stamp, 460'000'000);
  safety.schema_version = SafetyInput::SCHEMA_VERSION;
  safety.session_id = "native-reset-chain";
  safety.config_hash = std::string(64, 'a');
  safety.ingress_instance_id = 7;
  safety.sample_sequence = 1;
  safety.episode_generation = 3;
  safety.reset_epoch = 4;
  safety.runtime_generation = 4;
  safety.odometry_status = SafetyInput::ODOM_VALID;
  safety.measured_twist = {0.0, 0.0, 0.0};
  safety.admission_state = SafetyInput::ADMISSION_POLICY_OPEN;
  SetStamp(safety.observation0_cutoff, 400'000'000);
  safety.observation0_final_publisher_instance_id = 11;
  safety.observation0_final_publish_sequence = 1;

  Peer::ReceiveSafetyInput(system, safety);
  Receipt policy;
  policy.header.frame_id = "base_link";
  SetStamp(policy.header.stamp, 460'000'000);
  policy.episode_generation = 3;
  policy.reset_epoch = 4;
  policy.runtime_generation = 4;
  policy.step_index = 1;
  policy.transition_id = "policy-uuid-first";
  policy.source = Receipt::SOURCE_POLICY;
  policy.sequence = 1;
  policy.source_instance_id = 22;
  policy.final_publisher_instance_id = 11;
  policy.final_publish_sequence = 3;
  policy.final_command.linear.x = 0.12;

  Peer::SetSteadyClockNow(system, H);
  Peer::ReceiveReceipt(system, policy);
  using Queue = std::vector<std::pair<std::uint64_t, std::int64_t>>;
  ASSERT_EQ(Peer::NativeIngress(system), (Queue{{3, H}}));
  ASSERT_EQ(Peer::ReceiptQueueSize(system), 0u);
  ASSERT_EQ(Peer::SafetyQueueSize(system), 1u);
  ASSERT_EQ(Peer::ExpectedSafeStopSequence(system), 3u);

  // P3 rồi chín HELD. H lấy từ lịch callback độc lập với gate.
  for (int i = 25; i <= 34; ++i)
  {
    const auto n = io->applied_commands.size();
    const auto post = io->statuses.size();
    Peer::SetSteadyClockNow(system, H + (1 + 10 * (i - 25)) * ms);
    Peer::RunProductionTick(system, ecm, i, (220 + 10 * i) * ms);
    ASSERT_EQ(Peer::FaultFlags(system), 0u) << Peer::FaultReason(system);
    ASSERT_EQ(Peer::CallbackFaultFlags(system), 0u);
    ASSERT_FALSE(Peer::ReceiptGateFaulted(system));
    ASSERT_TRUE(Peer::CapabilityVerified(system));
    ASSERT_TRUE(Peer::MeasurementHealthy(system));
    ASSERT_TRUE(Peer::AdmissionCandidate(system));
    ASSERT_TRUE(Peer::PolicyOpen(system));
    ASSERT_FALSE(Peer::LocalOverride(system));
    ASSERT_EQ(Peer::LastGateReceiptNs(system), H);
    ASSERT_EQ(Peer::NativeSelected(system), 3u);
    ASSERT_EQ(Peer::GateWatermark(system), 3u);
    ASSERT_EQ(Peer::ApplicationHistory(system).size(), 3u);
    ASSERT_EQ(io->statuses.size(), post + 1);
    const auto &state = io->statuses.back();
    ASSERT_EQ(state.physics_iteration, i);
    ASSERT_TRUE(state.coverage_complete && state.contact_source_healthy);
    ASSERT_FALSE(state.contact_active || state.paused || state.actuator_inhibited);
    ASSERT_EQ(state.applied_receipt_valid, i == 25);
    ASSERT_EQ(state.applied_final_publish_sequence, i == 25 ? 3u : 0u);
    ASSERT_EQ(state.applied_physics_iteration, i == 25 ? 25u : 0u);
    ASSERT_EQ(io->applied_commands.size(), n + 1);
    const auto &cmd = io->applied_commands.back();
    ASSERT_DOUBLE_EQ(cmd.linear[0], 0.12);
    ASSERT_EQ(cmd.linear[1], 0.);
    ASSERT_EQ(cmd.linear[2], 0.);
    for (double v : cmd.angular) ASSERT_EQ(v, 0.);
  }
  ASSERT_EQ(Peer::NativeSample(system), 1u);
  ASSERT_EQ(Peer::ExpectedSafeStopSequence(system), 3u);
  ASSERT_TRUE(Peer::NativeIngress(system).empty());
  ASSERT_EQ(Peer::ReceiptQueueSize(system), 0u);
  ASSERT_EQ(Peer::SafetyQueueSize(system), 0u);

  Queue expected;
  const bool fresh = test.input == Input::Next;
  if (test.input != Input::Empty)
  {
    auto p = policy;
    if (fresh)
    {
      ++p.final_publish_sequence;
      SetStamp(p.header.stamp, 560 * ms);
    }
    if (test.input == Input::Conflict) p.final_command.linear.x = 0.11;
    const auto at = H + (fresh && !test.stop ? 99 : 94) * ms;
    Peer::SetSteadyClockNow(system, at);
    Peer::ReceiveReceipt(system, p);
    expected.emplace_back(p.final_publish_sequence, at);
  }
  if (test.close)
  {
    auto close = safety;
    close.sample_sequence = 2;
    close.admission_state = SafetyInput::ADMISSION_INHIBITED;
    close.admission_token.fill(0);
    SetStamp(close.header.stamp, 560 * ms);
    Peer::SetSteadyClockNow(system, H + 95 * ms);
    Peer::ReceiveSafetyInput(system, close);
    ASSERT_TRUE(Peer::NativeCloseWaiting(system, H + 95 * ms));
  }
  const auto stop = SafeStopReceipt(fresh ? 5 : 4, 3, 3, 4, 560 * ms);
  if (test.stop)
  {
    Peer::SetSteadyClockNow(system, H + 96 * ms);
    Peer::ReceiveReceipt(system, stop);
    expected.emplace_back(stop.final_publish_sequence, H + 96 * ms);
  }
  ASSERT_EQ(Peer::NativeIngress(system), expected);
  ASSERT_EQ(Peer::SafetyQueueSize(system), test.close ? 1u : 0u);
  ASSERT_EQ(Peer::ReceiptQueueSize(system), 0u);
  ASSERT_EQ(Peer::LastGateReceiptNs(system), H);
  ASSERT_EQ(Peer::GateWatermark(system), 3u);
  ASSERT_EQ(Peer::CallbackFaultFlags(system), 0u);
  ASSERT_TRUE(Peer::PolicyOpen(system));

  const auto target = H + test.target;
  const auto n0 = io->applied_commands.size();
  const auto post0 = io->statuses.size();
  const auto capture = [&](const char *phase, std::int64_t at, std::size_t first) {
    const auto &state = io->statuses.back();
    std::ostringstream line;
    line << "M2|" << phase << " H=" << H << " dt=" << at-H
         << " post=" << state.physics_iteration << " outer=";
    for (auto [key, received] : Peer::NativeIngress(system))
      line << key << "@" << received-H << ",";
    line << " I3=" << Peer::SafetyQueueSize(system) << "/" << Peer::NativeSample(system)
         << " gate=" << Peer::ReceiptQueueSize(system) << "/" << Peer::NativeFront(system)
         << " wm=" << Peer::GateWatermark(system)
         << " last=" << Peer::LastGateReceiptNs(system)-H
         << " wd=" << Peer::GateWatchdogExpired(system, at)
         << " selected=" << Peer::NativeSelected(system)
         << " open=" << Peer::PolicyOpen(system) << "/" << Peer::AdmissionCandidate(system)
         << " flags=" << Peer::FaultFlags(system) << "/" << Peer::CallbackFaultFlags(system)
         << " reason=" << Peer::ReceiptGateFaultReason(system) << "/" << Peer::FaultReason(system)
         << " health=" << state.contact_source_healthy << "/" << state.coverage_complete
         << "/" << Peer::MeasurementHealthy(system)
         << " override=" << state.local_zero_override
         << " app=" << Peer::ApplicationHistory(system).size()
         << "/" << state.applied_receipt_valid << "/" << state.applied_final_publish_sequence
         << " calls=" << io->applied_commands.size()-first;
    for (auto k = first; k < io->applied_commands.size(); ++k)
    {
      const auto &cmd = io->applied_commands[k];
      line << " L";
      for (double v : cmd.linear) line << "," << v;
      line << " A";
      for (double v : cmd.angular) line << "," << v;
    }
    std::cout << line.str() << std::endl;
  };
  Peer::SetSteadyClockNow(system, target);
  capture("before", target, n0);
  const auto &prior = io->statuses.back();
  ASSERT_TRUE(prior.contact_source_healthy && prior.coverage_complete);
  ASSERT_FALSE(prior.contact_active || prior.paused || prior.local_zero_override);
  ASSERT_TRUE(Peer::CapabilityVerified(system) && Peer::MeasurementHealthy(system));
  ASSERT_TRUE(Peer::AdmissionCandidate(system));
  ASSERT_EQ(Peer::FaultFlags(system), 0u);
  ASSERT_EQ(Peer::GateWatchdogExpired(system, target), test.target > 100 * ms);
  bool armed = false;
  int injections = 0, observed = 0;
  std::size_t before_callback = 0;
  std::uint32_t flags_at_callback = 0;
  ControlResponse reply;
  const auto inject = [&]() {
    ++injections;
    before_callback = io->applied_commands.size();
    auto conflict = pending;
    ++conflict.expected_binding_revision;
    reply = Peer::Receive(system, conflict);
    flags_at_callback = Peer::CallbackFaultFlags(system);
  };
  const bool callback = test.hook == Hook::AfterExchange || test.hook == Hook::BeforeExchange;
  if (test.hook != Hook::None)
  {
    // Sau swap, observer chạy ngoài callback_mutex_. Lô chỉ có duplicate.
    Peer::SetReceiptTimingObserver(system, [&](const auto &timing) {
      ++observed;
      EXPECT_EQ(timing[0], H + 94 * ms);
      EXPECT_TRUE(Peer::NativeIngress(system).empty());
      EXPECT_EQ(Peer::NativeFront(system), 3u);
      if (test.hook == Hook::AfterSwap)
      {
        if (++injections == 1) Peer::ReceiveReceipt(system, stop);
      }
      else if (test.hook == Hook::BeforeExchange) inject();
      else armed = true;
    });
    if (test.hook == Hook::AfterExchange)
    {
      // Sau observer của POLICY, không có I3, không lỗi hàng đợi.
      // Lần đọc clock tiếp theo là B919, sau exchange và trước khóa của gate.
      Peer::SetSteadyClockNow(system, [&]() {
        if (armed)
        {
          armed = false;
          inject();
        }
        return target;
      });
    }
  }
  Peer::RunProductionTick(system, ecm, 35, 570 * ms);
  Peer::SetSteadyClockNow(system, target);
  Peer::SetReceiptTimingObserver(system, [](const auto &) {});
  const auto n1 = io->applied_commands.size();
  const auto post1 = io->statuses.size();
  capture("target", target, n0);
  const auto retained = Peer::NativeIngress(system);
  const auto gate_size = Peer::ReceiptQueueSize(system);
  const auto front = Peer::NativeFront(system);
  const auto waiting = Peer::SafetyQueueSize(system);
  const auto last = Peer::LastGateReceiptNs(system);
  const auto wm = Peer::GateWatermark(system);
  const auto open = Peer::PolicyOpen(system);
  const auto first_reason = Peer::ReceiptGateFaultReason(system);
  const auto expired = Peer::GateWatchdogExpired(system, target);
  const auto flags = Peer::CallbackFaultFlags(system);
  const auto applications = Peer::ApplicationHistory(system).size();
  const auto after = callback ? H + 100 * ms : target + 10 * ms;
  Peer::SetSteadyClockNow(system, after);
  Peer::RunProductionTick(system, ecm, 36, 580 * ms);
  capture("next", after, n1);
  if (callback)
    std::cout << "M2|conflict N=" << pending.request_sequence
              << " result=" << static_cast<int>(reply.result) << " reason=" << reply.reason_code
              << " flags=" << flags_at_callback << " prior_calls=" << before_callback-n0 << std::endl;

  // Đọc hết hai lượt trước khi phân xử. Kiểm từng lệnh, kể cả lệnh trước zero.
  ASSERT_EQ(post1, post0 + 1);
  ASSERT_EQ(io->statuses.size(), post1 + 1);
  const auto &fact = io->statuses[post0];
  const auto &next = io->statuses[post1];
  EXPECT_EQ(fact.physics_iteration, 35u);
  EXPECT_EQ(next.physics_iteration, 36u);
  // B4408–4411, B4731–4747: lỗi sequence hoặc callback đã xử lý
  // thu hồi chứng nhận contact trước khi Post lấy mẫu.
  const bool revoked = test.input == Input::Conflict || (fresh && test.stop) ||
      test.hook == Hook::BeforeExchange;
  EXPECT_EQ(fact.contact_source_healthy, !revoked);
  EXPECT_EQ(fact.coverage_complete, !revoked);
  EXPECT_TRUE(Peer::MeasurementHealthy(system));
  EXPECT_FALSE(fact.contact_active || fact.paused);
  EXPECT_EQ(n1, n0 + 1);
  EXPECT_EQ(io->applied_commands.size(), n1 + 1);
  const auto check_commands = [&](std::size_t start_at, std::size_t end_at, double vx) {
    for (auto k = start_at; k < end_at; ++k)
    {
      const auto &cmd = io->applied_commands[k];
      EXPECT_DOUBLE_EQ(cmd.linear[0], vx) << "index=" << k;
      EXPECT_EQ(cmd.linear[1], 0.);
      EXPECT_EQ(cmd.linear[2], 0.);
      for (double v : cmd.angular) EXPECT_EQ(v, 0.);
    }
  };
  const bool allowed = !test.stop && !test.close && test.hook == Hook::None &&
      test.target <= 100 * ms && (fresh || test.input == Input::Empty ||
                                    test.input == Input::Duplicate);
  check_commands(n0, n1, allowed ? 0.12 : 0.);
  check_commands(n1, io->applied_commands.size(), allowed && fresh ? 0.12 : 0.);
  if (test.hook != Hook::None)
  {
    EXPECT_EQ(observed, 1);
    EXPECT_EQ(injections, 1);
  }
  if (test.hook == Hook::AfterSwap)
    EXPECT_EQ(retained, (Queue{{4, target}}));
  else
    EXPECT_TRUE(retained.empty());
  if (callback)
  {
    EXPECT_EQ(before_callback, n0);
    EXPECT_EQ(reply.result, ControlResponse::RESULT_FAULTED);
    EXPECT_EQ(reply.reason_code, ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT);
    EXPECT_EQ(flags_at_callback, BackendState::FAULT_COMMAND_INVALID);
    EXPECT_EQ(flags, test.hook == Hook::AfterExchange ? flags_at_callback : 0u);
    EXPECT_EQ(fact.fault_flags, test.hook == Hook::AfterExchange ?
        0u : BackendState::FAULT_COMMAND_INVALID);
    EXPECT_NE(next.fault_flags & BackendState::FAULT_COMMAND_INVALID, 0u);
    EXPECT_EQ(Peer::CallbackFaultFlags(system), 0u);
  }
  if (test.input == Input::Conflict || (fresh && test.stop))
    EXPECT_EQ(fact.fault_flags, BackendState::FAULT_COMMAND_SEQUENCE |
        BackendState::FAULT_COMMAND_STALE);
  if (test.input == Input::Conflict)
    EXPECT_EQ(first_reason, "publication_key_content_conflict");
  if (fresh && test.stop)
    EXPECT_EQ(first_reason, "safe_stop_cancelled_queued_policy_before_apply");
  if ((test.input == Input::Empty && !test.stop && !allowed) ||
      (test.input == Input::Duplicate && !test.stop && test.target > 100 * ms))
    EXPECT_EQ(first_reason, "actuator_watchdog_expired");
  if (test.input == Input::Duplicate && test.stop)
  {
    EXPECT_EQ(waiting, test.close ? 1u : 0u);
    EXPECT_EQ(gate_size, 1u);
    EXPECT_EQ(front, 4u);
    EXPECT_EQ(wm, 3u);
    EXPECT_EQ(last, H);
    EXPECT_EQ(Peer::GateWatermark(system), 4u);
    EXPECT_EQ(Peer::LastGateReceiptNs(system), H + 96 * ms);
    EXPECT_TRUE(next.applied_receipt_valid);
    EXPECT_EQ(next.applied_final_publish_sequence, 4u);
    EXPECT_FALSE(Peer::PolicyOpen(system));
    EXPECT_EQ(Peer::SafetyQueueSize(system), 0u);
    EXPECT_EQ(Peer::NativeSample(system), test.close ? 2u : 1u);
  }
  if (test.input == Input::Empty && test.stop)
  {
    EXPECT_EQ(wm, 4u);
    EXPECT_EQ(last, H + 96 * ms);
    EXPECT_EQ(Peer::NativeSample(system), 2u);
    EXPECT_TRUE(fact.applied_receipt_valid);
    EXPECT_EQ(fact.applied_final_publish_sequence, 4u);
    EXPECT_EQ(fact.fault_flags, 0u);
  }
  else if (fresh && !test.stop)
  {
    // Dự thảo M2: khi quá H cũ, lệnh mới không được cứu lượt đã muộn.
    if (allowed)
    {
      EXPECT_EQ(wm, 4u);
      EXPECT_EQ(last, H + 99 * ms);
      EXPECT_TRUE(fact.applied_receipt_valid);
      EXPECT_EQ(fact.applied_final_publish_sequence, 4u);
      EXPECT_EQ(fact.fault_flags, 0u);
    }
    else
    {
      EXPECT_FALSE(fact.applied_receipt_valid);
      EXPECT_FALSE(next.applied_receipt_valid);
    }
  }
  else
  {
    EXPECT_EQ(last, H);
    EXPECT_EQ(wm, 3u);
    EXPECT_FALSE(fact.applied_receipt_valid);
  }
  EXPECT_EQ(applications, (fresh && allowed) || (test.input == Input::Empty && test.stop) ? 4u : 3u);
  if (test.input == Input::Empty && !test.stop)
    EXPECT_EQ(expired, test.target > 100 * ms);
  if (test.input == Input::Duplicate && !test.stop && test.target > 100 * ms)
  {
    EXPECT_TRUE(expired);
    EXPECT_EQ(gate_size, 0u);
    EXPECT_TRUE(fact.local_zero_override);
  }
  if (allowed)
  {
    EXPECT_TRUE(open);
    EXPECT_FALSE(fact.local_zero_override);
    EXPECT_EQ(fact.fault_flags, 0u);
    if (!fresh) EXPECT_EQ(Peer::ReceiptGateFaultReason(system), "actuator_watchdog_expired");
  }
}
}  // namespace

TEST(NativeM2, A_DuplicateCloseStop)
{
  CheckNative({Input::Duplicate, true, true, 101 * ms});
}

TEST(NativeM2, B_CloseStop)
{
  CheckNative({Input::Empty, true, true, 101 * ms});
}

TEST(NativeM2, C_DuplicateClose)
{
  CheckNative({Input::Duplicate, true, false, 101 * ms});
}

TEST(NativeM2, D_DuplicateStop)
{
  CheckNative({Input::Duplicate, false, true, 101 * ms});
}

TEST(NativeM2, E_Conflict)
{
  CheckNative({Input::Conflict, true, true, 101 * ms});
}

TEST(NativeM2, F_NextStop)
{
  CheckNative({Input::Next, true, true, 101 * ms});
}

TEST(NativeM2, G_AfterSwap)
{
  CheckNative({Input::Duplicate, false, false, 101 * ms, Hook::AfterSwap});
}

TEST(NativeM2, H_EmptyMinus)
{
  CheckNative({Input::Empty, false, false, 100 * ms-1});
}

TEST(NativeM2, H_EmptyEqual)
{
  CheckNative({Input::Empty, false, false, 100 * ms});
}

TEST(NativeM2, H_EmptyPlus)
{
  CheckNative({Input::Empty, false, false, 100 * ms+1});
}

TEST(NativeM2, H_StopMinus)
{
  CheckNative({Input::Duplicate, true, true, 100 * ms-1});
}

TEST(NativeM2, H_StopEqual)
{
  CheckNative({Input::Duplicate, true, true, 100 * ms});
}

TEST(NativeM2, H_StopPlus)
{
  CheckNative({Input::Duplicate, true, true, 100 * ms+1});
}

TEST(NativeM2, I_Late)
{
  CheckNative({Input::Next, false, false, 101 * ms});
}

TEST(NativeM2, I_Timely)
{
  CheckNative({Input::Next, false, false, 100 * ms-1});
}

TEST(NativeM2, J_AfterExchange)
{
  CheckNative({Input::Duplicate, false, false, 99 * ms, Hook::AfterExchange});
}

TEST(NativeM2, J_BeforeExchange)
{
  CheckNative({Input::Duplicate, false, false, 99 * ms, Hook::BeforeExchange});
}

TEST(NativeM2, J_NoConflict)
{
  CheckNative({Input::Duplicate, false, false, 99 * ms});
}

namespace
{
// Kiểm độc lập từng lần giao. Không gộp lệnh cuối với các lệnh trước nó.
bool SingleDelivery(const std::vector<BodyCommand3D> &calls, std::size_t start, double vx)
{
  if (calls.size() != start + 1) return false;
  const auto &cmd = calls[start];
  return cmd.linear == std::array<double, 3>{vx, 0., 0.} &&
      cmd.angular == std::array<double, 3>{};
}

struct NC01Run
{
  BackendSystem system;
  gz::sim::EntityComponentManager ecm;
  std::shared_ptr<NativeResetChainIo> io = std::make_shared<NativeResetChainIo>();
  SafetyInput safety;
  Receipt policy;
  using Queue = std::vector<std::pair<std::uint64_t, std::int64_t>>;
  Queue inbound;
  std::int64_t time = 91 * ms;
  int iteration = 34;
  std::size_t apps = 3;
  std::uint64_t expected_watermark = 3;
  std::int64_t expected_last = 0;

  // CheckNative không xuất fixture. Dựng lại cùng tiền tố bằng callback và tick thật.
  void Start(double held_yaw = 0.)
  {
    Peer::SetSteadyClockNow(system, 2'000'000'000);
    ASSERT_TRUE(Peer::ConfigureForNativeResetChain(system, ecm, io));
    const auto tick = [&](int i) {
      Peer::SetSteadyClockNow(system, H + (i - 25) * 10 * ms);
      Peer::RunProductionTick(system, ecm, i, (220 + 10 * i) * ms);
    };
    auto bind = BindSessionRequest();
    BindTestRequestToConfiguredBackend(bind, system);
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, bind).result,
              ControlResponse::RESULT_QUEUED);
    tick(1);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 1).result,
              ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 1u);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));

    auto start = ProbeStartRequest();
    BindTestRequestToConfiguredBackend(start, system);
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, start).result,
              ControlResponse::RESULT_QUEUED);
    tick(2);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 2).result,
              ControlResponse::RESULT_APPLIED)
        << "reason=" << BackendSystemTestPeer::Cached(system, 2).reason_code;
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    ASSERT_EQ(io->spawn_calls, 1u);

    ASSERT_TRUE(BackendSystemTestPeer::AddProbeFixture(
        ecm, BackendSystemTestPeer::WorldEntity(system)));
    const auto probe_collision = gz::sim::entitiesFromScopedName(
        "b2_training_arena::b2_capability_probe::link::collision", ecm);
    const auto floor_collision = gz::sim::entitiesFromScopedName(
        "b2_training_arena::ground_plane::link::collision", ecm);
    ASSERT_EQ(probe_collision.size(), 1u);
    ASSERT_EQ(floor_collision.size(), 1u);
    for (std::uint64_t iteration = 3; iteration <= 5; ++iteration)
    {
      BackendSystemTestPeer::SetProbeContact(
          ecm, *probe_collision.begin(), *probe_collision.begin(),
          *floor_collision.begin(), true);
      tick(iteration);
      EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
      EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    }
    ASSERT_EQ(io->lift_calls, 0u);
    tick(6);
    EXPECT_EQ(io->lift_calls, 1u);
    BackendSystemTestPeer::SetProbePose(
        ecm, BackendSystemTestPeer::ProbeLink(system, ecm), 0.20);
    BackendSystemTestPeer::SetProbeContact(
        ecm, *probe_collision.begin(), *probe_collision.begin(),
        *floor_collision.begin(), false);
    tick(7);
    for (std::uint64_t iteration = 8; iteration <= 11; ++iteration)
      tick(iteration);
    EXPECT_EQ(BackendSystemTestPeer::CurrentProbePhase(system),
              ProbePhase::AwaitRemoval);
    EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u)
        << BackendSystemTestPeer::ProbeReason(system);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

    tick(12);
    ASSERT_EQ(io->remove_calls, 1u);
    EXPECT_FALSE(BackendSystemTestPeer::CapabilityVerified(system));
    BackendSystemTestPeer::RemoveProbeFixture(ecm);
    tick(13);
    ASSERT_TRUE(BackendSystemTestPeer::CapabilityVerified(system));
    EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "after probe";
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));
    EXPECT_EQ(io->spawn_calls, 1u);
    EXPECT_EQ(io->lift_calls, 1u);
    EXPECT_EQ(io->remove_calls, 1u);

    auto query = BaseControlRequest(3);
    BindTestRequestToConfiguredBackend(query, system);
    query.operation = ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
    query.probe_action = ControlRequest::PROBE_ACTION_QUERY;
    query.expected_binding_revision = 1;
    query.probe_start_request_sequence = 2;
    const auto queued_query = BackendSystemTestPeer::Receive(system, query);
    ASSERT_EQ(queued_query.result, ControlResponse::RESULT_QUEUED)
        << "reason=" << queued_query.reason_code
        << " revision=" << queued_query.binding_revision
        << " cached_start=" << BackendSystemTestPeer::Cached(system, 2).result
        << " capability=" << BackendSystemTestPeer::CapabilityVerified(system);
    tick(14);
    EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).result,
              ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(BackendSystemTestPeer::Cached(system, 3).contact_capability_state,
              ControlResponse::CAPABILITY_VERIFIED);
    EXPECT_FALSE(BackendSystemTestPeer::PolicyOpen(system));

    for (std::uint64_t iteration = 15; iteration <= 16; ++iteration)
      tick(iteration);
    EXPECT_EQ(BackendSystemTestPeer::FaultFlags(system), 0u) << "before reset";

    auto reset = ResetContextRequest();
    BindTestRequestToConfiguredBackend(reset, system);
    reset.request_sequence = 4;
    reset.expected_binding_revision = 1;
    reset.next_safe_stop_sequence = 1;
    reset.episode_generation = 3;
    reset.reset_epoch = 4;
    reset.runtime_generation = 4;
    reset.lifecycle_sequence = 2;
    SetStamp(reset.lifecycle_header_stamp, 370'000'000);
    SetStamp(reset.barrier_stamp, 360'000'000);
    ASSERT_EQ(BackendSystemTestPeer::Receive(system, reset).result,
              ControlResponse::RESULT_QUEUED);
    tick(17);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 4).result,
              ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(BackendSystemTestPeer::Revision(system), 2u);
    EXPECT_FALSE(BackendSystemTestPeer::ObservationAuthorized(system));


    // Hai STOP có stamp không vượt sim đã quan sát. Chỉ đi qua OnReceipt.
    Peer::ReceiveReceipt(system, SafeStopReceipt(1, 1, 3, 4, 390 * ms));
    tick(18);
    tick(19);
    Peer::ReceiveReceipt(system, SafeStopReceipt(2, 2, 3, 4, 410 * ms));
    tick(20);
    ASSERT_EQ(Peer::ApplicationHistory(system).size(), 2u);
    auto confirm = Observation0Request(5);
    BindTestRequestToConfiguredBackend(confirm, system);
    confirm.expected_binding_revision = 2;
    confirm.episode_generation = 3;
    confirm.reset_epoch = 4;
    confirm.runtime_generation = 4;
    confirm.lifecycle_sequence = 2;
    SetStamp(confirm.lifecycle_header_stamp, 370 * ms);
    SetStamp(confirm.barrier_stamp, 360 * ms);
    SetStamp(confirm.observation0_cutoff, 400 * ms);
    confirm.selected_zero_final_publish_sequence = 1;
    confirm.adjacent_boundary_final_publish_sequence = 2;
    ASSERT_EQ(Peer::Receive(system, confirm).result, ControlResponse::RESULT_QUEUED);
    tick(21);
    ASSERT_EQ(Peer::Cached(system, 5).result, ControlResponse::RESULT_APPLIED);
    ASSERT_TRUE(Peer::ObservationAuthorized(system));
    ASSERT_FALSE(Peer::PolicyOpen(system));
    auto pending = BaseControlRequest(6);
    pending.operation = ControlRequest::OP_BIND_PENDING_STEP;
    pending.expected_binding_revision = 3;
    pending.pending_step_index = 1;
    pending.pending_source_sequence = 1;
    pending.pending_transition_id = "policy-uuid-first";
    SetStamp(pending.action_barrier_stamp, 450'000'000);
    BindTestRequestToConfiguredBackend(pending, system);
    const auto pending_queued = BackendSystemTestPeer::Receive(system, pending);
    ASSERT_EQ(pending_queued.result, ControlResponse::RESULT_QUEUED)
        << "reason=" << pending_queued.reason_code
        << " revision=" << pending_queued.binding_revision;
    tick(22);
    ASSERT_EQ(BackendSystemTestPeer::Cached(system, 6).result,
              ControlResponse::RESULT_APPLIED);

    const auto admission_ack = BackendSystemTestPeer::Receive(system, pending);

    ASSERT_EQ(admission_ack.result, ControlResponse::RESULT_APPLIED);
    tick(23);
    tick(24);
    Peer::SetSteadyClockNow(system, H - 1);
    safety.admission_token = admission_ack.pending_admission_token;
    safety.header.frame_id = "base_link";
    SetStamp(safety.header.stamp, 460'000'000);
    safety.schema_version = SafetyInput::SCHEMA_VERSION;
    safety.session_id = "native-reset-chain";
    safety.config_hash = std::string(64, 'a');
    safety.ingress_instance_id = 7;
    safety.sample_sequence = 1;
    safety.episode_generation = 3;
    safety.reset_epoch = 4;
    safety.runtime_generation = 4;
    safety.odometry_status = SafetyInput::ODOM_VALID;
    safety.measured_twist = {0.0, 0.0, 0.0};
    safety.admission_state = SafetyInput::ADMISSION_POLICY_OPEN;
    SetStamp(safety.observation0_cutoff, 400'000'000);
    safety.observation0_final_publisher_instance_id = 11;
    safety.observation0_final_publish_sequence = 1;

    Peer::ReceiveSafetyInput(system, safety);
    policy.header.frame_id = "base_link";
    SetStamp(policy.header.stamp, 460'000'000);
    policy.episode_generation = 3;
    policy.reset_epoch = 4;
    policy.runtime_generation = 4;
    policy.step_index = 1;
    policy.transition_id = "policy-uuid-first";
    policy.source = Receipt::SOURCE_POLICY;
    policy.sequence = 1;
    policy.source_instance_id = 22;
    policy.final_publisher_instance_id = 11;
    policy.final_publish_sequence = 3;
    policy.final_command.linear.x = 0.12;
    policy.final_command.angular.z = held_yaw;

    Peer::SetSteadyClockNow(system, H);
    Peer::ReceiveReceipt(system, policy);
    ASSERT_EQ(Peer::NativeIngress(system), (Queue{{3, H}}));
    ASSERT_EQ(Peer::ReceiptQueueSize(system), 0u);
    ASSERT_EQ(Peer::SafetyQueueSize(system), 1u);
    ASSERT_EQ(Peer::ExpectedSafeStopSequence(system), 3u);

    // P3 rồi chín HELD. H lấy từ lịch callback độc lập với gate.
    for (int i = 25; i <= 34; ++i)
    {
      const auto n = io->applied_commands.size();
      const auto post = io->statuses.size();
      Peer::SetSteadyClockNow(system, H + (1 + 10 * (i - 25)) * ms);
      Peer::RunProductionTick(system, ecm, i, (220 + 10 * i) * ms);
      ASSERT_EQ(Peer::FaultFlags(system), 0u) << Peer::FaultReason(system);
      ASSERT_EQ(Peer::CallbackFaultFlags(system), 0u);
      ASSERT_FALSE(Peer::ReceiptGateFaulted(system));
      ASSERT_TRUE(Peer::CapabilityVerified(system));
      ASSERT_TRUE(Peer::MeasurementHealthy(system));
      ASSERT_TRUE(Peer::AdmissionCandidate(system));
      ASSERT_TRUE(Peer::PolicyOpen(system));
      ASSERT_FALSE(Peer::LocalOverride(system));
      ASSERT_EQ(Peer::LastGateReceiptNs(system), H);
      ASSERT_EQ(Peer::NativeSelected(system), 3u);
      ASSERT_EQ(Peer::GateWatermark(system), 3u);
      ASSERT_EQ(Peer::ApplicationHistory(system).size(), 3u);
      ASSERT_EQ(io->statuses.size(), post + 1);
      const auto &state = io->statuses.back();
      ASSERT_EQ(state.physics_iteration, i);
      ASSERT_TRUE(state.coverage_complete && state.contact_source_healthy);
      ASSERT_FALSE(state.contact_active || state.paused || state.actuator_inhibited);
      ASSERT_EQ(state.applied_receipt_valid, i == 25);
      ASSERT_EQ(state.applied_final_publish_sequence, i == 25 ? 3u : 0u);
      ASSERT_EQ(state.applied_physics_iteration, i == 25 ? 25u : 0u);
      ASSERT_EQ(io->applied_commands.size(), n + 1);
      const auto &cmd = io->applied_commands.back();
      ASSERT_DOUBLE_EQ(cmd.linear[0], 0.12);
      ASSERT_EQ(cmd.linear[1], 0.);
      ASSERT_EQ(cmd.linear[2], 0.);
      ASSERT_EQ(cmd.angular, (std::array<double, 3>{0., 0., held_yaw}));
    }
    ASSERT_EQ(Peer::NativeSample(system), 1u);
    ASSERT_EQ(Peer::ExpectedSafeStopSequence(system), 3u);
    ASSERT_TRUE(Peer::NativeIngress(system).empty());
    ASSERT_EQ(Peer::ReceiptQueueSize(system), 0u);
    ASSERT_EQ(Peer::SafetyQueueSize(system), 0u);
  }

  Receipt Next() const
  {
    auto p = policy;
    p.final_publish_sequence = 4;
    SetStamp(p.header.stamp, 560 * ms);
    return p;
  }

  Receipt Stop(std::int64_t stamp = 560 * ms) const
  {
    return SafeStopReceipt(4, 3, 3, 4, stamp);
  }

  void At(std::int64_t dt)
  {
    ASSERT_GE(dt, time);
    time = dt;
    Peer::SetSteadyClockNow(system, H + dt);
  }

  void Send(const Receipt &r, std::int64_t dt)
  {
    At(dt);
    Peer::ReceiveReceipt(system, r);
    inbound.emplace_back(r.final_publish_sequence, H + dt);
  }

  void Close(std::int64_t dt)
  {
    auto close = safety;
    close.sample_sequence = 2;
    close.admission_state = SafetyInput::ADMISSION_INHIBITED;
    close.admission_token.fill(0);
    SetStamp(close.observation0_cutoff, 0);
    close.observation0_final_publisher_instance_id = 0;
    close.observation0_final_publish_sequence = 0;
    SetStamp(close.header.stamp, 560 * ms);
    At(dt);
    Peer::ReceiveSafetyInput(system, close);
    EXPECT_TRUE(Peer::NativeCloseWaiting(system, H + dt));
  }

  void Dump(const char *where, std::size_t start)
  {
    const auto &p = io->statuses.back();
    std::ostringstream out;
    out << "NC|" << where << " dt=" << time << " post=" << p.physics_iteration
        << " sim=" << p.header.stamp.nanosec << " outer=";
    for (const auto &item : Peer::NativeIngress(system))
      out << item.first << "@" << item.second-H << ",";
    out << " gate=" << Peer::ReceiptQueueSize(system) << "/" << Peer::NativeFront(system)
        << " I3=" << Peer::SafetyQueueSize(system) << "/" << Peer::NativeSample(system)
        << " wm=" << Peer::GateWatermark(system) << " last=" << Peer::LastGateReceiptNs(system)-H
        << " wd=" << Peer::GateWatchdogExpired(system, H + time)
        << " sel=" << Peer::NativeSelected(system) << " open=" << Peer::PolicyOpen(system)
        << "/" << Peer::AdmissionCandidate(system)
        << " flags=" << Peer::FaultFlags(system) << "/" << Peer::CallbackFaultFlags(system)
        << " fault=" << Peer::ReceiptGateFaultReason(system) << "/" << Peer::FaultReason(system)
        << " override=" << p.local_zero_override << " apps=" << Peer::ApplicationHistory(system).size()
        << " key=" << p.applied_receipt_valid << "/" << p.applied_final_publisher_instance_id
        << "/" << p.applied_final_publish_sequence << "/" << p.applied_physics_iteration
        << "/" << p.applied_sim_stamp.nanosec << " calls=" << io->applied_commands.size()-start;
    for (; start < io->applied_commands.size(); ++start)
    {
      const auto &cmd = io->applied_commands[start];
      out << " L";
      for (double x : cmd.linear) out << "," << x;
      out << " A";
      for (double x : cmd.angular) out << "," << x;
    }
    std::cout << out.str() << std::endl;
  }

  // key và receive do mỗi ca khai báo trước, không tính từ quyết định gate.
  void Tick(std::int64_t dt, double vx, std::uint64_t key = 0,
            std::int64_t receive = 0, const std::string &fault = "",
            const BodyCommand3D *residual_stop = nullptr)
  {
    At(dt);
    const auto before = io->applied_commands.size();
    const auto posts = io->statuses.size();
    Dump("before", before);
    EXPECT_EQ(Peer::NativeIngress(system), inbound);
    inbound.clear();
    const auto sim = (220 + 10 * ++iteration) * ms;
    Peer::RunProductionTick(system, ecm, iteration, sim);
    Dump("after", before);
    if (residual_stop)
    {
      ASSERT_EQ(io->applied_commands.size(), before + 1);
      EXPECT_EQ(io->applied_commands.back().linear, residual_stop->linear);
      EXPECT_EQ(io->applied_commands.back().angular, residual_stop->angular);
    }
    else EXPECT_TRUE(SingleDelivery(io->applied_commands, before, vx));
    ASSERT_EQ(io->statuses.size(), posts + 1);
    const auto &p = io->statuses.back();
    EXPECT_EQ(p.physics_iteration, static_cast<std::uint64_t>(iteration));
    EXPECT_EQ(p.header.stamp.sec, 0);
    EXPECT_EQ(p.header.stamp.nanosec, sim);
    EXPECT_EQ(p.applied_receipt_valid, key != 0);
    EXPECT_EQ(p.applied_final_publish_sequence, key);
    EXPECT_EQ(p.applied_final_publisher_instance_id, key ? 11u : 0u);
    EXPECT_EQ(p.applied_physics_iteration, key ? iteration : 0);
    EXPECT_EQ(p.applied_sim_stamp.sec, 0);
    EXPECT_EQ(p.applied_sim_stamp.nanosec, key ? sim : 0);
    EXPECT_EQ(p.local_zero_override, !key && vx == 0.);
    EXPECT_EQ(p.actuator_inhibited, vx == 0.);
    EXPECT_EQ(Peer::ReceiptGateFaultReason(system), fault);
    EXPECT_EQ(p.fault_flags == 0, fault.empty());
    EXPECT_EQ(Peer::CallbackFaultFlags(system), 0u);
    EXPECT_EQ(Peer::PolicyOpen(system), vx != 0.);
    if (key)
    {
      ++apps;
      expected_watermark = key;
      expected_last = receive;
    }
    EXPECT_EQ(Peer::NativeSelected(system), expected_watermark);
    EXPECT_EQ(Peer::GateWatermark(system), expected_watermark);
    EXPECT_EQ(Peer::LastGateReceiptNs(system), H + expected_last);
    EXPECT_EQ(Peer::ApplicationHistory(system).size(), apps);
  }

  void FaultTick(std::int64_t dt, const std::string &fault)
  {
    Tick(dt, 0., 0, 0, fault);
    EXPECT_TRUE(Peer::ReceiptGateFaulted(system));
    EXPECT_TRUE(Peer::GateWatchdogExpired(system, H + dt));
  }

  void Drained()
  {
    EXPECT_TRUE(Peer::NativeIngress(system).empty());
    EXPECT_EQ(Peer::ReceiptQueueSize(system), 0u);
    EXPECT_EQ(Peer::SafetyQueueSize(system), 0u);
  }
};

void PrefixStop(int count, bool close, std::int64_t target)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  for (int i = 0; i < count; ++i) f.Send(f.policy, 94 * ms + i);
  if (close) f.Close(95 * ms);
  f.Send(f.Stop(), 96 * ms);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 0u);
  f.Tick(target, 0.);
  EXPECT_EQ(Peer::NativeFront(f.system), 4u);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 1u);
  EXPECT_EQ(Peer::SafetyQueueSize(f.system), close ? 1u : 0u);
  EXPECT_FALSE(Peer::GateWatchdogExpired(f.system, H + target));
  f.Tick(target + 10 * ms, 0., 4, 96 * ms);
  f.Drained();
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 4u);
  f.Tick(target + 20 * ms, 0.);
}

void InvalidStop(int field, const std::string &why)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  auto r = f.Stop();
  switch (field)
  {
    case 0: ++r.source_instance_id; break;
    case 1: ++r.sequence; break;
    case 2: ++r.final_publish_sequence; break;
    case 3: r.final_command.linear.x = 0.03; break;
  }
  f.Send(r, 96 * ms);
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 1u);
  f.At(101 * ms);
  EXPECT_TRUE(Peer::GateWatchdogExpired(f.system, H + 101 * ms));
  f.FaultTick(109 * ms, why);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 3u);
  f.Drained();
}

void WaitingStop(bool duplicate, bool chain)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  if (duplicate) f.Send(f.policy, 94 * ms);
  f.Send(f.Stop(590 * ms), 96 * ms);
  if (chain) f.Send(SafeStopReceipt(5, 4, 3, 4, 600 * ms), 97 * ms);
  for (int i = 0; i < 2; ++i)
  {
    f.Tick((101 + 10 * i) * ms, 0.);
    EXPECT_EQ(Peer::NativeFront(f.system), 4u);
    EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 3u);
    EXPECT_FALSE(Peer::GateWatchdogExpired(f.system, H + f.time));
  }
  f.Tick(121 * ms, 0., 4, 96 * ms);
  if (chain) f.Tick(131 * ms, 0., 5, 97 * ms);
  f.Drained();
  f.Tick(141 * ms, 0.);
}
}  // namespace

TEST(NC01Backend, TwoDuplicates) { PrefixStop(2, false, 101 * ms); }
TEST(NC01Backend, TwoDuplicatesClose) { PrefixStop(2, true, 101 * ms); }
TEST(NC01Backend, FullPrefix) { PrefixStop(127, false, 101 * ms); }
TEST(NC01Backend, PrefixInTime) { PrefixStop(3, true, 99 * ms); }
TEST(NC01Backend, OneClose) { PrefixStop(1, true, 101 * ms); }
TEST(NC01Backend, OneOpen) { PrefixStop(1, false, 101 * ms); }
TEST(NC01Backend, EdgeMinus) { PrefixStop(1, true, 100 * ms - 1); }
TEST(NC01Backend, EdgeEqual) { PrefixStop(1, true, 100 * ms); }
TEST(NC01Backend, EdgePlus) { PrefixStop(1, true, 100 * ms + 1); }
TEST(NC01Backend, WrongSource) { InvalidStop(0, "safe_stop_identity_mismatch"); }
TEST(NC01Backend, WrongCounter) { InvalidStop(1, "safe_stop_source_sequence_gap"); }
TEST(NC01Backend, FinalGap) { InvalidStop(2, "final_publication_sequence_gap"); }
TEST(NC01Backend, NonzeroStop) { InvalidStop(3, "safe_stop_identity_mismatch"); }
TEST(NC01Backend, Future) { WaitingStop(false, false); }
TEST(NC01Backend, DuplicateFuture) { WaitingStop(true, false); }
TEST(NC01Backend, ZeroChain) { WaitingStop(true, true); }

TEST(NC01Backend, ReplayStop)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(SafeStopReceipt(2, 2, 3, 4, 410 * ms), 94 * ms);
  f.Send(f.Stop(), 96 * ms);
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::NativeFront(f.system), 4u);
  f.Tick(109 * ms, 0., 4, 96 * ms);
  f.Drained();
}

TEST(NC01Backend, ReplayOnly)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(SafeStopReceipt(2, 2, 3, 4, 410 * ms), 94 * ms);
  f.Tick(99 * ms, 0.12);
  f.FaultTick(109 * ms, "actuator_watchdog_expired");
}

TEST(NC01Backend, DuplicateConflictStop)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  auto p = f.policy;
  p.final_command.angular.z = 0.1;
  f.Send(p, 95 * ms);
  f.Send(f.Stop(), 96 * ms);
  f.FaultTick(101 * ms, "publication_key_content_conflict");
  f.FaultTick(111 * ms, "publication_key_content_conflict");
}

TEST(NC01Backend, BarrierThenGap)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  auto bind = BaseControlRequest(7);
  bind.operation = ControlRequest::OP_BIND_PENDING_STEP;
  bind.expected_binding_revision = 4;
  bind.pending_step_index = bind.pending_source_sequence = 2;
  bind.pending_transition_id = "policy-uuid-second";
  SetStamp(bind.action_barrier_stamp, 550 * ms);
  BindTestRequestToConfiguredBackend(bind, f.system);
  f.At(92 * ms);
  ASSERT_EQ(Peer::Receive(f.system, bind).result, ControlResponse::RESULT_QUEUED);
  auto p = f.Next();
  p.sequence = p.step_index = 2;
  p.transition_id = bind.pending_transition_id;
  SetStamp(p.header.stamp, 550 * ms);
  f.Send(p, 94 * ms);
  f.Send(SafeStopReceipt(5, 3, 3, 4, 560 * ms), 96 * ms);
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::Cached(f.system, 7).result, ControlResponse::RESULT_APPLIED);
  EXPECT_EQ(Peer::NativeFront(f.system), 5u);
  f.FaultTick(109 * ms, "final_publication_sequence_gap");
}

TEST(NC01Backend, DuplicateNewStop)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  f.Send(f.Next(), 95 * ms);
  f.Send(SafeStopReceipt(5, 3, 3, 4, 560 * ms), 96 * ms);
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::NativeFront(f.system), 4u);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 2u);
  f.FaultTick(109 * ms, "safe_stop_cancelled_queued_policy_before_apply");
}

TEST(NC01Backend, DuplicateCloseInTime)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  f.Close(95 * ms);
  // Đối chứng hành vi hoãn I3 hiện hành, không phê duyệt quy tắc mới.
  f.Tick(99 * ms, 0.12);
  EXPECT_EQ(Peer::SafetyQueueSize(f.system), 1u);
  f.Tick(100 * ms, 0.);
  EXPECT_EQ(Peer::NativeSample(f.system), 2u);
  f.Drained();
}

TEST(NC01Backend, CloseOnly)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Close(95 * ms);
  f.Tick(99 * ms, 0.);
  f.Tick(100 * ms, 0.);
  f.Drained();
}

TEST(NC01Backend, DuplicateOnly)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  f.Tick(99 * ms, 0.12);
  f.Tick(100 * ms, 0.12);
  f.FaultTick(101 * ms, "actuator_watchdog_expired");
}

TEST(NC01Backend, Empty)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Tick(99 * ms, 0.12);
  f.Tick(100 * ms, 0.12);
}

TEST(NC01Backend, StopAfterSwap)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  int hits = 0;
  Peer::SetReceiptTimingObserver(f.system, [&](const auto &timing) {
    ++hits;
    EXPECT_EQ(timing[0], H + 94 * ms);
    EXPECT_TRUE(Peer::NativeIngress(f.system).empty());
    EXPECT_EQ(Peer::NativeFront(f.system), 3u);
    if (hits == 1) f.Send(f.Stop(), 99 * ms);
  });
  f.Tick(99 * ms, 0.12);
  Peer::SetReceiptTimingObserver(f.system, [](const auto &) {});
  EXPECT_EQ(hits, 1);
  EXPECT_EQ(Peer::NativeIngress(f.system), (NC01Run::Queue{{4, H + 99 * ms}}));
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 0u);
  f.Tick(109 * ms, 0., 4, 99 * ms);
  f.Drained();
}

TEST(NC01Backend, StopBeforeSwap)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  f.Send(f.Stop(), 99 * ms);
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::NativeFront(f.system), 4u);
  f.Tick(109 * ms, 0., 4, 99 * ms);
  f.Drained();
}

TEST(NC01Backend, NewClose)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.Next(), 94 * ms);
  f.Close(95 * ms);
  f.Tick(99 * ms, 0.12, 4, 94 * ms);
  EXPECT_EQ(Peer::SafetyQueueSize(f.system), 1u);
  f.Tick(109 * ms, 0.);
  f.Drained();
}

TEST(NC01Backend, CloseNew)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Close(94 * ms);
  f.Send(f.Next(), 95 * ms);
  f.FaultTick(99 * ms, "policy_admission_revoked");
  f.FaultTick(109 * ms, "policy_admission_revoked");
}

TEST(NC01Backend, NewCloseStop)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.Next(), 94 * ms);
  f.Close(95 * ms);
  f.Send(SafeStopReceipt(5, 3, 3, 4, 560 * ms), 96 * ms);
  f.FaultTick(99 * ms, "safe_stop_cancelled_queued_policy_before_apply");
  f.FaultTick(109 * ms, "safe_stop_cancelled_queued_policy_before_apply");
}

TEST(NC01Backend, NewOnly)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.Next(), 94 * ms);
  f.Tick(99 * ms, 0.12, 4, 94 * ms);
  f.Tick(109 * ms, 0.12);
}

TEST(NC01Backend, StopWithResidualVelocity)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  const auto base = Peer::RobotBaseLink(f.ecm);
  ASSERT_NE(base, gz::sim::kNullEntity);
  ASSERT_TRUE(f.ecm.SetComponentData<gz::sim::components::WorldLinearVelocity>(
      base, gz::math::Vector3d(0., 0., 0.02)));
  ASSERT_TRUE(f.ecm.SetComponentData<gz::sim::components::WorldAngularVelocity>(
      base, gz::math::Vector3d(0.03, -0.04, 0.)));
  f.Send(f.Stop(), 96 * ms);
  const BodyCommand3D stop{{0., 0., 0.02}, {0.03, -0.04, 0.}};
  f.Tick(99 * ms, 0., 4, 96 * ms, "", &stop);
  f.Tick(109 * ms, 0.);
}

TEST(NC01Backend, DetectorOnly)
{
  const BodyCommand3D z{};
  auto x = z;
  x.linear[0] = 0.12;
  auto a = z;
  a.angular[2] = 0.01;
  EXPECT_FALSE(SingleDelivery({}, 0, 0.));
  EXPECT_TRUE(SingleDelivery({z}, 0, 0.));
  EXPECT_FALSE(SingleDelivery({x}, 0, 0.));
  EXPECT_TRUE(SingleDelivery({x}, 0, 0.12));
  EXPECT_FALSE(SingleDelivery({x, z}, 0, 0.));
  EXPECT_TRUE(SingleDelivery({x, z}, 1, 0.));
  EXPECT_FALSE(SingleDelivery({a}, 0, 0.));
}

namespace
{
// Gate có thể nhận P4 trong khi Post không có application.
// Chỉ xác nhận STOP khi đến lượt theo FIFO.
void NewBeforeStop(int variant)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.Next(), 94 * ms);
  auto p = SafeStopReceipt(5, 3, 3, 4, 560 * ms);
  switch (variant)
  {
    case 0: SetStamp(p.header.stamp, 580 * ms); break;
    case 1: ++p.source_instance_id; break;
    case 2: ++p.sequence; break;
    case 3: p.final_command.angular.z = 0.1; break;
  }
  f.Send(p, 96 * ms);
  // P4 mới có thứ tự và quyền đúng. STOP chưa hợp lệ để hủy tại R235.
  // Đây chỉ là biến kỳ vọng của test, không can thiệp trạng thái Backend.
  f.expected_watermark = 4;
  f.expected_last = 94 * ms;
  f.Tick(99 * ms, 0.);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 3u);
  EXPECT_EQ(Peer::NativeFront(f.system), 5u);
  if (variant == 0)
  {
    f.Tick(109 * ms, 0., 5, 96 * ms);
    EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 4u);
    f.Tick(119 * ms, 0.);
  }
  else
  {
    f.FaultTick(109 * ms, variant == 2 ? "safe_stop_source_sequence_gap"
                                      : "safe_stop_identity_mismatch");
    EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 3u);
  }
  f.Drained();
}
}  // namespace

TEST(NC01Backend, NewFuture) { NewBeforeStop(0); }
TEST(NC01Backend, NewBadSource) { NewBeforeStop(1); }
TEST(NC01Backend, NewBadCounter) { NewBeforeStop(2); }
TEST(NC01Backend, NewNonzeroStop) { NewBeforeStop(3); }

TEST(NC01Backend, RepeatedFutureStop)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  f.Send(f.policy, 94 * ms);
  const auto stop = f.Stop(590 * ms);
  f.Send(stop, 96 * ms);
  f.Send(stop, 97 * ms);
  f.Tick(101 * ms, 0.);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 2u);
  f.Tick(111 * ms, 0.);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 2u);
  f.Tick(121 * ms, 0., 4, 96 * ms);
  f.Tick(131 * ms, 0.);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 4u);
  f.Drained();
}

namespace
{
// Chỉ thu nội dung thông báo do Backend phát trong tick đang xét.
struct GateMessagesR1
{
  std::ostringstream data;
  std::ostream &stream = gz::common::Console::msg;
  std::streambuf *old = stream.rdbuf(data.rdbuf());
  ~GateMessagesR1() { stream.rdbuf(old); }

  std::string FieldLine(const std::string &tag) const
  {
    const auto s = data.str();
    const auto pos = s.find(tag);
    if (pos == std::string::npos) return {};
    const auto line = s.substr(pos, s.find('\n', pos) - pos);
    std::cout << "R1_DIAG " << line << std::endl;
    return line;
  }
};

void StopChainR1(int copies, bool p5, bool young = false, bool tail = false)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  auto &s = f.system;
  const auto four = f.Stop(580*ms);
  const auto five = SafeStopReceipt(5, 4, 3, 4, 580*ms);
  f.Send(four, 96*ms);
  for (int i = 0; i < copies; ++i) f.Send(four, (young ? 180 : 97)*ms + i);
  if (p5) f.Send(five, 190*ms);
  if (tail) f.Send(five, 190*ms+1);
  ASSERT_EQ(Peer::NativeIngress(s), f.inbound);
  EXPECT_EQ(Peer::ReceiptQueueSize(s), 0u);
  EXPECT_EQ(Peer::SafetyQueueSize(s), 0u);
  f.Tick(191*ms, 0.);
  EXPECT_TRUE(Peer::NativeIngress(s).empty());
  EXPECT_EQ(Peer::ReceiptQueueSize(s), 1u + copies + p5 + tail);
  EXPECT_EQ(Peer::NativeFront(s), 4u);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(s), 3u);
  EXPECT_FALSE(Peer::GateWatchdogExpired(s, H+191*ms));
  ASSERT_FALSE(Peer::ReceiptGateFaulted(s));
  f.At(201*ms);
  const auto start = f.io->applied_commands.size();
  const auto posts = f.io->statuses.size();
  f.Dump("before36", start);
  std::string result, invalidated;
  {
    GateMessagesR1 log;
    Peer::RunProductionTick(s, f.ecm, ++f.iteration, 580*ms);
    result = log.FieldLine("B23_RECEIPT_GATE_RESULT");
    invalidated = log.FieldLine("B23_WATCHDOG_INVALIDATED");
  }
  f.Dump("after36", start);
  std::cout << "R1_NEXT " << Peer::ExpectedSafeStopSequence(s) << std::endl;
  EXPECT_NE(result.find("reason=accepted_once"), std::string::npos);
  EXPECT_NE(result.find("key=4 source=4 source_sequence=3"), std::string::npos);
  EXPECT_EQ(Peer::ReceiptGateFaultReason(s), p5 ? "" : "actuator_watchdog_expired");
  EXPECT_EQ(invalidated.empty(), p5);
  EXPECT_EQ(Peer::GateWatchdogExpired(s, H+201*ms), !p5);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(s), 4u);
  EXPECT_EQ(Peer::GateWatermark(s), 4u);
  EXPECT_EQ(Peer::LastGateReceiptNs(s), H+96*ms);
  EXPECT_EQ(Peer::NativeSelected(s), 4u);
  EXPECT_FALSE(Peer::PolicyOpen(s));
  EXPECT_FALSE(Peer::AdmissionCandidate(s));
  EXPECT_EQ(Peer::FaultFlags(s), p5 ? 0u : BackendState::FAULT_COMMAND_STALE);
  EXPECT_EQ(Peer::CallbackFaultFlags(s), 0u);
  EXPECT_EQ(Peer::ReceiptQueueSize(s), p5 ? copies+1u+tail : 0u);
  EXPECT_TRUE(SingleDelivery(f.io->applied_commands, start, 0.));
  EXPECT_EQ(Peer::ApplicationHistory(s).size(), p5 ? 4u : 3u);
  ASSERT_EQ(f.io->statuses.size(), posts+1);
  const auto &post = f.io->statuses.back();
  EXPECT_EQ(post.physics_iteration, 36u);
  EXPECT_EQ(post.header.stamp.nanosec, 580*ms);
  EXPECT_EQ(post.local_zero_override, !p5);
  EXPECT_EQ(post.applied_receipt_valid, p5);
  EXPECT_EQ(post.applied_final_publisher_instance_id, p5 ? 11u : 0u);
  EXPECT_EQ(post.applied_final_publish_sequence, p5 ? 4u : 0u);
  EXPECT_EQ(post.applied_physics_iteration, p5 ? 36u : 0u);
  EXPECT_EQ(post.applied_sim_stamp.sec, 0);
  EXPECT_EQ(post.applied_sim_stamp.nanosec, p5 ? 580*ms : 0);
  if (!p5)
  {
    EXPECT_NE(invalidated.find("front_key=4 "), std::string::npos);
    EXPECT_TRUE(Peer::ReceiptGateFaulted(s));
    f.Drained();
    return;
  }
  ASSERT_FALSE(Peer::ReceiptGateFaulted(s));
  // Chỉ cập nhật các giá trị kỳ vọng của fixture.
  f.expected_watermark = 4;
  f.expected_last = 96*ms;
  f.apps = 4;
  if (copies)
  {
    EXPECT_EQ(Peer::NativeFront(s), 4u);
    f.Tick(211*ms, 0.);
    EXPECT_EQ(Peer::ExpectedSafeStopSequence(s), 4u);
    EXPECT_EQ(Peer::ReceiptQueueSize(s), 1u+tail);
  }
  EXPECT_EQ(Peer::NativeFront(s), 5u);
  const auto when = (copies ? 221 : 211)*ms;
  f.Tick(when, 0., 5, 190*ms);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(s), 5u);
  f.Tick(when+10*ms, 0.);
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(s), 5u);
  EXPECT_FALSE(Peer::GateWatchdogExpired(s, H+when+10*ms));
  f.Drained();
}

void DiagnosticR1(bool prefix, bool changed)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  const auto p2 = SafeStopReceipt(2, 2, 3, 4, 410*ms + (changed ? 1 : 0));
  if (prefix) f.Send(f.policy, 94*ms);
  f.Send(p2, 95*ms);
  f.Send(f.Stop(), 96*ms);
  EXPECT_EQ(Peer::NativeIngress(f.system), f.inbound);
  EXPECT_EQ(Peer::ReceiptQueueSize(f.system), 0u);
  const std::string reason = "publication_key_content_conflict";
  {
    GateMessagesR1 log;
    if (changed) f.FaultTick(99*ms, reason);
    else f.Tick(99*ms, 0.);
    const auto msg = log.FieldLine("B23_RECEIPT_GATE_RESULT");
    EXPECT_TRUE(log.FieldLine("B23_WATCHDOG_INVALIDATED").empty());
    if (changed)
    {
      EXPECT_NE(msg.find("reason="+reason+" "), std::string::npos);
      EXPECT_NE(msg.find("key=2 source=4 source_sequence=2"), std::string::npos);
    }
    else EXPECT_EQ(msg.find(reason), std::string::npos);
  }
  EXPECT_EQ(Peer::ExpectedSafeStopSequence(f.system), 3u);
  if (changed)
  {
    EXPECT_EQ(Peer::FaultReason(f.system), reason);
    f.FaultTick(109*ms, reason);
    EXPECT_EQ(Peer::FaultReason(f.system), reason);
  }
  else
  {
    EXPECT_EQ(Peer::NativeFront(f.system), 4u);
    f.Tick(109*ms, 0., 4, 96*ms);
    f.Tick(119*ms, 0.);
  }
  f.Drained();
}
}

TEST(NC01R1Backend, Chain) { StopChainR1(1, true); }
TEST(NC01R1Backend, NoDuplicate) { StopChainR1(0, true); }
TEST(NC01R1Backend, Many) { StopChainR1(5, true, false, true); }
TEST(NC01R1Backend, Missing5) { StopChainR1(1, false); }
TEST(NC01R1Backend, YoungCopy) { StopChainR1(1, false, true); }
TEST(NC01R1Backend, TwoKeys) { DiagnosticR1(true, true); }
TEST(NC01R1Backend, FrontConflict) { DiagnosticR1(false, true); }
TEST(NC01R1Backend, ExactReplay) { DiagnosticR1(true, false); }

namespace
{
enum class Route03 { Held, Duplicate, New, Angle, Stop, QueuedStop };

void Check03(Route03 route, const std::string &point = "", bool replay = false)
{
  using Vec = std::array<double, 3>;
  using Axis = std::pair<bool, Vec>;
  std::vector<Axis> axes;
  axes.reserve(8);
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  auto &s = f.system;
  const auto h = Peer::LastGateReceiptNs(s);
  ASSERT_EQ(h, H);
  ASSERT_EQ(Peer::Cached(s, 6).result, ControlResponse::RESULT_APPLIED);
  ASSERT_EQ(Peer::GateWatermark(s), 3u);
  ASSERT_TRUE(Peer::PolicyOpen(s));
  ASSERT_EQ(Peer::ApplicationHistory(s).size(), 3u);
  const bool split = route == Route03::Angle;
  const bool fresh = split || route == Route03::New;
  const bool queued = route == Route03::QueuedStop;
  const bool stop = queued || route == Route03::Stop;
  const bool conflict = !point.empty() && !replay;
  const bool early = point == "before_exchange" || point == "before_stop";
  const bool completed = point == "written" || point == "staged";
  const bool partial = point == "between";
  const auto invalid = BackendState::FAULT_COMMAND_INVALID;
  const auto n0 = f.io->applied_commands.size();
  auto n6 = BaseControlRequest(6);
  n6.operation = ControlRequest::OP_BIND_PENDING_STEP;
  n6.expected_binding_revision = replay ? 3 : 4;
  n6.pending_step_index = 1;
  n6.pending_source_sequence = 1;
  n6.pending_transition_id = "policy-uuid-first";
  SetStamp(n6.action_barrier_stamp, 450'000'000);
  BindTestRequestToConfiguredBackend(n6, s);
  if (split)
    Peer::NC03Split(s, [&](bool angular, const Vec &v) { axes.emplace_back(angular, v); });
  int injections = 0;
  int tick = 35;
  auto event = [&](const char *where) {
    const auto slots = Peer::NC03Slots(s);
    std::cout << "NC3 " << tick << " " << where << " flags=" << Peer::FaultFlags(s)
        << "/" << Peer::CallbackFaultFlags(s) << " wm=" << Peer::GateWatermark(s)
        << " selected=" << Peer::NativeSelected(s) << " pending=" << Peer::NC03Pending(s)
        << " slots=" << slots.first << "/" << slots.second << " policy="
        << Peer::PolicyOpen(s) << "/" << Peer::AdmissionCandidate(s)
        << " calls=" << f.io->applied_commands.size()-n0 << "/" << axes.size() << std::endl;
    if (tick != 35 || point != where) return;
    ++injections;
    // Hold PreUpdate at a boundary outside all locks. The worker must return
    // from the real callback before the next action. No clock or sleep races.
    const auto update_thread = std::this_thread::get_id();
    auto worker = std::async(std::launch::async, [&]() {
      return std::make_pair(Peer::Receive(s, n6), std::this_thread::get_id());
    });
    if (worker.wait_for(std::chrono::seconds(2)) != std::future_status::ready)
    {
      std::cerr << "NC3 callback progress timeout" << std::endl;
      std::_Exit(124);  // A blocked worker cannot safely outlive this fixture.
    }
    const auto response = worker.get();
    EXPECT_NE(update_thread, response.second);
    const auto &reply = response.first;
    std::cout << "NC3 callback N6 rev=" << n6.expected_binding_revision
        << " at=" << h+f.time << " result=" << unsigned(reply.result) << "/"
        << unsigned(reply.reason_code) << " published=" << Peer::CallbackFaultFlags(s)
        << " after=" << f.io->applied_commands.size()-n0 << "/" << axes.size() << std::endl;
    EXPECT_EQ(reply.result, replay ? ControlResponse::RESULT_APPLIED : ControlResponse::RESULT_FAULTED);
    if (conflict) EXPECT_EQ(reply.reason_code, ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT);
    EXPECT_EQ(Peer::CallbackFaultFlags(s), conflict ? invalid : 0u);
    EXPECT_EQ(Peer::Cached(s, 6).result, ControlResponse::RESULT_APPLIED);
    EXPECT_EQ(f.io->applied_commands.size()-n0, !split && completed ? 1u : 0u);
    EXPECT_EQ(axes.size(), partial ? 1u : (split && completed ? 2u : 0u));
    EXPECT_EQ(Peer::NC03Pending(s), point == "staged" ? 4u : 0u);
    if (point == "before_first" && !stop) EXPECT_TRUE(Peer::PolicyOpen(s));
    if (point == "after_gate" && fresh) EXPECT_EQ(Peer::GateWatermark(s), 4u);
  };
  Peer::NC03Observe(s, event);
  if (point == "before_stop")
  {
    f.At(92*ms);
    event("before_stop");
  }
  if (queued || route == Route03::Duplicate) f.Send(f.policy, 92*ms);
  if (stop) f.Send(f.Stop(), 93*ms);
  if (fresh)
  {
    auto next = f.Next();
    if (split) next.final_command.angular.z = 0.2;
    f.Send(next, 93*ms);
  }
  ASSERT_EQ(Peer::NativeIngress(s), f.inbound);
  ASSERT_EQ(Peer::ReceiptQueueSize(s), 0u);
  const Vec x{0.12, 0., 0.}, yaw{0., 0., 0.2}, zero{};
  std::size_t published_posts = 0;
  for (; tick <= 36; ++tick)
  {
    const bool first = tick == 35;
    const auto dt = (first ? 95 : 99)*ms;
    const auto sim = (first ? 570 : 580)*ms;
    f.At(dt);
    const auto start = f.io->applied_commands.size();
    const auto a0 = axes.size(), posts = f.io->statuses.size();
    EXPECT_FALSE(Peer::GateWatchdogExpired(s, h+dt));
    f.Dump("before03", start);
    Peer::RunProductionTick(s, f.ecm, tick, sim);
    f.Dump("after03", start);
    for (std::size_t i = a0; i < axes.size(); ++i)
      std::cout << "NC3 " << tick << (axes[i].first ? " A" : " L") << ","
          << axes[i].second[0] << "," << axes[i].second[1] << "," << axes[i].second[2] << std::endl;
    ASSERT_EQ(f.io->statuses.size(), posts+1);
    const auto &post = f.io->statuses.back();
    const bool motion = !stop && (!conflict || (first && completed));
    if (split)
    {
      std::vector<Axis> expected;
      if (first && partial) expected.emplace_back(false, x);
      expected.emplace_back(false, motion ? x : zero);
      expected.emplace_back(true, motion ? yaw : zero);
      EXPECT_EQ(std::vector<Axis>(axes.begin()+a0, axes.end()), expected);
      EXPECT_EQ(f.io->applied_commands.size(), start);
    }
    else EXPECT_TRUE(SingleDelivery(f.io->applied_commands, start, motion ? 0.12 : 0.));
    EXPECT_TRUE(Peer::NativeIngress(s).empty());
    EXPECT_EQ(Peer::ReceiptQueueSize(s), first && queued ? 1u : 0u);
    EXPECT_FALSE(Peer::GateWatchdogExpired(s, h+dt));
    const bool accepted = fresh || (stop && (!queued || !first));
    EXPECT_EQ(Peer::LastGateReceiptNs(s), h+(accepted ? 93*ms : 0));
    EXPECT_EQ(Peer::GateWatermark(s), accepted ? 4u : 3u);
    EXPECT_EQ(Peer::NativeSelected(s), accepted ? 4u : 3u);
    EXPECT_EQ(Peer::CallbackFaultFlags(s), first && conflict && !early ? invalid : 0u);
    EXPECT_EQ(Peer::FaultFlags(s), conflict && (!first || early) ? invalid : 0u);
    EXPECT_EQ(Peer::FaultReason(s), conflict && (!first || early) ?
        "ros_callback_queue_or_context_fault" : "");
    EXPECT_TRUE(Peer::ReceiptGateFaultReason(s).empty());
    EXPECT_EQ(post.physics_iteration, static_cast<std::uint64_t>(tick));
    EXPECT_EQ(post.header.stamp.nanosec, sim);
    EXPECT_FALSE(post.contact_active || post.paused);
    EXPECT_TRUE(Peer::MeasurementHealthy(s));
    EXPECT_EQ(Peer::NC03Pending(s), 0u);
    // After both writes return, record staging separately from physical history.
    // No canonical choice between completion and staging is imposed here.
    const bool ambiguous = completed && point == "written";
    const bool applied = (fresh && (!conflict || completed)) || (stop && !queued && !early);
    const bool valid = first && applied;
    if (!ambiguous || !first) EXPECT_EQ(post.applied_receipt_valid, valid);
    if (post.applied_receipt_valid) ++published_posts;
    EXPECT_EQ(Peer::ApplicationHistory(s).size(), 3u + published_posts);
    if (!ambiguous) EXPECT_EQ(Peer::ApplicationHistory(s).size(), applied ? 4u : 3u);
    EXPECT_EQ(post.applied_final_publish_sequence, post.applied_receipt_valid ? 4u : 0u);
    EXPECT_EQ(post.applied_final_publisher_instance_id, post.applied_receipt_valid ? 11u : 0u);
    EXPECT_EQ(post.applied_physics_iteration, post.applied_receipt_valid ? tick : 0);
    EXPECT_EQ(post.applied_sim_stamp.nanosec, post.applied_receipt_valid ? sim : 0);
    if (!completed || !first)
    {
      EXPECT_EQ(Peer::PolicyOpen(s), motion);
      EXPECT_EQ(post.actuator_inhibited, !motion);
      EXPECT_EQ(post.local_zero_override, !motion && !valid);
    }
  }
  EXPECT_EQ(injections, point.empty() ? 0 : 1);
  Peer::NC03Observe(s, {});
}
}  // namespace

TEST(NC03, Held) { Check03(Route03::Held); }
TEST(NC03, New) { Check03(Route03::New); }
TEST(NC03, DuplicateControl) { Check03(Route03::Duplicate); }
TEST(NC03, BeforeExchange) { Check03(Route03::Held, "before_exchange"); }
TEST(NC03, AfterExchange) { Check03(Route03::Held, "after_exchange"); }
TEST(NC03, AfterExchangeDup) { Check03(Route03::Duplicate, "after_exchange"); }
TEST(NC03, NewAfterExchange) { Check03(Route03::New, "after_exchange"); }
TEST(NC03, HeldAfterGate) { Check03(Route03::Held, "after_gate"); }
TEST(NC03, NewAfterGate) { Check03(Route03::New, "after_gate"); }
TEST(NC03, HeldBeforeFirst) { Check03(Route03::Held, "before_first"); }
TEST(NC03, NewBeforeFirst) { Check03(Route03::New, "before_first"); }
TEST(NC03, MonolithicReturned) { Check03(Route03::New, "written"); }
TEST(NC03, AngleClean) { Check03(Route03::Angle); }
TEST(NC03, AngleBeforeFirst) { Check03(Route03::Angle, "before_first"); }
TEST(NC03, BetweenAxes) { Check03(Route03::Angle, "between"); }
TEST(NC03, AfterAxes) { Check03(Route03::Angle, "written"); }
TEST(NC03, AfterStage) { Check03(Route03::Angle, "staged"); }
TEST(NC03, ExactN6) { Check03(Route03::Held, "before_first", true); }
TEST(NC03, ExactN6New) { Check03(Route03::New, "after_exchange", true); }
TEST(NC03, ConflictThenStop) { Check03(Route03::Stop, "before_stop"); }
TEST(NC03, StopThenConflict) { Check03(Route03::Stop, "before_exchange"); }
TEST(NC03, StopAfterExchange) { Check03(Route03::Stop, "after_exchange"); }
TEST(NC03, StopBeforeWrite) { Check03(Route03::Stop, "before_first"); }
TEST(NC03, QueuedStopConflict) { Check03(Route03::QueuedStop, "after_gate"); }

namespace
{
enum class CutR1 { Before, Linear, Reenter, Angular, Written, Staged, BeforePost, Clean, AtLinear, AtAngular, Snapshot, GapL, GapA };

// AD-01 chỉ xét bốn lịch đã khóa. Một dòng ứng với một điểm quan sát
// đồng bộ. Word không mã hóa trục hoặc key. Đối chiếu thêm receipt của
// fixture và thứ tự vào WriteAxis, CAS thành công, công bố lỗi, setter.
using OracleVec = std::array<double, 3>;
struct OracleEvent
{
  std::string point;
  std::uint64_t word, publisher, sequence;
  OracleVec value{};
  bool operator==(const OracleEvent &e) const
  {
    return point == e.point && word == e.word && publisher == e.publisher &&
           sequence == e.sequence && value == e.value;
  }
};
using OracleTrace = std::vector<OracleEvent>;

OracleTrace Schedule35(bool fresh, bool angular)
{
  constexpr std::uint64_t g = 1ULL << 32, fault = BackendState::FAULT_COMMAND_INVALID;
  const std::uint64_t k = fresh ? 4 : 3;
  const OracleVec x{.12, 0., 0.}, yaw{0., 0., .2};
  if (angular)
    return {{"linear", 0, 11, k}, {"read_L", g, 11, k}, {"L", g, 11, k, x},
            {"angular", 0, 11, k}, {"read_A", g, 11, k}, {"F", g | fault, 11, k},
            {"A", g | fault, 11, k, yaw}};
  return {{"linear", 0, 11, k}, {"read_L", g, 11, k}, {"F", g | fault, 11, k},
          {"L", g | fault, 11, k, x}, {"linear", fault, 11, k}, {"L", fault, 11, k},
          {"angular", fault, 11, k}, {"A", fault, 11, k}};
}

bool MatchesSchedule(const OracleTrace &trace, bool fresh, bool angular, int tick)
{
  if (tick == 35) return trace == Schedule35(fresh, angular);
  const std::uint64_t k = fresh ? 4 : 3;
  return tick == 36 && trace == OracleTrace{
      {"linear", 0, 11, k}, {"L", 0, 11, k}, {"angular", 0, 11, k}, {"A", 0, 11, k}};
}

void CheckOracleReceipt(const ReceiptFacts *r, bool fresh)
{
  ASSERT_NE(r, nullptr);
  EXPECT_EQ(r->session_id, "native-reset-chain");
  EXPECT_EQ(r->config_hash, std::string(64, 'a'));
  EXPECT_EQ(r->key.publisher_instance_id, 11u);
  EXPECT_EQ(r->key.publish_sequence, fresh ? 4u : 3u);
  EXPECT_EQ(r->source, Receipt::SOURCE_POLICY);
  EXPECT_EQ(r->source_instance_id, 22u);
  EXPECT_EQ(r->sequence, 1u);
  EXPECT_EQ(r->step_index, 1u);
  EXPECT_EQ(r->transition_id, "policy-uuid-first");
  EXPECT_EQ(r->episode_generation, 3u);
  EXPECT_EQ(r->reset_epoch, 4u);
  EXPECT_EQ(r->runtime_generation, 4u);
  EXPECT_EQ(r->frame_id, "base_link");
  EXPECT_EQ(r->stamp_ns, (fresh ? 560 : 460) * ms);
  EXPECT_EQ(r->twist, (std::array<double, 6>{.12, 0., 0., 0., 0., .2}));
}

// Phản ví dụ chỉ đổi bản ghi tổng hợp. Không gọi setter hay sửa backend.
void RejectInvalidTrace(bool fresh, bool angular)
{
  const auto good = Schedule35(fresh, angular);
  const std::size_t grant = angular ? 4 : 1, setter = grant + 2;
  const auto accepts = [&](const OracleTrace &t) {
    return MatchesSchedule(t, fresh, angular, 35);
  };
  ASSERT_TRUE(accepts(good));
  auto t = good;
  t.erase(t.begin() + grant);
  EXPECT_FALSE(accepts(t));  // Thiếu CAS dù còn bit quyền tại setter.
  t = good;
  std::swap(t[grant], t[grant + 1]);
  EXPECT_FALSE(accepts(t));  // Cấp sau lỗi.
  t = good;
  t[grant].point = angular ? "read_L" : "read_A";
  EXPECT_FALSE(accepts(t));
  t = good;
  t[setter].point = angular ? "L" : "A";
  EXPECT_FALSE(accepts(t));
  t = good;
  t[grant].sequence = fresh ? 3 : 4;
  EXPECT_FALSE(accepts(t));
  t = good;
  ++t[setter].publisher;
  EXPECT_FALSE(accepts(t));
  t = good;
  t[setter].value[1] = .1;
  EXPECT_FALSE(accepts(t));
  for (auto i : {grant, setter})
  {
    t = good;
    t.insert(t.begin() + i, good[i]);
    EXPECT_FALSE(accepts(t));  // Trùng quyền cùng key hoặc dùng lần hai.
  }
  t = good;
  t[setter].word = BackendState::FAULT_COMMAND_INVALID;
  EXPECT_FALSE(accepts(t));
  EXPECT_FALSE(MatchesSchedule(good, fresh, angular, 36));
  const std::uint64_t k = fresh ? 4 : 3;
  t = {{"linear", 0, 11, k}, {"L", 0, 11, k}, {"angular", 0, 11, k}, {"A", 0, 11, k}};
  ASSERT_TRUE(MatchesSchedule(t, fresh, angular, 36));
  t[angular ? 3 : 1].value = good[setter].value;
  EXPECT_FALSE(MatchesSchedule(t, fresh, angular, 36));
}
TEST(T05COracle, RejectNewLinear) { RejectInvalidTrace(true, false); }
TEST(T05COracle, RejectHeldLinear) { RejectInvalidTrace(false, false); }
TEST(T05COracle, RejectNewAngular) { RejectInvalidTrace(true, true); }
TEST(T05COracle, RejectHeldAngular) { RejectInvalidTrace(false, true); }

void CheckR1(bool fresh, CutR1 cut, bool mono = false)
{
  using Vec = std::array<double, 3>;
  using Axis = std::pair<bool, Vec>;
  const bool gap = cut == CutR1::GapL || cut == CutR1::GapA;
  const Vec x{0.12, 0., 0.}, yaw{0., 0., (fresh || gap) ? 0.2 : 0.}, zero{};
  const bool clean = cut == CutR1::Clean;
  const bool partial = cut == CutR1::Linear || cut == CutR1::Reenter ||
      cut == CutR1::AtAngular || cut == CutR1::GapL;
  const bool race = gap || cut == CutR1::AtLinear || cut == CutR1::AtAngular ||
      cut == CutR1::Linear;
  // GapL chỉ có quyền L. GapA đã có hai CAS riêng trước khi công bố lỗi.
  const bool full = !partial && cut != CutR1::Before && cut != CutR1::AtLinear;
  const auto invalid = BackendState::FAULT_COMMAND_INVALID;
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start(gap && !fresh ? 0.2 : 0.));
  auto &s = f.system;
  auto conflict = BaseControlRequest(6);
  conflict.operation = ControlRequest::OP_BIND_PENDING_STEP;
  conflict.expected_binding_revision = 4;
  conflict.pending_step_index = 1;
  conflict.pending_source_sequence = 1;
  conflict.pending_transition_id = "policy-uuid-first";
  SetStamp(conflict.action_barrier_stamp, 450 * ms);
  BindTestRequestToConfiguredBackend(conflict, s);
  ASSERT_EQ(Peer::Cached(s, 6).result, ControlResponse::RESULT_APPLIED);
  const auto prior = Peer::ApplicationHistory(s);
  ASSERT_EQ(prior.size(), 3u);
  if (fresh)
  {
    auto next = f.Next();
    next.final_command.angular.z = yaw[2];
    f.Send(next, 93 * ms);
  }
  f.At(95 * ms);
  const auto old_calls = f.io->applied_commands.size();
  const auto update = std::this_thread::get_id();
  std::vector<Axis> axes;
  bool fired = false;
  OracleTrace trace;
  const auto observe = [&](const std::string &point, const Vec &v = Vec{}) {
    const auto *r = Peer::OracleReceipt(s);
    ASSERT_NE(r, nullptr);
    CheckOracleReceipt(r, fresh);
    const auto word = Peer::OracleWord(s);
    trace.push_back({point, word, r->key.publisher_instance_id, r->key.publish_sequence, v});
    std::cout << "AD01 " << point << " word=" << word << " key="
              << r->key.publisher_instance_id << "/" << r->key.publish_sequence
              << " v=" << v[0] << "," << v[1] << "," << v[2] << std::endl;
  };
  // Luồng callback đã phát hiện conflict. Chỉ test giữ nó trước yêu cầu
  // công bố, tới sát chốt giao hoặc tới khi đã vào setter đầu.
  std::promise<void> detected, release;
  auto resume = release.get_future();
  std::future<void> publisher;
  std::vector<std::string> phases;
  const auto receive = [&] {
    EXPECT_EQ(std::this_thread::get_id() == update, cut == CutR1::Reenter);
    std::cout << "R1 N6 vao callback" << std::endl;
    const auto reply = Peer::Receive(s, conflict);
    EXPECT_EQ(reply.result, ControlResponse::RESULT_FAULTED);
    EXPECT_EQ(reply.reason_code, ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT);
    EXPECT_EQ(Peer::CallbackFaultFlags(s), invalid);
    std::cout << "R1 N6 tra ve, co=" << Peer::CallbackFaultFlags(s) << std::endl;
  };
  const auto inject = [&] {
    EXPECT_FALSE(fired);
    fired = true;
    EXPECT_EQ(Peer::CallbackFaultFlags(s), 0u);
    EXPECT_EQ(Peer::NC03Pending(s), fresh &&
        (cut == CutR1::Staged || cut == CutR1::BeforePost || cut == CutR1::Snapshot) ? 4u : 0u);
    if (mono) EXPECT_EQ(f.io->applied_commands.size(), old_calls + 1);
    else if (gap) EXPECT_EQ(axes.size(), cut == CutR1::GapA ? 1u : 0u);
    else EXPECT_EQ(axes.size(), full ? 2u : (partial ? 1u : 0u));
    if (cut == CutR1::Reenter) receive();
    else
    {
      if (race) release.set_value();
      else publisher = std::async(std::launch::async, receive);
      if (publisher.wait_for(std::chrono::seconds(2)) != std::future_status::ready)
      {
        std::cerr << "R1 callback khong tien trien, co="
                  << Peer::CallbackFaultFlags(s) << std::endl;
        std::_Exit(124);
      }
      publisher.get();
    }
    EXPECT_EQ(phases, (std::vector<std::string>{"detected", "request", "published"}));
    // Sau join, vẫn trong chính read_* đã cho callback tiếp tục.
    if (gap) observe("F");
    EXPECT_EQ(Peer::Cached(s, 6).result, ControlResponse::RESULT_APPLIED);
  };

  Peer::R1Observe(s, [&](const std::string &phase) {
    if (phase == "detected" || phase == "request" || phase == "published")
    {
      phases.push_back(phase);
      const auto flags = Peer::CallbackFaultFlags(s);
      std::cout << "R1 " << phase << " co=" << flags << std::endl;
      EXPECT_EQ(flags, phase == "published" ? invalid : 0u);
      if (gap) EXPECT_EQ(Peer::A3Granted(s), phase != "detected");
      if (phase == "detected" && race)
      {
        detected.set_value();
        resume.wait();
      }
      return;
    }
    if (gap && (phase == "linear" || phase == "angular" ||
                phase == "read_L" || phase == "read_A"))
      observe(phase);
    if (fired) return;
    if (phase == "read_L" || phase == "read_A")
      std::cout << "T05-C " << phase << " clear" << std::endl;
    if ((phase == "read_L" && cut == CutR1::GapL) ||
        (phase == "read_A" && cut == CutR1::GapA) ||
        (phase == "linear" && cut == CutR1::AtLinear) ||
        (phase == "angular" && cut == CutR1::AtAngular) ||
        (phase == "snapshot" && cut == CutR1::Snapshot)) inject();
  });
  if (!mono) Peer::NC03Split(s, [&](bool angular, const Vec &v) {
    const auto flags = Peer::CallbackFaultFlags(s);
    std::cout << "R1 setter " << (angular ? "A" : "L") << " "
              << v[0] << "," << v[1] << "," << v[2] << " co=" << flags << std::endl;
    if (gap) observe(angular ? "A" : "L", v);
    else if (flags) EXPECT_EQ(v, zero);
    axes.emplace_back(angular, v);
    if (!fired && ((!angular && (cut == CutR1::Linear || cut == CutR1::Reenter)) || (angular && cut == CutR1::Angular)))
      inject();
  });
  Peer::NC03Observe(s, [&](const std::string &point) {
    if (race && point == "before_first" && !fired)
    {
      publisher = std::async(std::launch::async, receive);
      if (detected.get_future().wait_for(std::chrono::seconds(2)) != std::future_status::ready)
        std::_Exit(124);
      EXPECT_EQ(Peer::CallbackFaultFlags(s), 0u);
    }
    if (!fired && ((cut == CutR1::Before && point == "before_first") ||
        (cut == CutR1::Written && point == "written") ||
        (cut == CutR1::Staged && point == "staged"))) inject();
  });
  for (int tick : {35, 36})
  {
    const bool first = tick == 35;
    const auto stamp = (first ? 570 : 580) * ms;
    const auto dt = (first ? 95 : 99) * ms;
    if (!first) f.At(dt);
    const auto count = f.io->statuses.size();
    const auto sequence = f.io->statuses.back().status_sequence;
    EXPECT_FALSE(Peer::GateWatchdogExpired(s, H + dt));
    gz::sim::UpdateInfo info;
    info.iterations = tick;
    info.simTime = std::chrono::nanoseconds(stamp);
    info.paused = false;
    s.PreUpdate(info, f.ecm);
    if (first && cut == CutR1::BeforePost) inject();
    if (gap)
    {
      EXPECT_EQ(Peer::OracleWord(s), first ? invalid : 0u);
      EXPECT_FALSE(Peer::PolicyOpen(s));
      EXPECT_EQ(Peer::FaultFlags(s), first ? 0u : invalid);
      if (first && fresh && cut == CutR1::GapA)
        CheckOracleReceipt(Peer::OracleReceipt(s, true), true);
      else EXPECT_EQ(Peer::OracleReceipt(s, true), nullptr);
    }
    const bool applied = first && fresh && full;
    const auto pending_pre = Peer::NC03Pending(s);
    EXPECT_EQ(pending_pre, applied ? 4u : 0u);
    s.PostUpdate(info, f.ecm);
    ASSERT_EQ(f.io->statuses.size(), count + 1);
    const auto &p = f.io->statuses.back();
    const bool complete = clean || (first && full);
    std::vector<Axis> expected;
    if (first && partial) expected.emplace_back(false, x);
    expected.emplace_back(false, complete ? x : zero);
    expected.emplace_back(true, complete ? yaw : zero);
    if (mono)
    {
      ASSERT_EQ(f.io->applied_commands.size(), old_calls + (first ? 1 : 2));
      EXPECT_EQ(f.io->applied_commands.back().linear, complete ? x : zero);
      EXPECT_EQ(f.io->applied_commands.back().angular, complete ? yaw : zero);
    }
    else
    {
      if (gap)
      {
        EXPECT_TRUE(MatchesSchedule(trace, fresh, cut == CutR1::GapA, tick)) << tick;
        EXPECT_EQ(Peer::OracleWord(s), first ? invalid : 0u);
        EXPECT_EQ(Peer::OracleReceipt(s, true), nullptr);
        std::cout << "AD01 tick=" << tick << " status=" << p.status_sequence
                  << " stamp=" << p.header.stamp.nanosec << " pending_pre=" << pending_pre
                  << " publisher=" << p.applied_final_publisher_instance_id
                  << " applied_ns=" << p.applied_sim_stamp.nanosec << std::endl;
        trace.clear();
      }
      EXPECT_EQ(axes, expected);
      axes.clear();
      EXPECT_EQ(f.io->applied_commands.size(), old_calls);
    }
    EXPECT_EQ(fired, !clean);
    EXPECT_EQ(Peer::CallbackFaultFlags(s), first && !clean ? invalid : 0u);
    EXPECT_EQ(Peer::FaultFlags(s), !first && !clean ? invalid : 0u);
    EXPECT_EQ(Peer::GateWatermark(s), fresh ? 4u : 3u);
    EXPECT_EQ(Peer::LastGateReceiptNs(s), H + (fresh ? 93 * ms : 0));
    EXPECT_FALSE(Peer::GateWatchdogExpired(s, H + dt));
    EXPECT_EQ(Peer::NC03Pending(s), 0u);
    EXPECT_EQ(Peer::PolicyOpen(s), clean);
    EXPECT_EQ(p.status_sequence, sequence + 1);
    EXPECT_EQ(p.physics_iteration, tick);
    EXPECT_EQ(p.header.stamp.nanosec, stamp);
    EXPECT_EQ(p.actuator_inhibited, !clean);
    // Giữ oracle zero cục bộ của J_AfterExchange. T07 xét giao đủ.
    EXPECT_EQ(p.fault_flags, clean || (first && !full) ? 0u : invalid);
    EXPECT_EQ(p.local_zero_override, !complete);
    EXPECT_EQ(p.applied_receipt_valid, applied);
    EXPECT_EQ(p.applied_final_publisher_instance_id, applied ? 11u : 0u);
    EXPECT_EQ(p.applied_final_publish_sequence, applied ? 4u : 0u);
    EXPECT_EQ(p.applied_physics_iteration, applied ? 35u : 0u);
    EXPECT_EQ(p.applied_sim_stamp.sec, 0);
    EXPECT_EQ(p.applied_sim_stamp.nanosec, applied ? 570 * ms : 0);
    const auto history = Peer::ApplicationHistory(s);
    std::cout << "R1 Post " << tick << " chan=" << p.actuator_inhibited
              << " co=" << p.fault_flags << " zero=" << p.local_zero_override
              << " valid=" << p.applied_receipt_valid << " seq=" << p.applied_final_publish_sequence
              << " iteration=" << p.applied_physics_iteration << " lich_su=" << history.size()
              << std::endl;
    ASSERT_EQ(history.size(), prior.size() + (fresh && full ? 1 : 0));
    for (std::size_t i = 0; i < history.size(); ++i)
    {
      const auto &fact = history[i];
      const AppliedReceiptFact want = i < prior.size() ? prior[i] :
          AppliedReceiptFact{11, 4, 35, 570 * ms, true, false};
      EXPECT_EQ(fact.publisher_instance_id, want.publisher_instance_id);
      EXPECT_EQ(fact.publish_sequence, want.publish_sequence);
      EXPECT_EQ(fact.physics_iteration, want.physics_iteration);
      EXPECT_EQ(fact.sim_stamp_ns, want.sim_stamp_ns);
      EXPECT_EQ(fact.receipt_valid, want.receipt_valid);
      EXPECT_EQ(fact.local_zero_override, want.local_zero_override);
    }
  }
  Peer::NC03Observe(s, {});
  Peer::R1Observe(s, {});
  if (!mono) Peer::NC03Split(s, {});
}
}  // namespace

TEST(NC03R1, T05NewFaultFirst) { CheckR1(true, CutR1::Before); }
TEST(NC03R1, T05HeldFaultFirst) { CheckR1(false, CutR1::Before); }
TEST(NC03R1, T05NewLinearFirst) { CheckR1(true, CutR1::Linear); }
TEST(NC03R1, T05HeldLinearFirst) { CheckR1(false, CutR1::Linear); }
TEST(NC03R1, T05NewReenter) { CheckR1(true, CutR1::Reenter); }
TEST(NC03R1, T05HeldReenter) { CheckR1(false, CutR1::Reenter); }
TEST(NC03R1, T05NewAngular) { CheckR1(true, CutR1::Angular); }
TEST(NC03R1, T07NewWritten) { CheckR1(true, CutR1::Written); }
TEST(NC03R1, T07NewStaged) { CheckR1(true, CutR1::Staged); }
TEST(NC03R1, T07NewBeforePost) { CheckR1(true, CutR1::BeforePost); }
TEST(NC03R1, T07HeldWritten) { CheckR1(false, CutR1::Written); }
TEST(NC03R1, T07HeldStaged) { CheckR1(false, CutR1::Staged); }
TEST(NC03R1, T07HeldBeforePost) { CheckR1(false, CutR1::BeforePost); }
TEST(NC03R1, T07NewClean) { CheckR1(true, CutR1::Clean); }
TEST(NC03R1, T07HeldClean) { CheckR1(false, CutR1::Clean); }
TEST(NC03R1, T05NewAtLinear) { CheckR1(true, CutR1::AtLinear); }
TEST(NC03R1, T05HeldAtLinear) { CheckR1(false, CutR1::AtLinear); }
TEST(NC03R1, T05NewAtAngular) { CheckR1(true, CutR1::AtAngular); }
TEST(NC03R1, T05HeldAtAngular) { CheckR1(false, CutR1::AtAngular); }
TEST(NC03R1, T07NewSnapshot) { CheckR1(true, CutR1::Snapshot); }
TEST(NC03R1, T07HeldSnapshot) { CheckR1(false, CutR1::Snapshot); }
TEST(NC03R1, T07MonoWritten) { CheckR1(true, CutR1::Written, true); }
TEST(NC03R1, T07MonoStaged) { CheckR1(true, CutR1::Staged, true); }
TEST(NC03R1, T07MonoClean) { CheckR1(true, CutR1::Clean, true); }

TEST(NC02Backend, At99ms) { CheckNative({Input::Next, false, false, 99 * ms}); }
TEST(NC02Backend, Equal100ms) { CheckNative({Input::Next, false, false, 100 * ms}); }
TEST(NC02Backend, Plus1ns) { CheckNative({Input::Next, false, false, 100 * ms + 1}); }

namespace
{
// Giữ nguyên đầu nhận và Post của fixture. Ghi mọi setter để phát hiện cả
// chuyển động thoáng qua bị một lệnh zero sau đó che khuất.
void CheckP4Axes(std::int64_t at, bool timely)
{
  using Vec = std::array<double, 3>;
  using Writes = std::vector<std::pair<bool, Vec>>;
  Writes writes;
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  auto &s = f.system;
  const auto prior = f.io->applied_commands.size();
  auto p4 = f.Next();
  p4.final_command.linear.y = -0.05;
  p4.final_command.angular.z = 0.2;
  f.Send(p4, 99 * ms);
  ASSERT_EQ(Peer::NativeIngress(s), (NC01Run::Queue{{4, H + 99 * ms}}));
  ASSERT_EQ(Peer::LastGateReceiptNs(s), H);
  ASSERT_EQ(Peer::GateWatermark(s), 3u);
  ASSERT_EQ(Peer::ApplicationHistory(s).size(), 3u);
  ASSERT_EQ(Peer::GateWatchdogExpired(s, H + at), !timely);
  Peer::NC03Split(s, [&](bool angular, const Vec &v) { writes.emplace_back(angular, v); });
  const Vec linear = timely ? Vec{0.12, -0.05, 0.} : Vec{};
  const Vec angular = timely ? Vec{0., 0., 0.2} : Vec{};
  for (int tick : {35, 36})
  {
    const auto dt = tick == 35 ? at : 111 * ms;
    f.At(dt);
    const auto posts = f.io->statuses.size();
    const bool applied = timely && tick == 35;
    gz::sim::UpdateInfo info;
    info.iterations = tick;
    info.simTime = std::chrono::nanoseconds((220 + 10 * tick) * ms);
    info.paused = false;
    s.PreUpdate(info, f.ecm);
    EXPECT_EQ(writes, (Writes{{false, linear}, {true, angular}}));
    writes.clear();
    EXPECT_EQ(Peer::NC03Pending(s), applied ? 4u : 0u);
    s.PostUpdate(info, f.ecm);
    ASSERT_EQ(f.io->statuses.size(), posts + 1);
    const auto &post = f.io->statuses.back();
    EXPECT_TRUE(writes.empty());
    EXPECT_EQ(f.io->applied_commands.size(), prior);
    EXPECT_EQ(Peer::LastGateReceiptNs(s), timely ? H + 99 * ms : H);
    EXPECT_EQ(Peer::GateWatermark(s), timely ? 4u : 3u);
    EXPECT_EQ(Peer::GateWatchdogExpired(s, H + dt), !timely);
    EXPECT_EQ(Peer::PolicyOpen(s), timely);
    EXPECT_EQ(Peer::NC03Pending(s), 0u);
    EXPECT_EQ(Peer::ApplicationHistory(s).size(), timely ? 4u : 3u);
    EXPECT_EQ(post.physics_iteration, tick);
    EXPECT_EQ(post.actuator_inhibited, !timely);
    EXPECT_EQ(post.local_zero_override, !timely);
    EXPECT_EQ(post.fault_flags, timely ? 0u : BackendState::FAULT_COMMAND_STALE);
    EXPECT_EQ(post.applied_receipt_valid, applied);
    EXPECT_EQ(post.applied_final_publish_sequence, applied ? 4u : 0u);
    EXPECT_EQ(post.applied_physics_iteration, applied ? 35u : 0u);
    if (!timely) EXPECT_EQ(Peer::ReceiptGateFaultReason(s), "actuator_watchdog_expired");
  }
}
}

TEST(NC02Backend, AxesEqual) { CheckP4Axes(100 * ms, true); }
TEST(NC02Backend, AxesLate) { CheckP4Axes(101 * ms, false); }

TEST(ProductionBoundary, T05CNewLinear) { CheckR1(true, CutR1::GapL); }
TEST(ProductionBoundary, T05CHeldLinear) { CheckR1(false, CutR1::GapL); }
TEST(ProductionBoundary, T05CNewAngular) { CheckR1(true, CutR1::GapA); }
TEST(ProductionBoundary, T05CHeldAngular) { CheckR1(false, CutR1::GapA); }
TEST(ProductionBoundary, T06NewHistory) { CheckR1(true, CutR1::Angular); }
TEST(ProductionBoundary, T06HeldHistory) { CheckR1(false, CutR1::Angular); }

namespace
{
void CheckA3(bool fresh, bool angular, bool granted)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start(.2));
  auto &s = f.system;
  if (fresh)
  {
    auto next = f.Next();
    next.final_command.angular.z = .2;
    f.Send(next, 93 * ms);
  }
  f.At(95 * ms);
  auto conflict = BaseControlRequest(6);
  conflict.operation = ControlRequest::OP_INHIBIT;
  BindTestRequestToConfiguredBackend(conflict, s);
  bool fired = false;
  const std::string target = granted ? (angular ? "read_A" : "read_L") :
                                      (angular ? "angular" : "linear");
  std::vector<std::string> trace;
  Peer::R1Observe(s, [&](const std::string &phase) {
    if (phase == "read_L" || phase == "read_A")
    {
      EXPECT_TRUE(Peer::A3Granted(s));
      trace.push_back(phase == "read_A" ? "+A" : "+L");
    }
    if (phase != target || fired) return;
    fired = true;
    EXPECT_EQ(Peer::A3Granted(s), granted);
    auto task = std::async(std::launch::async, [&] { return Peer::Receive(s, conflict); });
    if (task.wait_for(std::chrono::seconds(2)) != std::future_status::ready)
      std::_Exit(124);
    ASSERT_EQ(task.get().result, ControlResponse::RESULT_FAULTED);
    ASSERT_EQ(Peer::CallbackFaultFlags(s), BackendState::FAULT_COMMAND_INVALID);
    EXPECT_EQ(Peer::A3Granted(s), granted);
    trace.push_back("F");
  });
  Peer::NC03Split(s, [&](bool a, const std::array<double, 3> &v) {
    const bool motion = v != std::array<double, 3>{};
    EXPECT_EQ(Peer::A3Granted(s), motion);
    if (motion) EXPECT_EQ(v, (a ? std::array<double,3>{0.,0.,.2} :
                                   std::array<double,3>{.12,0.,0.}));
    trace.push_back(motion ? (a ? "A" : "L") : (a ? "ZA" : "ZL"));
  });
  const bool full = angular && granted;
  std::vector<std::string> expected;
  if (angular) expected = {"+L","L"};
  if (granted) expected.push_back(angular ? "+A" : "+L");
  expected.push_back("F");
  if (granted) expected.push_back(angular ? "A" : "L");
  for (int i : {35,36})
  {
    if (i == 36) f.At(99 * ms);
    gz::sim::UpdateInfo info;
    info.iterations = i;
    info.simTime = std::chrono::nanoseconds((220 + 10*i)*ms);
    info.paused = false;
    s.PreUpdate(info, f.ecm);
    ASSERT_TRUE(fired);
    EXPECT_FALSE(Peer::PolicyOpen(s));
    EXPECT_FALSE(Peer::A3Granted(s));
    if (!full || i == 36) expected.insert(expected.end(), {"ZL","ZA"});
    EXPECT_EQ(trace, expected);
    EXPECT_EQ(Peer::NC03Pending(s), fresh && full && i == 35 ? 4u : 0u);
    trace.push_back("Physics-gia");
    expected.push_back("Physics-gia");
    s.PostUpdate(info, f.ecm);
    const auto &p = f.io->statuses.back();
    ASSERT_EQ(p.physics_iteration, i);
    EXPECT_TRUE(p.actuator_inhibited);
    EXPECT_EQ(p.local_zero_override, !full || i == 36);
    EXPECT_EQ(p.applied_receipt_valid, fresh && full && i == 35);
    EXPECT_EQ(Peer::ApplicationHistory(s).size(), fresh && full ? 4u : 3u);
    EXPECT_EQ(Peer::LastGateReceiptNs(s), H + (fresh ? 93*ms : 0));
    trace.push_back("Post");
    expected.push_back("Post");
  }
  for (const auto &item : trace) std::cout << item << " ";
  std::cout << std::endl;
}

void CheckZeroReentry(bool hold)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start());
  auto &s = f.system;
  f.At(95 * ms);
  auto req = BaseControlRequest(7);
  req.operation = ControlRequest::OP_INHIBIT;
  BindTestRequestToConfiguredBackend(req, s);
  const auto rev = Peer::Revision(s);
  if (hold) Peer::A3Hold(s);
  else ASSERT_EQ(Peer::Receive(s, req).result, ControlResponse::RESULT_QUEUED);
  std::vector<bool> axes;
  Peer::NC03Split(s, [&](bool angular, const std::array<double,3> &v) {
    EXPECT_EQ(v, (std::array<double,3>{}));
    axes.push_back(angular);
    EXPECT_EQ(Peer::Receive(s, req).result, ControlResponse::RESULT_QUEUED);
    EXPECT_EQ(Peer::Revision(s), rev);
  });
  if (hold)
  {
    gz::sim::UpdateInfo info;
    info.iterations = 35;
    info.simTime = std::chrono::nanoseconds(570*ms);
    info.paused = true;
    s.PreUpdate(info, f.ecm);
  }
  else Peer::Tick(s, f.ecm, 570*ms, 35, H+95*ms);
  EXPECT_EQ(axes, (std::vector<bool>{false,true}));
  EXPECT_EQ(Peer::Revision(s), rev + !hold);
  EXPECT_EQ(Peer::Receive(s, req).result, hold ? ControlResponse::RESULT_QUEUED :
                                                ControlResponse::RESULT_APPLIED);
}
}
TEST(A3, NewLinearFault) { CheckA3(true,false,false); }
TEST(A3, NewLinearGrant) { CheckA3(true,false,true); }
TEST(A3, NewAngularFault) { CheckA3(true,true,false); }
TEST(A3, NewAngularGrant) { CheckA3(true,true,true); }
TEST(A3, HeldLinearFault) { CheckA3(false,false,false); }
TEST(A3, HeldLinearGrant) { CheckA3(false,false,true); }
TEST(A3, HeldAngularFault) { CheckA3(false,true,false); }
TEST(A3, HeldAngularGrant) { CheckA3(false,true,true); }
TEST(A3, InhibitReentry) { CheckZeroReentry(false); }
TEST(A3, HoldReentry) { CheckZeroReentry(true); }

namespace
{
// Một luồng chiếm khóa diagnostic, một callback thật chờ ghi log.
// Luồng test vẫn phải quan sát bit lỗi và không được cấp quyền kế tiếp.
void CheckBlockedDiagnostic(bool gap, bool granted, bool control = false)
{
  NC01Run f;
  ASSERT_NO_FATAL_FAILURE(f.Start(.2));
  auto &s = f.system;
  f.At(95 * ms);
  auto request = BaseControlRequest(control ? 7 : 99);
  request.operation = ControlRequest::OP_INHIBIT;
  BindTestRequestToConfiguredBackend(request, s);
  if (control) Peer::FillControl(s);
  else if (!gap) Peer::FillSafety(s);
  std::promise<void> locked, release;
  auto holder = std::async(std::launch::async, [&] {
    std::lock_guard<std::mutex> lock(Peer::DiagnosticLock(s, gap));
    locked.set_value();
    release.get_future().wait();
  });
  locked.get_future().wait();
  std::future<void> callback;
  unsigned writes = 0;
  const auto bit = gap ? BackendState::FAULT_COMMAND_SEQUENCE : BackendState::FAULT_QUEUE;
  auto inject = [&] {
    callback = std::async(std::launch::async, [&] {
      if (gap || control)
      {
        auto response = Peer::Receive(s, request);
        EXPECT_EQ(response.reason_code, gap ? ControlResponse::REASON_REQUEST_GAP :
                                             ControlResponse::REASON_QUEUE_OVERFLOW);
      }
      else Peer::ReceiveSafetyInput(s, SafetyInput{});
    });
    auto limit = std::chrono::steady_clock::now() + std::chrono::seconds(2);
    while (!Peer::CallbackFaultFlags(s) && std::chrono::steady_clock::now() < limit)
      std::this_thread::yield();
    EXPECT_EQ(Peer::CallbackFaultFlags(s), bit);
    EXPECT_EQ(Peer::A3Granted(s), granted);
    EXPECT_EQ(callback.wait_for(std::chrono::milliseconds(5)), std::future_status::timeout);
  };
  Peer::NC03Split(s, [&](bool angular, const auto &) {
    EXPECT_FALSE(angular);
    EXPECT_EQ(Peer::CallbackFaultFlags(s), bit);
    ++writes;
  });
  Peer::R1Observe(s, [&](const std::string &phase) {
    if (granted && phase == "read_L") inject();
  });
  if (!granted) inject();
  EXPECT_EQ(Peer::WritePolicy(s, f.ecm, false), granted);
  EXPECT_FALSE(Peer::WritePolicy(s, f.ecm, true));
  EXPECT_EQ(writes, granted ? 1u : 0u);
  EXPECT_EQ(Peer::CallbackFaultFlags(s), bit);
  release.set_value();
  holder.get();
  ASSERT_TRUE(callback.valid());
  callback.get();
  EXPECT_FALSE(Peer::WritePolicy(s, f.ecm, false));
}

TEST(R2, GapFaultFirst) { CheckBlockedDiagnostic(true, false); }
TEST(R2, GapGrantFirst) { CheckBlockedDiagnostic(true, true); }
TEST(R2, QueueFaultFirst) { CheckBlockedDiagnostic(false, false); }
TEST(R2, QueueGrantFirst) { CheckBlockedDiagnostic(false, true); }

TEST(R2, ControlFaultFirst) { CheckBlockedDiagnostic(false, false, true); }
TEST(R2, ControlGrantFirst) { CheckBlockedDiagnostic(false, true, true); }
TEST(R2, PauseOverflowBeforeDrain)
{
  RunNativeResetObservation0Chain(false, false, false, false, false, true, 0, 0, 0, 10);
}

TEST(R2, ProbeOverflowBeforeDrain)
{
  BackendSystem s;
  auto mailbox = Peer::ProbeMailbox(s);
  for (int n = 0; n < 9; ++n)
  {
    EXPECT_EQ(Peer::CallbackFaultFlags(s), 0u);
    backend_detail::EnqueueProbeServiceResult(mailbox, 1, backend_detail::ProbeServiceKind::Spawn, false);
  }
  EXPECT_EQ(Peer::CallbackFaultFlags(s), BackendState::FAULT_QUEUE);
}
}
