#include <array>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <memory>
#include <map>
#include <mutex>
#include <optional>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <type_traits>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include <openssl/sha.h>
#include <openssl/evp.h>
#include <openssl/rand.h>

#include <gz/math/Quaternion.hh>
#include <gz/common/SystemPaths.hh>
#include <gz/msgs/odometry.pb.h>
#include <gz/msgs/Utility.hh>
#include <gz/plugin/Register.hh>
#include <gz/sim/Link.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/System.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/World.hh>
#include <gz/sim/config.hh>
#include <gz/sim/components/Collision.hh>
#include <gz/sim/components/ContactSensor.hh>
#include <gz/sim/components/ContactSensorData.hh>
#include <gz/sim/components/Link.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/Model.hh>
#include <gz/sim/components/ParentEntity.hh>
#include <gz/sim/components/Pose.hh>
#include <gz/sim/components/PhysicsEnginePlugin.hh>
#include <gz/sim/components/World.hh>
#include <gz/transport/Node.hh>

#include <ament_index_cpp/get_package_share_directory.hpp>
#include <rclcpp/rclcpp.hpp>
#include <geometry_msgs/msg/twist.hpp>
#include <mecanum_nav_rl_interfaces/msg/final_issued_command_receipt.hpp>
#include <mecanum_nav_rl_interfaces/msg/local_training_safety_input.hpp>
#include <mecanum_nav_rl_interfaces/msg/simulation_contact_state.hpp>
#include <mecanum_nav_rl_interfaces/srv/local_training_backend_control.hpp>
#include <ros_gz_interfaces/srv/delete_entity.hpp>
#include <ros_gz_interfaces/srv/control_world.hpp>
#include <ros_gz_interfaces/srv/set_entity_pose.hpp>
#include <ros_gz_interfaces/srv/spawn_entity.hpp>
#include <sys/stat.h>

#include "mecanum_sim_backend/backend_system.hpp"
#include "mecanum_sim_backend/contact_coverage.hpp"
#include "mecanum_sim_backend/heartbeat_trace_writer_c.h"
#include "mecanum_sim_backend/receipt_gate.hpp"

namespace mecanum_sim_backend
{
namespace backend_detail
{
using SpawnEntity = ros_gz_interfaces::srv::SpawnEntity;
using SetEntityPose = ros_gz_interfaces::srv::SetEntityPose;
using DeleteEntity = ros_gz_interfaces::srv::DeleteEntity;
using ControlWorld = ros_gz_interfaces::srv::ControlWorld;

bool IsRepeatedZeroWatchdogFault(
    const GateResult &decision, std::uint32_t fault_flags,
    const std::string &gate_fault_reason)
{
  // The first watchdog expiry is already latched as FAULT_COMMAND_STALE.
  // Subsequent gate updates report that same latched reason as Faulted; do not
  // relabel it as an independent sequence fault, or the narrowly guarded W0
  // reset re-anchor can no longer distinguish this recoverable reset boundary.
  return decision.disposition == GateDisposition::Faulted &&
      decision.reason == "actuator_watchdog_expired" &&
      gate_fault_reason == decision.reason &&
      fault_flags ==
          mecanum_nav_rl_interfaces::msg::SimulationContactState::FAULT_COMMAND_STALE;
}

// R02b is a test-only ordering hook. It must survive the real Safety tick
// deferred at a scan cutoff; the production ReceiptGate still enforces its
// independent 40 ms receipt-to-admission window.
constexpr std::int64_t kAdmissionOrderFaultHoldLimitNs = 60'000'000;
constexpr bool AdmissionOrderFaultHoldExpired(std::int64_t held_ns) noexcept
{
  return held_ns > kAdmissionOrderFaultHoldLimitNs;
}

enum class ProbeServiceKind { Spawn, Lift, Remove };
enum class RuntimeResourceKind
{
  Context,
  Node,
  ReceiptNode,
  ReceiptSubscription,
  ReceiptExecutor,
  ReceiptExecutorNodeRegistration,
  ReceiptExecutorThread,
  TwistSubscription,
  SafetySubscription,
  BackendStatePublisher,
  BackendControlService,
  ProbeSpawnClient,
  ProbePoseClient,
  ProbeDeleteClient,
  ResetPauseClient,
  Executor,
  ExecutorNodeRegistration,
  ExecutorThread,
  GazeboTransportNode,
  GroundTruthPublisher,
};
constexpr std::array<RuntimeResourceKind, 20> kRuntimeResourceOrder{
  RuntimeResourceKind::Context,
  RuntimeResourceKind::Node,
  RuntimeResourceKind::ReceiptNode,
  RuntimeResourceKind::ReceiptSubscription,
  RuntimeResourceKind::ReceiptExecutor,
  RuntimeResourceKind::ReceiptExecutorNodeRegistration,
  RuntimeResourceKind::ReceiptExecutorThread,
  RuntimeResourceKind::TwistSubscription,
  RuntimeResourceKind::SafetySubscription,
  RuntimeResourceKind::BackendStatePublisher,
  RuntimeResourceKind::BackendControlService,
  RuntimeResourceKind::ProbeSpawnClient,
  RuntimeResourceKind::ProbePoseClient,
  RuntimeResourceKind::ProbeDeleteClient,
  RuntimeResourceKind::ResetPauseClient,
  RuntimeResourceKind::Executor,
  RuntimeResourceKind::ExecutorNodeRegistration,
  RuntimeResourceKind::ExecutorThread,
  RuntimeResourceKind::GazeboTransportNode,
  RuntimeResourceKind::GroundTruthPublisher,
};
struct ProbeServiceResult
{
  std::uint64_t start_sequence{};
  ProbeServiceKind kind{};
  bool success{};
};
struct ProbeServiceMailbox
{
  std::mutex mutex;
  std::deque<ProbeServiceResult> results;
  bool closed{};
  bool queue_overflow{};
  std::function<void()> publish_overflow;
  bool possible_fixture_residue{};
};

void EnqueueProbeServiceResult(
    const std::shared_ptr<ProbeServiceMailbox> &mailbox,
    std::uint64_t start_sequence, ProbeServiceKind kind, bool success)
{
  if (!mailbox) return;
  bool report_residue = false;
  {
    std::lock_guard<std::mutex> lock(mailbox->mutex);
    if (mailbox->closed)
    {
      const bool may_leave_fixture =
          (kind == ProbeServiceKind::Spawn && success) ||
          (kind == ProbeServiceKind::Lift && success) ||
          kind == ProbeServiceKind::Remove;
      if (may_leave_fixture)
      {
        mailbox->possible_fixture_residue = true;
        report_residue = true;
      }
    }
    else if (mailbox->results.size() >= 8)
    {
      mailbox->publish_overflow();
      mailbox->queue_overflow = true;
    }
    else
      mailbox->results.push_back({start_sequence, kind, success});
  }
  if (report_residue)
    gzerr << "probe_service_completion_after_backend_shutdown_"
          << "fixture_residue_possible kind=" << static_cast<int>(kind)
          << " success=" << success << "\n";
}

bool MayApplySafeStopDuringContact(
    bool receipt_accepted, std::uint8_t source,
    const std::array<double, 6> &twist, const ContactDecision &contact,
    std::uint32_t fault_flags, bool measurement_healthy)
{
  if (!receipt_accepted || source !=
          mecanum_nav_rl_interfaces::msg::FinalIssuedCommandReceipt::SOURCE_SAFE_STOP ||
      !contact.healthy ||
      !contact.coverage_complete || !contact.contact_active ||
      fault_flags != 0 || !measurement_healthy)
    return false;
  return std::all_of(twist.begin(), twist.end(), [](double value) {
    return value == 0.0;
  });
}

struct ProbeServiceTransport
{
  std::function<bool()> spawn_ready;
  std::function<bool()> pose_ready;
  std::function<bool()> remove_ready;
  std::function<void(const SpawnEntity::Request &, std::function<void(bool)>)>
      spawn;
  std::function<void(const SetEntityPose::Request &, std::function<void(bool)>)>
      set_pose;
  std::function<void(const DeleteEntity::Request &, std::function<void(bool)>)>
      remove;
};
}  // namespace backend_detail

namespace
{
using Receipt = mecanum_nav_rl_interfaces::msg::FinalIssuedCommandReceipt;
using SafetyInput = mecanum_nav_rl_interfaces::msg::LocalTrainingSafetyInput;
using BackendState = mecanum_nav_rl_interfaces::msg::SimulationContactState;
using BackendControl =
  mecanum_nav_rl_interfaces::srv::LocalTrainingBackendControl;
using ControlRequest = BackendControl::Request;
using ControlResponse = BackendControl::Response;
using SteadyClock = std::chrono::steady_clock;
using backend_detail::DeleteEntity;
using backend_detail::ProbeServiceMailbox;
using backend_detail::ProbeServiceKind;
using backend_detail::ProbeServiceResult;
using backend_detail::ProbeServiceTransport;
using backend_detail::SetEntityPose;
using backend_detail::SpawnEntity;

std::int64_t NowSteadyNs()
{
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
      SteadyClock::now().time_since_epoch()).count();
}
std::int64_t NowSystemNs()
{
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::system_clock::now().time_since_epoch()).count();
}
std::string TraceClockFingerprint()
{
  std::ifstream boot_file("/proc/sys/kernel/random/boot_id");
  std::ifstream offsets_file("/proc/self/timens_offsets");
  std::string boot_id;
  if (!std::getline(boot_file, boot_id)) return {};
  std::ostringstream offset_stream;
  offset_stream << offsets_file.rdbuf();
  const auto offsets = offset_stream.str();
  if (offsets.empty()) return {};
  struct stat ns_info {};
  if (stat("/proc/self/ns/time", &ns_info) != 0) return {};
  std::ostringstream material;
  material << boot_id << '|' << static_cast<std::uint64_t>(ns_info.st_dev)
           << '|' << static_cast<std::uint64_t>(ns_info.st_ino) << '|'
           << offsets;
  const auto input = material.str();
  unsigned char digest[SHA256_DIGEST_LENGTH]{};
  if (!SHA256(reinterpret_cast<const unsigned char *>(input.data()),
              input.size(), digest)) return {};
  std::ostringstream result;
  result << std::hex << std::setfill('0');
  for (const auto byte : digest)
    result << std::setw(2) << static_cast<unsigned>(byte);
  return result.str();
}
bool TraceEnvU64(const char *key, std::uint64_t &value)
{
  const char *raw = std::getenv(key);
  if (!raw || !*raw) return false;
  errno = 0;
  char *end = nullptr;
  const auto parsed = std::strtoull(raw, &end, 10);
  if (errno || !end || *end != '\0' || parsed == 0) return false;
  value = static_cast<std::uint64_t>(parsed);
  return true;
}
std::int64_t TimeNs(const gz::sim::UpdateInfo &info)
{
  return std::chrono::duration_cast<std::chrono::nanoseconds>(info.simTime).count();
}
std::uint64_t BootNonce()
{
  std::random_device random;
  auto value = (static_cast<std::uint64_t>(random()) << 32U) ^ random() ^
      static_cast<std::uint64_t>(NowSteadyNs());
  return value == 0 ? 1 : value;
}
bool Finite(const gz::math::Pose3d &pose)
{
  return std::isfinite(pose.Pos().X()) && std::isfinite(pose.Pos().Y()) &&
         std::isfinite(pose.Pos().Z()) && std::isfinite(pose.Rot().X()) &&
         std::isfinite(pose.Rot().Y()) && std::isfinite(pose.Rot().Z()) &&
         std::isfinite(pose.Rot().W());
}
std::uint64_t ParseU64(const std::shared_ptr<const sdf::Element> &sdf,
                       const std::string &name)
{
  return sdf->Get<std::uint64_t>(name, 0).first;
}
std::int64_t TimeNs(const builtin_interfaces::msg::Time &stamp)
{
  if (stamp.nanosec >= 1'000'000'000U) return -1;
  return static_cast<std::int64_t>(stamp.sec) * 1'000'000'000LL +
         stamp.nanosec;
}
bool LowerHex64(const std::string &value)
{
  return value.size() == 64 && std::all_of(
      value.begin(), value.end(), [](char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
      });
}
std::vector<std::uint8_t> SerializeControlRequest(
    const ControlRequest &request)
{
  std::vector<std::uint8_t> bytes;
  const auto append_integer = [&bytes](auto value) {
    using Value = decltype(value);
    using Unsigned = std::make_unsigned_t<Value>;
    const auto encoded = static_cast<Unsigned>(value);
    for (std::size_t index = 0; index < sizeof(Value); ++index)
    {
      const auto shift = 8U * (sizeof(Value) - index - 1U);
      bytes.push_back(static_cast<std::uint8_t>(encoded >> shift));
    }
  };
  const auto append_bool = [&bytes](bool value) {
    bytes.push_back(value ? 1U : 0U);
  };
  const auto append_string = [&bytes, &append_integer](const std::string &value) {
    append_integer(static_cast<std::uint64_t>(value.size()));
    bytes.insert(bytes.end(), value.begin(), value.end());
  };
  const auto append_time = [&append_integer](
      const builtin_interfaces::msg::Time &stamp) {
    append_integer(stamp.sec);
    append_integer(stamp.nanosec);
  };

  append_integer(request.schema_version);
  append_integer(request.operation);
  append_integer(request.probe_action);
  append_integer(request.coordinator_ingress_instance_id);
  append_integer(request.request_sequence);
  append_integer(request.expected_binding_revision);
  append_integer(request.expected_backend_instance_id);
  append_string(request.session_id);
  append_string(request.config_hash);
  append_string(request.asset_manifest_sha256);
  append_integer(request.episode_generation);
  append_integer(request.reset_epoch);
  append_integer(request.runtime_generation);
  append_integer(request.lifecycle_sequence);
  append_integer(request.primary_state);
  append_integer(request.barrier_state);
  append_time(request.lifecycle_header_stamp);
  append_string(request.lifecycle_frame_id);
  append_time(request.barrier_stamp);
  append_bool(request.motion_permitted);
  append_integer(request.final_publisher_instance_id);
  append_integer(request.policy_source_instance_id);
  append_integer(request.safe_stop_source_instance_id);
  append_integer(request.next_safe_stop_sequence);
  append_integer(request.pending_step_index);
  append_integer(request.pending_source_sequence);
  append_string(request.pending_transition_id);
  append_time(request.action_barrier_stamp);
  append_time(request.observation0_cutoff);
  append_integer(request.selected_zero_final_publisher_instance_id);
  append_integer(request.selected_zero_final_publish_sequence);
  append_integer(request.adjacent_boundary_final_publisher_instance_id);
  append_integer(request.adjacent_boundary_final_publish_sequence);
  append_integer(request.probe_start_request_sequence);
  append_integer(request.pause_fence_final_publish_sequence);
  append_integer(request.pause_enter_budget_ms);
  return bytes;
}
bool IsZero(const builtin_interfaces::msg::Time &stamp)
{
  return stamp.sec == 0 && stamp.nanosec == 0;
}
bool LifecycleFieldsZero(const ControlRequest &request)
{
  return request.episode_generation == 0 && request.reset_epoch == 0 &&
      request.runtime_generation == 0 && request.lifecycle_sequence == 0 &&
      request.primary_state == ControlRequest::PRIMARY_UNCONFIGURED &&
      request.barrier_state == ControlRequest::BARRIER_INIT &&
      IsZero(request.lifecycle_header_stamp) &&
      request.lifecycle_frame_id.empty() && IsZero(request.barrier_stamp) &&
      !request.motion_permitted;
}
bool SourceFieldsZero(const ControlRequest &request)
{
  return request.final_publisher_instance_id == 0 &&
      request.policy_source_instance_id == 0 &&
      request.safe_stop_source_instance_id == 0 &&
      request.next_safe_stop_sequence == 0;
}
bool PendingStepFieldsZero(const ControlRequest &request)
{
  return request.pending_step_index == 0 &&
      request.pending_source_sequence == 0 &&
      request.pending_transition_id.empty() &&
      IsZero(request.action_barrier_stamp);
}
bool Observation0FieldsZero(const ControlRequest &request)
{
  return IsZero(request.observation0_cutoff) &&
      request.selected_zero_final_publisher_instance_id == 0 &&
      request.selected_zero_final_publish_sequence == 0 &&
      request.adjacent_boundary_final_publisher_instance_id == 0 &&
      request.adjacent_boundary_final_publish_sequence == 0;
}
bool OperationFieldsValid(const ControlRequest &request)
{
  if (request.operation != ControlRequest::OP_PREPARE_RESET_PAUSE &&
      (request.pause_fence_final_publish_sequence != 0 || request.pause_enter_budget_ms != 0))
    return false;
  const auto operation = request.operation;
  const bool pause_used = operation == ControlRequest::OP_PREPARE_RESET_PAUSE;
  const bool lifecycle_used = pause_used ||
      operation == ControlRequest::OP_BIND_SESSION ||
      operation == ControlRequest::OP_BIND_RESET_CONTEXT ||
      operation == ControlRequest::OP_CONFIRM_OBSERVATION0 ||
      (operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
       request.probe_action == ControlRequest::PROBE_ACTION_START);
  const bool sources_used =
      operation == ControlRequest::OP_BIND_SESSION ||
      operation == ControlRequest::OP_BIND_RESET_CONTEXT;
  const bool pending_used =
      operation == ControlRequest::OP_BIND_PENDING_STEP;
  const bool observation_used =
      operation == ControlRequest::OP_CONFIRM_OBSERVATION0;
  const bool probe_used =
      operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY;
  if ((!lifecycle_used && !LifecycleFieldsZero(request)) ||
      (!sources_used && !pause_used && !SourceFieldsZero(request)) ||
      (!pending_used && !PendingStepFieldsZero(request)) ||
      (!observation_used && !Observation0FieldsZero(request)))
    return false;
  if (pause_used && (request.final_publisher_instance_id == 0 ||
      request.policy_source_instance_id != 0 || request.safe_stop_source_instance_id != 0 ||
      request.next_safe_stop_sequence != 0 || request.pause_fence_final_publish_sequence == 0 ||
      request.pause_enter_budget_ms == 0 || request.pause_enter_budget_ms > 100)) return false;
  if (!probe_used &&
      (request.probe_action != ControlRequest::PROBE_ACTION_NONE ||
       request.probe_start_request_sequence != 0))
    return false;
  if (probe_used &&
      (request.probe_action < ControlRequest::PROBE_ACTION_START ||
       request.probe_action > ControlRequest::PROBE_ACTION_ABORT))
    return false;
  if (probe_used && request.probe_action == ControlRequest::PROBE_ACTION_START &&
      request.probe_start_request_sequence != 0)
    return false;
  if (probe_used && request.probe_action != ControlRequest::PROBE_ACTION_START &&
      request.probe_start_request_sequence == 0)
    return false;
  return true;
}
}  // namespace

#ifndef MECANUM_BACKEND_TRACE
#define MECANUM_BACKEND_TRACE(observer, point) ((void)0)
#endif

class BackendSystem final : public gz::sim::System,
                            public gz::sim::ISystemConfigure,
                            public gz::sim::ISystemReset,
                            public gz::sim::ISystemPreUpdate,
                            public gz::sim::ISystemPostUpdate
{
private:
  enum class InitializationState
  {
    UNCONFIGURED,
    PENDING,
    ATTEMPTED,
    READY,
    FAILED,
    CANCELLED,
  };

public:
  BackendSystem()
  : gate_factory_([](GateBinding binding) {
      return std::make_shared<ReceiptGate>(std::move(binding));
    }),
    contact_coverage_factory_([](std::uint32_t count) {
      return std::make_shared<ContactCoverage>(count);
    }),
    runtime_resource_factory_([](
        backend_detail::RuntimeResourceKind,
        const std::function<void()> &create_real_resource) {
      create_real_resource();
      return std::function<void()>([] {});
    })
  {
    // Callback có thể sống lâu hơn backend. Chỉ giữ biến phân xử chung.
    probe_service_mailbox_->publish_overflow = pause_mailbox_->publish_overflow =
        [state = interlock_]() { state->Publish(BackendState::FAULT_QUEUE); };
  }

  ~BackendSystem() override
  {
    Shutdown();
  }

  void Configure(const gz::sim::Entity &entity,
                 const std::shared_ptr<const sdf::Element> &sdf,
                 gz::sim::EntityComponentManager &ecm,
                 gz::sim::EventManager &) override
  {
    if (initialization_state_ != InitializationState::UNCONFIGURED)
    {
      SetFault(BackendState::FAULT_CONTEXT, "configure_called_more_than_once");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    const char *policy_order_fault_env = std::getenv("B23_ADMISSION_ORDER_FAULT");
    policy_order_fault_ = policy_order_fault_env ? policy_order_fault_env : "";
    if (!policy_order_fault_.empty() && policy_order_fault_ != "receipt_before_admission")
    {
      SetFault(BackendState::FAULT_CONTEXT, "unsupported_b23_admission_order_fault");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    const char *receipt_fault_env = std::getenv("B23_RECEIPT_FAULT");
    receipt_fault_mode_ = receipt_fault_env ? receipt_fault_env : "";
    if (!receipt_fault_mode_.empty() && receipt_fault_mode_ != "drop_policy_until_watchdog" &&
        receipt_fault_mode_ != "mutate_policy_transition_id_once" &&
        receipt_fault_mode_ != "hold_policy_until_safe_stop" &&
        receipt_fault_mode_ != "hold_policy_until_inhibit")
    {
      SetFault(BackendState::FAULT_CONTEXT, "unsupported_b23_receipt_fault");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    const char *contact_coverage_fault_env =
        std::getenv("B23_CONTACT_COVERAGE_FAULT");
    contact_coverage_fault_mode_ = contact_coverage_fault_env ?
        contact_coverage_fault_env : "";
    if (!contact_coverage_fault_mode_.empty() &&
        contact_coverage_fault_mode_ != "mask_coverage_after_verified")
    {
      SetFault(BackendState::FAULT_CONTEXT,
               "unsupported_b23_contact_coverage_fault");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    if (!sdf || entity == gz::sim::kNullEntity ||
        gz::sim::entityTypeId(entity, ecm) != gz::sim::components::Model::typeId)
    {
      SetFault(BackendState::FAULT_CONTEXT, "plugin_requires_model_entity_and_sdf");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    const auto *model_name = ecm.Component<gz::sim::components::Name>(entity);
    if (!model_name)
    {
      SetFault(BackendState::FAULT_CONTEXT, "plugin_model_name_missing");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    model_entity_ = entity;
    configured_model_name_ = model_name->Data();
    pending_sdf_ = sdf->Clone();
    if (!pending_sdf_)
    {
      SetFault(BackendState::FAULT_CONTEXT, "plugin_sdf_clone_failed");
      initialization_state_ = InitializationState::FAILED;
      return;
    }
    initialization_state_ = InitializationState::PENDING;
  }

private:
  void InitializeAfterParent(
      const gz::sim::Entity &entity,
      const std::shared_ptr<const sdf::Element> &sdf,
      gz::sim::EntityComponentManager &ecm)
  {
    if (!sdf || entity == gz::sim::kNullEntity ||
        gz::sim::entityTypeId(entity, ecm) != gz::sim::components::Model::typeId)
    {
      SetFault(BackendState::FAULT_CONTEXT, "plugin_requires_model_entity_and_sdf");
      return;
    }
    model_entity_ = entity;
    model_ = gz::sim::Model(model_entity_);
    world_entity_ = gz::sim::worldEntity(model_entity_, ecm);
    if (world_entity_ == gz::sim::kNullEntity)
    {
      SetFault(BackendState::FAULT_CONTEXT, "parent_world_missing");
      return;
    }
    world_name_ = sdf->Get<std::string>("world_name", "").first;
    session_id_ = sdf->Get<std::string>("session_id", "").first;
    config_hash_ = sdf->Get<std::string>("config_hash", "").first;
    asset_manifest_hash_ = sdf->Get<std::string>("asset_manifest_sha256", "").first;
    coordinator_ingress_instance_id_ =
        ParseU64(sdf, "coordinator_ingress_instance_id");
    const auto probe_only = sdf->Get<std::string>("contact_probe_only", "false").first;
    if (probe_only != "true" && probe_only != "false")
    {
      SetFault(BackendState::FAULT_CONTEXT, "contact_probe_only_flag_invalid");
      return;
    }
    contact_probe_only_ = probe_only == "true";
    const auto final_instance = ParseU64(sdf, "final_publisher_instance_id");
    const auto safe_instance = ParseU64(sdf, "safe_stop_source_instance_id");
    policy_instance_id_ = ParseU64(sdf, "policy_source_instance_id");
    model_name_ = sdf->Get<std::string>("robot_entity", "mecanum_b2").first;
    base_link_name_ = sdf->Get<std::string>("base_link", "base_link").first;
    world_ = gz::sim::World(world_entity_);
    const auto *world_name_component = ecm.Component<gz::sim::components::Name>(world_entity_);
    const auto *model_name_component = ecm.Component<gz::sim::components::Name>(model_entity_);
    if (!world_name_component || !model_name_component ||
        world_name_component->Data() != world_name_ ||
        model_name_component->Data() != model_name_)
    {
      SetFault(BackendState::FAULT_CONTEXT, "world_or_robot_identity_mismatch");
      return;
    }
    std::vector<std::pair<std::uint64_t, std::uint64_t>> same_name_models;
    ecm.Each<gz::sim::components::Model, gz::sim::components::Name>(
      [&](const gz::sim::Entity &candidate,
          const gz::sim::components::Model *,
          const gz::sim::components::Name *name)
      {
        const auto candidate_world = gz::sim::worldEntity(candidate, ecm);
        if (name && name->Data() == model_name_)
        {
          same_name_models.emplace_back(candidate, candidate_world);
        }
        return true;
      });
    if (!IsUniqueWorldModel(model_entity_, world_entity_, same_name_models))
    {
      SetFault(BackendState::FAULT_CONTEXT,
               "robot_model_cardinality_or_world_mismatch");
      return;
    }
    const auto link_entity = model_.LinkByName(ecm, base_link_name_);
    if (link_entity == gz::sim::kNullEntity)
    {
      SetFault(BackendState::FAULT_CONTEXT, "base_link_missing");
      return;
    }
    base_link_ = gz::sim::Link(link_entity);
    base_link_.EnableVelocityChecks(ecm);

    GateBinding binding;
    binding.session_id = session_id_;
    binding.config_hash = config_hash_;
    binding.require_policy_admission = true;
    binding.final_publisher_instance_id = final_instance;
    binding.safe_stop_source_instance_id = safe_instance;
    binding.policy_source_instance_id = policy_instance_id_;
    binding.next_safe_stop_sequence = ParseU64(sdf, "first_safe_stop_sequence");
    binding.barrier_stamp_ns = ParseU64(sdf, "barrier_stamp_ns");
    if (session_id_.empty() || session_id_ == "REQUIRED_RUN_ID" ||
        !LowerHex64(config_hash_) || final_instance == 0 || safe_instance == 0 ||
        policy_instance_id_ == 0 || binding.barrier_stamp_ns == 0 ||
        binding.next_safe_stop_sequence == 0)
    {
      // B2.3 binds source identities through the pinned control service. An
      // absent startup anchor is inhibited state, not a fabricated binding.
    }
    else if (!contact_probe_only_)
    {
      gate_ = gate_factory_(std::move(binding));
      if (!gate_)
        SetFault(BackendState::FAULT_CONTEXT, "receipt_gate_factory_failed");
    }
    if (contact_probe_only_ && (final_instance || safe_instance || policy_instance_id_ ||
        ParseU64(sdf, "barrier_stamp_ns") || ParseU64(sdf, "first_safe_stop_sequence")))
      SetFault(BackendState::FAULT_CONTEXT, "contact_only_must_not_bind_actuator_sources");
    if (coordinator_ingress_instance_id_ == 0)
      SetFault(BackendState::FAULT_CONTEXT,
               "trusted_coordinator_ingress_pin_missing");

    std::uint32_t tracked_count = 0;
    auto plugin_sdf = sdf->Clone();
    if (plugin_sdf->HasElement("tracked_collision"))
    {
      auto item = plugin_sdf->GetElement("tracked_collision");
      while (item)
      {
        const auto name_attribute = item->GetAttribute("name");
        const auto sensor_attribute = item->GetAttribute("sensor");
        const auto wheel_attribute = item->GetAttribute("wheel_floor_ignore");
        if (!name_attribute || !sensor_attribute || !wheel_attribute)
        {
          SetFault(BackendState::FAULT_CONTACT_COVERAGE,
                   "collision_registry_binding_incomplete");
          break;
        }
        const auto name = name_attribute->GetAsString();
        const auto sensor_name = sensor_attribute->GetAsString();
        const auto wheel_value = wheel_attribute->GetAsString();
        const auto matches = gz::sim::entitiesFromScopedName(name, ecm);
        const auto sensors = gz::sim::entitiesFromScopedName(sensor_name, ecm);
        if (matches.size() != 1 || sensors.size() != 1 ||
            gz::sim::scopedName(*matches.begin(), ecm, "::", false) != name ||
            gz::sim::scopedName(*sensors.begin(), ecm, "::", false) != sensor_name ||
            ecm.Component<gz::sim::components::Collision>(*matches.begin()) == nullptr ||
            ecm.Component<gz::sim::components::ContactSensor>(*sensors.begin()) == nullptr ||
            collision_bits_.find(name) != collision_bits_.end() ||
            collision_contact_bits_.find(*matches.begin()) !=
                collision_contact_bits_.end() ||
            (wheel_value != "true" && wheel_value != "false"))
        {
          SetFault(BackendState::FAULT_CONTACT_COVERAGE,
                   "collision_registry_resolution_not_exact_unique");
          break;
        }
        const auto sensor_component =
          ecm.Component<gz::sim::components::ContactSensor>(*sensors.begin());
        const auto sensor_sdf = sensor_component ? sensor_component->Data() : nullptr;
        if (!sensor_sdf || !sensor_sdf->HasElement("contact") ||
            sensor_sdf->GetElement("contact")->Get<std::string>(
              "collision", "").first != name.substr(name.rfind("::") + 2))
        {
          SetFault(BackendState::FAULT_CONTACT_COVERAGE,
                   "contact_sensor_collision_binding_mismatch");
          break;
        }
        const auto bit = tracked_count < 64 ? (std::uint64_t{1} << tracked_count) : 0;
        collision_bits_[name] = bit;
        collision_entity_names_[*matches.begin()] = name;
        // Gazebo Sim 8.11 Contact::CreateSensors creates ContactSensorData
        // on the collision entity, not on the ContactSensor entity.
        collision_contact_bits_[*matches.begin()] = bit;
        if (wheel_value == "true") wheel_floor_collisions_.insert(name);
        ++tracked_count;
        item = item->GetNextElement("tracked_collision");
      }
    }
    const std::string floor_collision_name =
      world_name_ + "::ground_plane::link::collision";
    const auto floor_matches =
      gz::sim::entitiesFromScopedName(floor_collision_name, ecm);
    if (floor_matches.size() != 1 ||
        gz::sim::scopedName(*floor_matches.begin(), ecm, "::", false) !=
          floor_collision_name ||
        ecm.Component<gz::sim::components::Collision>(
          *floor_matches.begin()) == nullptr)
    {
      SetFault(BackendState::FAULT_CONTACT_COVERAGE,
               "exact_ground_collision_resolution_failed");
    }
    else
    {
      floor_collision_entity_ = *floor_matches.begin();
    }
    contact_coverage_ = contact_coverage_factory_(tracked_count);
    if (!contact_coverage_)
    {
      SetFault(BackendState::FAULT_CONTACT_COVERAGE,
               "contact_coverage_factory_failed");
      return;
    }
    CapturePhysicsEngineFingerprint(ecm);
    backend_instance_id_ = BootNonce();
    InitializeHeartbeatTrace();
    if (tracked_count == 0 || tracked_count > 64 || asset_manifest_hash_.size() != 64)
      SetFault(BackendState::FAULT_CONTACT_COVERAGE, "invalid_asset_contact_manifest");

    try
    {
      if (after_native_resources_created_)
        after_native_resources_created_();
      for (const auto resource : backend_detail::kRuntimeResourceOrder)
      {
        const auto create_real_resource = [this, resource] {
          CreateActualRuntimeResource(resource);
        };
        auto release = runtime_resource_factory_(resource, create_real_resource);
        if (!release)
          throw std::runtime_error("runtime_resource_factory_missing_release");
        runtime_resource_releases_.emplace_back(resource, std::move(release));
        if (after_runtime_resource_created_)
          after_runtime_resource_created_(resource);
      }
      runtime_resources_ready_ =
          runtime_resource_releases_.size() ==
          backend_detail::kRuntimeResourceOrder.size();
    }
    catch (const std::exception &error)
    {
      SetFault(BackendState::FAULT_CONTEXT, std::string("ros_transport_init_failed:") + error.what());
      // A failed Configure is terminal for this plugin instance. Roll back any
      // resources created before the failure and leave every hook inhibited.
      Shutdown();
    }
    last_sim_ns_ = 0;
    last_sim_advance_steady_ns_ = steady_clock_now_();
    // Structural/plugin readiness is separate from actuator admission. A
    // missing trusted B2.3 binding keeps PreUpdate inhibited but still allows
    // the backend to publish its faulted, identity-bound status heartbeat.
    configured_ = runtime_resources_ready_ && base_link_.Valid(ecm);
  }

  void Reset(const gz::sim::UpdateInfo &info,
             gz::sim::EntityComponentManager &ecm) override
  {
    if (shutdown_started_ || initialization_state_ != InitializationState::READY)
      return;
    {
      std::lock_guard<std::mutex> lock(callback_mutex_);
      if (gate_) gate_->Invalidate("simulation_clock_rollback");
      safety_admission_candidate_ = false;
      if (pause_intent_)
        FailPauseLocked(ControlResponse::REASON_CANCELLED,
                        "pause_cancelled_by_simulation_reset");
      reset_pause_hold_ = false;
      reset_resume_seen_ = false;
    }
    // Gazebo's optimized reset hook keeps this plugin's ROS endpoints and
    // identity alive. Revoke all session-derived authority before the next
    // update so a time-only reset cannot leave a cached proof or POLICY gate
    // usable across the simulation-clock epoch boundary.
    SetFault(BackendState::FAULT_CLOCK, "simulation_clock_rollback");
    policy_open_ = false;
    local_zero_override_ = true;
    last_sim_ns_ = TimeNs(info);
    last_sim_advance_steady_ns_ = steady_clock_now_();
    if (base_link_.Valid(ecm)) ApplyEmergencyZero(ecm);
    EmitStructuredDiagnostic([&]() {
      gzerr << "B23_SIMULATION_RESET_INVALIDATED backend=" << backend_instance_id_
          << " sim_ns=" << last_sim_ns_
          << " iteration=" << info.iterations
          << " fault_flags=" << fault_flags_ << std::endl;
      std::fflush(stderr);
    });
  }

public:
  void PreUpdate(const gz::sim::UpdateInfo &info,
                 gz::sim::EntityComponentManager &ecm) override
  {
    if (shutdown_started_) return;
    if (initialization_state_ == InitializationState::PENDING)
    {
      initialization_state_ = InitializationState::ATTEMPTED;
      auto pending_sdf = std::move(pending_sdf_);
      const auto *model_name = ecm.Component<gz::sim::components::Name>(model_entity_);
      if (!pending_sdf || model_entity_ == gz::sim::kNullEntity ||
          gz::sim::entityTypeId(model_entity_, ecm) !=
              gz::sim::components::Model::typeId ||
          !model_name || model_name->Data() != configured_model_name_)
      {
        SetFault(BackendState::FAULT_CONTEXT,
                 "model_identity_changed_before_first_update");
        initialization_state_ = InitializationState::FAILED;
      }
      else
      {
        InitializeAfterParent(model_entity_, pending_sdf, ecm);
        initialization_state_ = configured_ ?
            InitializationState::READY : InitializationState::FAILED;
      }
    }
    if (initialization_state_ != InitializationState::READY)
    {
      policy_open_ = false;
      local_zero_override_ = true;
      return;
    }
    const auto steady_now_ns = steady_clock_now_();
    physics_iteration_ = info.iterations;
    ValidateContactOnlyContext(ecm, TimeNs(info));
    ValidateNormalContext(ecm, TimeNs(info), steady_now_ns);
    ProcessBackendControlRequests(
        ecm, TimeNs(info), info.iterations, steady_now_ns, info.paused);
    ProgressResetPause(info, steady_now_ns);
    ProcessProbeServiceResults(info, steady_now_ns);
    AdvanceContactProbe(info, ecm, steady_now_ns);
    ApplyContactCoverageFault(info);
    ProcessCallbackInputs(TimeNs(info), steady_now_ns);
    MECANUM_BACKEND_TRACE(write_boundary_for_test_, "before_exchange");
    const auto pending_faults = callback_fault_flags_.Drain();
    if (pending_faults != 0) SetFault(pending_faults, "ros_callback_queue_or_context_fault");
    MECANUM_BACKEND_TRACE(write_boundary_for_test_, "after_exchange");
    if (pause_intent_ || reset_pause_hold_)
    {
      // Fence chỉ nhận replay đã biết; không ghi application hoặc refresh W1.
      std::unique_lock<std::mutex> lock(callback_mutex_);
      if (gate_ && !gate_->QueueEmpty())
      {
        const auto replay = gate_->ConsumeNextAtCurrentTime(
            TimeNs(info), [this]() { return steady_clock_now_(); });
        if (replay.result.disposition != GateDisposition::Duplicate)
          SetFault(BackendState::FAULT_CONTEXT, "non_replay_receipt_during_reset_hold");
      }
      if (gate_ && gate_->Faulted()) SetFault(BackendState::FAULT_CONTEXT, gate_->FaultReason());
      policy_open_ = false;
      lock.unlock();
      if (base_link_.Valid(ecm)) ApplyEmergencyZero(ecm);
      return;
    }
    if (contact_probe_only_ || !configured_ || !gate_ || !contact_coverage_ ||
        base_link_.Entity() == gz::sim::kNullEntity ||
        !base_link_.Valid(ecm) || info.paused)
    {
      policy_open_ = false;
      local_zero_override_ = true;
      if (base_link_.Valid(ecm)) ApplyEmergencyZero(ecm);
      return;
    }
    const auto now_steady = steady_clock_now_();
    const auto now_sim = TimeNs(info);
    const auto stalled_ns = now_steady - last_sim_advance_steady_ns_;
    if (stalled_ns > 1'000'000'000)
      SetFault(BackendState::FAULT_CLOCK, "simulation_clock_stall_infrastructure_abort");
    else if (stalled_ns > 200'000'000)
      fault_flags_ |= BackendState::FAULT_CLOCK;

    TimedGateResult timed_decision;
    GateResult decision;
    std::optional<ReceiptQueueIdentity> attempted_receipt;
    decision = ProcessReceiptGateTick(now_sim, info.iterations,
        attempted_receipt, timed_decision);
    if (decision.disposition == GateDisposition::Pending)
    {
      // Keep motion closed while the clock catches the just-finished step;
      // accept the SAFE_STOP receipt only when its timestamp is current.
      policy_open_ = false;
      safety_admission_candidate_ = false;
      local_zero_override_ = true;
      ApplyEmergencyZero(ecm);
      return;
    }
    if (decision.disposition == GateDisposition::Applied ||
        decision.disposition == GateDisposition::Anchored)
    {
      selected_receipt_ = decision.accepted;
      selected_steady_ns_ = timed_decision.steady_now_ns;
      if (decision.accepted)
      {
        accepted_receipt_history_.push_back(*decision.accepted);
        if (accepted_receipt_history_.size() > 128)
          accepted_receipt_history_.erase(accepted_receipt_history_.begin());
      }
    }
    if (safety_admission_candidate_ &&
        !RetainedSafetyInputFresh(TimeNs(info), now_steady))
    {
      safety_admission_candidate_ = false;
      policy_open_ = false;
      fault_flags_ |= BackendState::FAULT_COMMAND_STALE;
      {
        std::lock_guard<std::mutex> lock(callback_mutex_);
        gate_->Invalidate("retained_safety_input_age_exceeded_or_clock_invalid");
      }
      local_zero_override_ = true;
      ApplyEmergencyZero(ecm);
      return;
    }
    if (decision.disposition == GateDisposition::Applied &&
        decision.accepted &&
        decision.accepted->source == Receipt::SOURCE_SAFE_STOP)
    {
      policy_open_ = false;
      safety_admission_candidate_ = false;
    }
    else if (decision.disposition == GateDisposition::Applied &&
        decision.accepted && decision.accepted->source == Receipt::SOURCE_POLICY &&
        safety_admission_candidate_ && observation0_authorized_ &&
        contact_capability_verified_ && !info.paused && fault_flags_ == 0 &&
        !probe_running_ && !probe_machine_.Running() &&
        !probe_machine_.NeedsCleanup() && measurement_healthy_)
      policy_open_ = true;
    else if (!safety_admission_candidate_ || !observation0_authorized_ ||
             !contact_capability_verified_ || info.paused || fault_flags_ != 0 ||
             probe_running_ || probe_machine_.Running() ||
             probe_machine_.NeedsCleanup())
      policy_open_ = false;

    bool gate_faulted = false;
    {
      std::lock_guard<std::mutex> lock(callback_mutex_);
      gate_faulted = gate_->Faulted();
    }
    MECANUM_BACKEND_TRACE(write_boundary_for_test_, "after_gate");
    if (gate_faulted)
    {
      fault_flags_ |= BackendState::FAULT_COMMAND_STALE;
      policy_open_ = false;
      local_zero_override_ = true;
      ApplyEmergencyZero(ecm);
      return;
    }
    const bool selected_safe_stop = decision.accepted && decision.accepted->source == Receipt::SOURCE_SAFE_STOP;
    const bool safe_stop_during_contact = decision.accepted &&
        backend_detail::MayApplySafeStopDuringContact(
            true, decision.accepted->source, decision.accepted->twist,
            contact_decision_, fault_flags_, measurement_healthy_);
    // Hoãn watchdog cho chuỗi zero không cấp quyền giao POLICY mới hay HELD.
    // STOP đã được gate chấp nhận vẫn phải được ghi và ghi nhận ở Post.
    if (timed_decision.stop_queued && !selected_safe_stop)
      policy_open_ = false;
    if (fault_flags_ != 0 || (!policy_open_ && !selected_safe_stop) ||
        (contact_decision_.contact_active && !safe_stop_during_contact) ||
        !contact_decision_.healthy || !measurement_healthy_)
    {
      local_zero_override_ = true;
      ApplyEmergencyZero(ecm);
      return;
    }
    // Gazebo 8.11 consumes Link velocity commands for one Physics step and
    // clears the command component afterward. Re-issue the currently selected
    // POLICY receipt while its existing gate/admission/watchdog checks remain
    // valid; this holds the actuator command without fabricating another
    // receipt-application fact. A newly accepted receipt still owns the one
    // application record emitted by PostUpdate.
    const ReceiptFacts *receipt_to_apply = nullptr;
    bool newly_accepted_for_application = false;
    if (decision.accepted)
    {
      receipt_to_apply = &*decision.accepted;
      newly_accepted_for_application = true;
    }
    else if (policy_open_ && selected_receipt_ &&
             selected_receipt_->source == Receipt::SOURCE_POLICY)
    {
      receipt_to_apply = &*selected_receipt_;
    }
    if (receipt_to_apply)
    {
      std::string reason;
      const auto pose = base_link_.WorldPose(ecm);
      const auto world_linear = base_link_.WorldLinearVelocity(ecm);
      const auto world_angular = base_link_.WorldAngularVelocity(ecm);
      if (!pose || !world_linear || !world_angular || !Finite(*pose))
      {
        measurement_healthy_ = false;
        fault_flags_ |= BackendState::FAULT_ACTUATOR;
        local_zero_override_ = true;
        ApplyEmergencyZero(ecm);
        return;
      }
      const auto &q = pose->Rot();
      MeasuredWorldTwist3D measurement{{world_linear->X(), world_linear->Y(), world_linear->Z()},
                                       {world_angular->X(), world_angular->Y(), world_angular->Z()}};
      const auto &twist = receipt_to_apply->twist;
      const auto command = ComposeBodyPlanarCommand(
          measurement, {q.X(), q.Y(), q.Z(), q.W()},
          twist[0], twist[1], twist[5], reason);
      if (!command)
      {
        fault_flags_ |= BackendState::FAULT_ACTUATOR;
        local_zero_override_ = true;
        ApplyEmergencyZero(ecm);
        return;
      }
      // STOP thường chỉ thay ba trục phẳng. Ba trục khác giữ phép đo hệ thân.
      MECANUM_BACKEND_TRACE(write_boundary_for_test_, "before_first");
      const auto inhibit = [&] {
        policy_open_ = false;
        ApplyEmergencyZero(ecm);
      };
      if (!WriteAxis(ecm, false, command->linear, selected_safe_stop)) return inhibit();
      if (!selected_safe_stop && callback_fault_flags_.load()) return inhibit();
      MECANUM_BACKEND_TRACE(write_boundary_for_test_, "between");
      if (!WriteAxis(ecm, true, command->angular, selected_safe_stop)) return inhibit();
      // Giao đủ trước Physics. Giữ fact T06/T07, chặn ngay, zero
      // ở Pre tiếp theo để không ghi đè lịch sử của tick này.
      if (callback_fault_flags_.load()) policy_open_ = false;
      MECANUM_BACKEND_TRACE(write_boundary_for_test_, "written");
      if (newly_accepted_for_application)
        pending_applied_receipt_ = *receipt_to_apply;
      local_zero_override_ = false;
      MECANUM_BACKEND_TRACE(write_boundary_for_test_, "staged");
    }
  }

  void PostUpdate(const gz::sim::UpdateInfo &info,
                  const gz::sim::EntityComponentManager &ecm) override
  {
    if (shutdown_started_ || !configured_ || !contact_coverage_ ||
        (!state_pub_ && !backend_state_sink_) ||
        base_link_.Entity() == gz::sim::kNullEntity || !base_link_.Valid(ecm))
    {
      return;
    }
    const auto post_update_started_ns = steady_clock_now_();
    {
      std::lock_guard<std::mutex> status_lock(status_publish_mutex_);
      ++status_sequence_;
    }
    physics_iteration_ = info.iterations;
    const auto sim_ns = TimeNs(info);
    const auto pose = base_link_.WorldPose(ecm);
    const auto world_linear = base_link_.WorldLinearVelocity(ecm);
    const auto world_angular = base_link_.WorldAngularVelocity(ecm);
    const bool velocity_components_valid = world_linear && world_angular &&
        std::isfinite(world_linear->X()) && std::isfinite(world_linear->Y()) &&
        std::isfinite(world_linear->Z()) && std::isfinite(world_angular->X()) &&
        std::isfinite(world_angular->Y()) && std::isfinite(world_angular->Z());
    std::optional<MeasuredWorldTwist3D> measured_twist;
    bool paused_sample = false;
    if (pose && Finite(*pose))
    {
      const auto &position = pose->Pos();
      const auto &orientation = pose->Rot();
      const std::array<double, 3> current_position{
          position.X(), position.Y(), position.Z()};
      const std::array<double, 4> current_orientation{
          orientation.X(), orientation.Y(), orientation.Z(), orientation.W()};
      if (has_ground_truth_pose_sample_)
      {
        if (info.paused)
        {
          // Do not publish while paused. Refresh the pose baseline, though:
          // a reset may set the model pose while simulation time is frozen,
          // and the next unpaused delta must start from that reset pose.
          paused_sample = true;
        }
        else
        {
          measured_twist = DerivePostPhysicsTwistFromPoseDelta(
              last_ground_truth_position_, last_ground_truth_orientation_,
              current_position, current_orientation,
              last_ground_truth_stamp_ns_, sim_ns);
        }
      }
      else
      {
        // Seed once from the initial post-physics velocity. Subsequent samples
        // use pose deltas so a stale velocity component cannot survive while
        // Gazebo reports an unchanged pose.
        if (velocity_components_valid)
        {
          measured_twist = MeasuredWorldTwist3D{
              RotateWorldToBody(
                  {world_linear->X(), world_linear->Y(), world_linear->Z()},
                  current_orientation),
              RotateWorldToBody(
                  {world_angular->X(), world_angular->Y(), world_angular->Z()},
                  current_orientation)};
        }
      }
      last_ground_truth_position_ = current_position;
      last_ground_truth_orientation_ = current_orientation;
      last_ground_truth_stamp_ns_ = sim_ns;
      has_ground_truth_pose_sample_ = true;
    }
    if (!paused_sample)
      measurement_healthy_ = pose && velocity_components_valid && measured_twist.has_value();
    std::int64_t ground_truth_publish_elapsed_ns = 0;
    if (paused_sample)
    {
      // Keep the last valid post-physics oracle sample across a pause.
    }
    else if (measurement_healthy_)
    {
      const auto ground_truth_publish_started_ns = steady_clock_now_();
      PublishGroundTruth(*pose, measured_twist->linear,
                         measured_twist->angular, sim_ns);
      ground_truth_publish_elapsed_ns = steady_clock_now_() - ground_truth_publish_started_ns;
    }
    else SetFault(BackendState::FAULT_CONTEXT, "ground_truth_measurement_missing_or_non_finite");

    auto sample = BuildContactSample(info, ecm);
    contact_decision_ = contact_coverage_->Observe(sample);
    ObserveContactProbe(info, ecm, sim_ns);
    contact_history_.push_back({
        info.iterations, sim_ns, contact_decision_.coverage_complete,
        contact_decision_.healthy, contact_decision_.contact_active});
    if (contact_history_.size() > 128) contact_history_.erase(contact_history_.begin());
    if (!contact_decision_.healthy && !info.paused &&
        contact_decision_.reason != "contact_capability_unverified")
    {
      fault_flags_ |= contact_decision_.fault_flags ? contact_decision_.fault_flags : BackendState::FAULT_CONTACT_COVERAGE;
      if (contact_capability_verified_)
      {
        ClearContactCapability();
        ++capability_revision_;
      }
      probe_machine_.Invalidate();
      probe_running_ = false;
    }
    if (state_pub_ || backend_state_sink_)
    {
      const auto backend_publish_started_ns = steady_clock_now_();
      std::int64_t backend_trace_before_ns = 0;
      std::int64_t backend_ros_publish_ns = 0;
      std::int64_t backend_trace_after_ns = 0;
      const auto backend_status_lock_wait_ns = PublishBackendState(
          info, sim_ns, &backend_trace_before_ns,
          &backend_ros_publish_ns, &backend_trace_after_ns);
      const auto backend_publish_elapsed_ns =
          steady_clock_now_() - backend_publish_started_ns;
      const auto post_update_elapsed_ns = steady_clock_now_() - post_update_started_ns;
      constexpr std::int64_t kSlowPostUpdateDiagnosticNs = 20'000'000;
      if (post_update_elapsed_ns >= kSlowPostUpdateDiagnosticNs)
      {
        EmitStructuredDiagnostic([&]() {
          gzmsg << "B23_POST_UPDATE_SLOW iteration=" << info.iterations
              << " sim_ns=" << sim_ns
              << " ground_truth_publish_ns=" << ground_truth_publish_elapsed_ns
              << " backend_status_lock_wait_ns=" << backend_status_lock_wait_ns
              << " backend_status_publish_ns=" << backend_publish_elapsed_ns
              << " backend_trace_before_ns=" << backend_trace_before_ns
              << " backend_ros_publish_ns=" << backend_ros_publish_ns
              << " backend_trace_after_ns=" << backend_trace_after_ns
              << " total_ns=" << post_update_elapsed_ns << std::endl;
          std::fflush(stdout);
        });
      }
    }
  }

private:
  friend class BackendSystemTestPeer;

#ifdef MECANUM_BACKEND_TEST_IO
#include MECANUM_BACKEND_TEST_IO
#endif

  void PublishCallbackFault(std::uint32_t bits)
  {
    MECANUM_BACKEND_TRACE(r1_boundary_for_test_, "request");
    callback_fault_flags_.Publish(bits);
    MECANUM_BACKEND_TRACE(r1_boundary_for_test_, "published");
  }

  bool WriteAxis(gz::sim::EntityComponentManager &ecm, bool angular,
                 const std::array<double, 3> &v, bool stop)
  {
    MECANUM_BACKEND_TRACE(r1_boundary_for_test_, angular ? "angular" : "linear");
    // A3 chỉ cho POLICY B2.3. STOP thường và emergency zero không
    // đòi quyền chuyển động. Giữ mốc read_* của oracle cũ sau CAS.
    if (!stop && !callback_fault_flags_.Acquire()) return false;
    AxisInterlock::Release release{stop ? nullptr : &callback_fault_flags_};
    if (!stop) MECANUM_BACKEND_TRACE(r1_boundary_for_test_, angular ? "read_A" : "read_L");
#ifdef MECANUM_BACKEND_TEST_IO
    if (CaptureAxis(ecm, angular, v)) return true;
#endif
    if (angular) base_link_.SetAngularVelocity(ecm, {v[0], v[1], v[2]});
    else base_link_.SetLinearVelocity(ecm, {v[0], v[1], v[2]});
    return true;
  }

  template <typename Writer>
  void EmitStructuredDiagnostic(Writer &&writer)
  {
    std::lock_guard<std::mutex> lock(structured_event_log_mutex_);
    std::forward<Writer>(writer)();
  }

  void ApplyContactCoverageFault(
      const gz::sim::UpdateInfo &info)
  {
    if (contact_coverage_fault_mode_ != "mask_coverage_after_verified" ||
        contact_coverage_fault_fired_ || !contact_capability_verified_)
      return;
    const auto query_ack_ns =
        contact_coverage_fault_query_ack_ns_.load(std::memory_order_acquire);
    if (query_ack_ns <= 0) return;
    // The 500 ms delay is part of the R05 trigger. Do not pin a physics
    // iteration before that delay: the old value could pass while waiting,
    // making the later "masked" event leave every coverage sample intact.
    const auto steady_now_ns = steady_clock_now_();
    if (steady_now_ns < query_ack_ns + 500'000'000)
      return;
    if (contact_coverage_fault_target_iteration_ == 0)
    {
      contact_coverage_fault_target_iteration_ = info.iterations;
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_CONTACT_COVERAGE_FAULT_ARMED mode="
            << contact_coverage_fault_mode_
            << " iteration=" << contact_coverage_fault_target_iteration_
            << " capability_revision=" << capability_revision_
            << " query_ack_ns=" << query_ack_ns
            << " trigger_steady_ns=" << steady_now_ns << std::endl;
        std::fflush(stdout);
      });
    }
    if (info.iterations < contact_coverage_fault_target_iteration_)
      return;

    gz::sim::Entity selected = gz::sim::kNullEntity;
    std::string selected_name;
    for (const auto &[entity, name] : collision_entity_names_)
    {
      if (selected == gz::sim::kNullEntity || name < selected_name)
      {
        selected = entity;
        selected_name = name;
      }
    }
    if (selected == gz::sim::kNullEntity)
    {
      SetFault(BackendState::FAULT_CONTACT_COVERAGE,
               "contact_fault_has_no_pinned_collision_component");
      contact_coverage_fault_fired_ = true;
      return;
    }
    const auto bit = collision_contact_bits_.find(selected);
    if (bit == collision_contact_bits_.end())
    {
      SetFault(BackendState::FAULT_CONTACT_COVERAGE,
               "contact_fault_has_no_pinned_collision_coverage_bit");
      contact_coverage_fault_fired_ = true;
      return;
    }
    contact_coverage_fault_target_entity_ = selected;
    contact_coverage_fault_target_bit_ = bit->second;
    contact_coverage_fault_fired_ = true;
    EmitStructuredDiagnostic([&]() {
      gzmsg << "B23_CONTACT_COVERAGE_MASKED mode="
          << contact_coverage_fault_mode_ << " entity=" << selected_name
          << " entity_id=" << selected << " iteration=" << info.iterations
          << " masked=1" << std::endl;
      std::fflush(stdout);
    });
  }

  void ValidateNormalContext(const gz::sim::EntityComponentManager &ecm,
      std::int64_t sim_ns, std::int64_t steady_ns)
  {
    if (contact_probe_only_) return;
    if (contact_capability_verified_)
    {
      const auto *engine = ecm.Component<gz::sim::components::PhysicsEnginePlugin>(
          world_entity_);
      if (!engine || engine->Data() != proof_physics_engine_plugin_ ||
          ResolvePhysicsEngineLibrary(engine->Data()) !=
              observed_engine_plugin_path_)
        SetFault(BackendState::FAULT_CONTEXT,
                 "observed_physics_engine_identity_changed");
    }
    if (sim_ns < last_sim_ns_)
    {
      probe_machine_.Invalidate();
      {
        std::lock_guard<std::mutex> lock(callback_mutex_);
        if (gate_) gate_->Invalidate("simulation_clock_rollback");
      }
      SetFault(BackendState::FAULT_CLOCK, "simulation_clock_rollback");
    }
    if (sim_ns > last_sim_ns_)
    {
      last_sim_ns_ = sim_ns;
      last_sim_advance_steady_ns_ = steady_ns;
    }
  }

  void ClearContactCapability()
  {
    // Chỉ update/shutdown ghi proof; callback đọc generation atomic, không đọc
    // bool/state machine đang bị update. Không khóa callback_mutex_ lồng nhau.
    if (contact_capability_verified_)
      contact_proof_generation_.fetch_add(1, std::memory_order_release);
    contact_capability_verified_ = false;
  }

  void CaptureContactOnlyContext(std::int64_t sim_ns)
  {
    proof_backend_instance_id_ = backend_instance_id_;
    proof_session_id_ = session_id_;
    proof_config_hash_ = config_hash_;
    proof_asset_manifest_hash_ = asset_manifest_hash_;
    proof_world_name_ = world_name_;
    contact_only_engine_fingerprint_ = proof_physics_engine_fingerprint_sha256_;
    last_probe_sim_ns_ = sim_ns;
  }

  void ValidateContactOnlyContext(
      const gz::sim::EntityComponentManager &ecm, std::int64_t sim_ns)
  {
    if (!contact_probe_only_ || (!probe_machine_.Running() && !contact_capability_verified_))
      return;
    const auto *engine = ecm.Component<gz::sim::components::PhysicsEnginePlugin>(world_entity_);
    const auto *world = ecm.Component<gz::sim::components::Name>(world_entity_);
    if (gate_ || control_session_bound_ || proof_backend_instance_id_ != backend_instance_id_ ||
        proof_session_id_ != session_id_ || proof_config_hash_ != config_hash_ ||
        proof_asset_manifest_hash_ != asset_manifest_hash_ || proof_world_name_ != world_name_ ||
        !world || world->Data() != world_name_ || !engine ||
        ResolvePhysicsEngineLibrary(engine->Data()).string() != observed_engine_plugin_path_ ||
        contact_only_engine_fingerprint_ != proof_physics_engine_fingerprint_sha256_)
      SetFault(BackendState::FAULT_CONTEXT, "contact_only_context_identity_changed");
    if (sim_ns < last_probe_sim_ns_)
      SetFault(BackendState::FAULT_CLOCK, "contact_only_clock_rollback");
    last_probe_sim_ns_ = sim_ns;
  }

  std::atomic_bool shutdown_started_{};

  void Shutdown()
  {
    bool expected = false;
    if (!shutdown_started_.compare_exchange_strong(expected, true)) return;
    if (contact_probe_only_)
    {
      ClearContactCapability();
      probe_machine_.Invalidate();
      probe_running_ = false;
    }
    if (initialization_state_ == InitializationState::PENDING)
    {
      initialization_state_ = InitializationState::CANCELLED;
      pending_sdf_.reset();
    }
    CloseProbeServiceMailbox();
    { std::lock_guard<std::mutex> lock(pause_mailbox_->mutex); pause_mailbox_->closed = true; }
    configured_ = false;
    runtime_resources_ready_ = false;
    policy_open_ = false;
    local_zero_override_ = true;
    if (receipt_executor_) receipt_executor_->cancel();
    if (executor_) executor_->cancel();
    if (receipt_executor_thread_.joinable()) receipt_executor_thread_.join();
    if (executor_thread_.joinable()) executor_thread_.join();
    FlushQueueFaultDiagnostics();
    // All executor producers are joined. The trace mutex also excludes a
    // simulation status publisher already in flight before END and close.
    {
      std::lock_guard<std::recursive_mutex> trace_lock(heartbeat_trace_mutex_);
      if (heartbeat_trace_writer_)
      {
        if (hbtrace_append(heartbeat_trace_writer_, 3,
                           hbtrace_clock_monotonic_ns(), 0, nullptr, 0) != 1)
          heartbeat_trace_error_ = "backend_trace_end_failed_or_overflow";
        hbtrace_close(heartbeat_trace_writer_);
        heartbeat_trace_writer_ = nullptr;
      }
    }
    control_service_.reset();
    probe_spawn_client_.reset();
    probe_pose_client_.reset();
    probe_delete_client_.reset();
    reset_pause_client_.reset();
    receipt_sub_.reset();
    receipt_node_.reset();
    twist_sub_.reset();
    safety_sub_.reset();
    state_pub_.reset();
    gt_publisher_.reset();
    gt_pub_.reset();
    receipt_executor_.reset();
    executor_.reset();
    node_.reset();
    if (context_ && context_->is_valid()) context_->shutdown("backend shutdown");
    context_.reset();
    for (auto resource = runtime_resource_releases_.rbegin();
         resource != runtime_resource_releases_.rend(); ++resource)
    {
      try
      {
        resource->second();
      }
      catch (...)
      {
        // Cleanup remains best-effort and fail-closed; continue releasing
        // every owned resource even if one injected/native release fails.
      }
    }
    runtime_resource_releases_.clear();
    gate_.reset();
    contact_coverage_.reset();
  }

  void InitializeHeartbeatTrace()
  {
    std::lock_guard<std::recursive_mutex> trace_lock(heartbeat_trace_mutex_);
    if (shutdown_started_.load()) return;
    const char *enabled = std::getenv("MECANUM_B2_HEARTBEAT_DIAGNOSTICS");
    if (!enabled || std::string(enabled) != "1") return;
    const char *path = std::getenv("MECANUM_B2_HEARTBEAT_BACKEND_FILE");
    const char *collection = std::getenv("MECANUM_B2_HEARTBEAT_COLLECTION_ID");
    const char *session = std::getenv("MECANUM_B2_HEARTBEAT_SESSION_ID");
    const char *config = std::getenv("MECANUM_B2_HEARTBEAT_CONFIG_HASH");
    const char *world = std::getenv("MECANUM_B2_HEARTBEAT_WORLD");
    const char *clock = std::getenv("MECANUM_B2_HEARTBEAT_CLOCK");
    const char *provenance = std::getenv("MECANUM_B2_HEARTBEAT_CLOCK_PROVENANCE");
    std::uint64_t device = 0, inode = 0;
    if (!path || !collection || !session || !config || !world || !clock ||
        !provenance || session_id_ != session || config_hash_ != config ||
        world_name_ != world || std::string(clock) != "CLOCK_MONOTONIC" ||
        TraceClockFingerprint() != provenance ||
        !TraceEnvU64("MECANUM_B2_HEARTBEAT_BACKEND_DEVICE", device) ||
        !TraceEnvU64("MECANUM_B2_HEARTBEAT_BACKEND_INODE", inode))
    {
      heartbeat_trace_error_ = "backend_trace_binding_or_clock_mismatch";
      return;
    }
    heartbeat_trace_writer_ = hbtrace_open_path(
        path, device, inode, 524288, collection, session, backend_instance_id_,
        config, world, clock, "backend", provenance);
    if (!heartbeat_trace_writer_)
    {
      heartbeat_trace_error_ = "backend_trace_open_failed";
      return;
    }
    if (hbtrace_append(heartbeat_trace_writer_, 1,
                       hbtrace_clock_monotonic_ns(), 0, nullptr, 0) != 1)
    {
      heartbeat_trace_error_ = "backend_trace_begin_failed";
      hbtrace_close(heartbeat_trace_writer_);
      heartbeat_trace_writer_ = nullptr;
    }
  }

  void RecordHeartbeatTrace(std::uint8_t event, std::uint64_t sequence)
  {
    std::lock_guard<std::recursive_mutex> trace_lock(heartbeat_trace_mutex_);
    if (!heartbeat_trace_writer_) return;
    if (heartbeat_trace_append_hook_for_test_)
      heartbeat_trace_append_hook_for_test_();
    const unsigned char payload[1]{event};
    if (hbtrace_append(heartbeat_trace_writer_, 2,
                       hbtrace_clock_monotonic_ns(), sequence, payload, 1) != 1)
      heartbeat_trace_error_ = "backend_trace_append_failed_or_overflow";
  }

  struct PendingControl
  {
    ControlRequest request;
    std::vector<std::uint8_t> request_bytes;
    std::int64_t ingress_steady_ns{};
  };
  struct PauseAck { std::uint64_t request_sequence; bool success; std::int64_t received_ns; };
  struct PauseMailbox
  {
    std::mutex mutex;
    std::deque<PauseAck> results;
    bool closed{}, overflow{};
    std::function<void()> publish_overflow;
  };
  struct PauseIntent
  {
    std::uint64_t request_sequence{}, revision{}, arm_iteration{};
    std::int64_t enter_deadline_ns{}, mutation_deadline_ns{}, dispatched_ns{}, edge_ns{};
    std::uint64_t edge_iteration{};
    std::int64_t edge_sim_ns{};
    std::optional<PauseAck> ack;
  };
  struct CachedControl
  {
    std::vector<std::uint8_t> request_bytes;
    ControlResponse response;
    std::uint64_t contact_proof_generation{};
  };

  void CloseProbeServiceMailbox()
  {
    if (!probe_service_mailbox_) return;
    bool report_residue = false;
    {
      std::lock_guard<std::mutex> lock(probe_service_mailbox_->mutex);
      probe_service_mailbox_->closed = true;
      const bool owned_fixture_or_spawn = probe_spawn_inflight_ ||
          late_spawn_cleanup_pending_ || probe_machine_.NeedsCleanup();
      const bool pending_spawn_result = std::any_of(
          probe_service_mailbox_->results.begin(),
          probe_service_mailbox_->results.end(), [](const auto &result) {
            return result.kind == ProbeServiceKind::Spawn && result.success;
          });
      report_residue = owned_fixture_or_spawn || pending_spawn_result ||
          probe_service_mailbox_->possible_fixture_residue;
      probe_service_mailbox_->possible_fixture_residue |= report_residue;
    }
    if (report_residue)
      gzwarn << "backend_shutdown_with_probe_fixture_ownership_unresolved_"
             << "residue_possible\n";
  }

  void ProcessProbeServiceResults(
      const gz::sim::UpdateInfo &info,
      std::int64_t steady_now_ns)
  {
    std::deque<ProbeServiceResult> results;
    {
      std::lock_guard<std::mutex> lock(probe_service_mailbox_->mutex);
      results.swap(probe_service_mailbox_->results);
      if (probe_service_mailbox_->queue_overflow)
      {
        RecordQueueFault(0, "probe_service_results", "capacity=8");
        probe_service_mailbox_->queue_overflow = false;
      }
    }
    for (const auto &result : results)
    {
      if (result.start_sequence != probe_machine_.StartSequence()) continue;
      const auto phase_before = probe_machine_.Phase();
      if (result.kind == ProbeServiceKind::Spawn)
      {
        probe_spawn_inflight_ = false;
        const auto completed = probe_machine_.SpawnCompleted(result.success);
        gzmsg << "B23_CONTACT_SPAWN_RESULT session=" << session_id_
              << " backend=" << backend_instance_id_
              << " request_sequence=" << result.start_sequence
              << " success=" << result.success
              << " accepted=" << completed
              << " phase=" << static_cast<int>(probe_machine_.Phase())
              << std::endl;
        if (!completed && result.success &&
            (probe_machine_.Phase() == ProbePhase::Cancelled ||
             probe_machine_.Phase() == ProbePhase::Failed))
          late_spawn_cleanup_pending_ = true;
      }
      else if (result.kind == ProbeServiceKind::Lift)
      {
        probe_machine_.LiftCompleted(result.success);
        if (result.success)
          probe_lift_ack_iteration_ = physics_iteration_;
      }
      else if (result.kind == ProbeServiceKind::Remove)
        probe_machine_.RemoveCompleted(result.success);
      if (!result.success)
      {
        probe_running_ = false;
        ClearContactCapability();
        probe_reason_ = "probe_world_service_failed";
      }
      const char *kind = result.kind == ProbeServiceKind::Spawn ? "spawn" :
          result.kind == ProbeServiceKind::Lift ? "lift" : "remove";
      gzmsg << "B23_CONTACT_SERVICE_RESULT session=" << session_id_
            << " backend=" << backend_instance_id_
            << " request_sequence=" << result.start_sequence
            << " kind=" << kind << " success=" << result.success
            << " phase_before=" << static_cast<int>(phase_before)
            << " phase_after=" << static_cast<int>(probe_machine_.Phase())
            << " iteration=" << info.iterations
            << " stamp_ns=" << TimeNs(info)
            << " steady_ns=" << steady_now_ns
            << " reason=" << (result.success ? "none" : "probe_world_service_failed")
            << std::endl;
    }
  }

  void RequestProbeSpawn(gz::sim::EntityComponentManager &ecm)
  {
    if (!probe_transport_.spawn_ready || !probe_transport_.spawn ||
        !probe_transport_.spawn_ready() ||
        !std::filesystem::is_regular_file(probe_model_sdf_path_))
    {
      probe_machine_.SpawnCompleted(false);
      return;
    }
    auto request = std::make_shared<SpawnEntity::Request>();
    request->entity_factory.name = "b2_capability_probe";
    request->entity_factory.allow_renaming = false;
    request->entity_factory.sdf_filename = probe_model_sdf_path_;
    request->entity_factory.relative_to = "world";
    request->entity_factory.pose.position.x = -2.0;
    request->entity_factory.pose.position.y = 0.0;
    request->entity_factory.pose.position.z = 0.07;
    request->entity_factory.pose.orientation.w = 1.0;
    const auto start_sequence = probe_machine_.StartSequence();
    probe_spawn_baseline_entity_ids_ = FindProbeModels(ecm);
    probe_spawn_inflight_ = true;
    probe_transport_.spawn(*request,
        [mailbox = probe_service_mailbox_, start_sequence](bool success) {
      backend_detail::EnqueueProbeServiceResult(
          mailbox, start_sequence, ProbeServiceKind::Spawn, success);
    });
    probe_spawn_sent_ = true;
  }

  bool IsInBoundWorld(
      gz::sim::Entity entity,
      const gz::sim::EntityComponentManager &ecm) const
  {
    std::unordered_set<gz::sim::Entity> visited;
    while (entity != gz::sim::kNullEntity && visited.insert(entity).second)
    {
      if (ecm.Component<gz::sim::components::World>(entity))
      {
        const auto *name = ecm.Component<gz::sim::components::Name>(entity);
        return name && name->Data() == world_name_;
      }
      const auto *parent = ecm.Component<gz::sim::components::ParentEntity>(entity);
      if (!parent) return false;
      entity = parent->Data();
    }
    return false;
  }

  std::vector<gz::sim::Entity> FindProbeModels(
      const gz::sim::EntityComponentManager &ecm) const
  {
    std::vector<gz::sim::Entity> matches;
    ecm.Each<gz::sim::components::Model, gz::sim::components::Name>(
        [&](const gz::sim::Entity &entity,
            const gz::sim::components::Model *,
            const gz::sim::components::Name *name) {
          if (name && name->Data() == "b2_capability_probe" &&
              IsInBoundWorld(entity, ecm))
            matches.push_back(entity);
          return true;
        });
    return matches;
  }

  bool ResolveProbeFixture(gz::sim::EntityComponentManager &ecm)
  {
    const auto models = FindProbeModels(ecm);
    if (models.empty()) return false;
    if (models.size() != 1 ||
        gz::sim::scopedName(*models.begin(), ecm, "::", false) !=
            world_name_ + "::b2_capability_probe" ||
        gz::sim::entityTypeId(*models.begin(), ecm) !=
            gz::sim::components::Model::typeId)
    {
      probe_reason_ = "probe_fixture_model_identity_invalid";
      gzerr << "B23_CONTACT_FIXTURE_BINDING_FAILED session=" << session_id_
            << " backend=" << backend_instance_id_ << " reason="
            << probe_reason_ << " model_count=" << models.size() << std::endl;
      probe_machine_.Invalidate();
      return false;
    }
    std::vector<gz::sim::Entity> collisions;
    ecm.Each<gz::sim::components::Name>(
        [&](const gz::sim::Entity &entity,
            const gz::sim::components::Name *name) {
          if (name && name->Data() == "collision" &&
              ecm.Component<gz::sim::components::Collision>(entity) &&
              IsInBoundWorld(entity, ecm) &&
              gz::sim::scopedName(entity, ecm, "::", false) ==
                world_name_ + "::b2_capability_probe::link::collision")
            collisions.push_back(entity);
          return true;
        });
    std::vector<gz::sim::Entity> sensors;
    ecm.Each<gz::sim::components::Name>(
        [&](const gz::sim::Entity &entity,
            const gz::sim::components::Name *name) {
          if (name && name->Data() == "contact_sensor" &&
              ecm.Component<gz::sim::components::ContactSensor>(entity) &&
              IsInBoundWorld(entity, ecm) &&
              gz::sim::scopedName(entity, ecm, "::", false) ==
                world_name_ + "::b2_capability_probe::link::contact_sensor")
            sensors.push_back(entity);
          return true;
        });
    if (collisions.size() != 1 ||
        sensors.size() != 1)
    {
      probe_reason_ = "probe_fixture_collision_or_sensor_cardinality_invalid";
      gzerr << "B23_CONTACT_FIXTURE_BINDING_FAILED session=" << session_id_
            << " backend=" << backend_instance_id_ << " reason="
            << probe_reason_ << " model_count=" << models.size()
            << " collision_count=" << collisions.size()
            << " sensor_count=" << sensors.size() << std::endl;
      probe_machine_.Invalidate();
      return false;
    }
    const auto *sensor = ecm.Component<gz::sim::components::ContactSensor>(
        *sensors.begin());
    const auto sensor_sdf = sensor ? sensor->Data() : nullptr;
    const auto *collision_parent = ecm.Component<gz::sim::components::ParentEntity>(
        *collisions.begin());
    const auto *sensor_parent = ecm.Component<gz::sim::components::ParentEntity>(
        *sensors.begin());
    const auto link_entity = collision_parent ? collision_parent->Data() :
        gz::sim::kNullEntity;
    const auto *link_component =
        ecm.Component<gz::sim::components::Link>(link_entity);
    const auto *link_parent =
        ecm.Component<gz::sim::components::ParentEntity>(link_entity);
    if (!sensor_sdf || !sensor_sdf->HasElement("contact") ||
        sensor_sdf->GetElement("contact")->Get<std::string>(
            "collision", "").first != "collision" ||
        !collision_parent || !sensor_parent ||
        sensor_parent->Data() != link_entity || !link_component ||
        !link_parent || link_parent->Data() != *models.begin())
    {
      probe_reason_ = "probe_fixture_sensor_collision_binding_invalid";
      gzerr << "B23_CONTACT_FIXTURE_BINDING_FAILED session=" << session_id_
            << " backend=" << backend_instance_id_ << " reason="
            << probe_reason_ << " sensor_data=" << (sensor_sdf != nullptr)
            << " contact_element="
            << (sensor_sdf && sensor_sdf->HasElement("contact"))
            << " collision_parent=" << (collision_parent != nullptr)
            << " sensor_parent=" << (sensor_parent != nullptr)
            << " link_component=" << (link_component != nullptr)
            << " link_parent=" << (link_parent != nullptr) << std::endl;
      probe_machine_.Invalidate();
      return false;
    }
    if (!ecm.Component<gz::sim::components::WorldPose>(link_entity))
    {
      // SDF entity creation does not guarantee WorldPose on a link. Request
      // it through mutable ECM; its initial value is not an achieved pose.
      ecm.CreateComponent(
          link_entity,
          gz::sim::components::WorldPose(gz::math::Pose3d{}));
      probe_pose_component_request_iteration_ = physics_iteration_;
    }
    if (probe_link_entity_ != link_entity)
    {
      probe_link_entity_ = link_entity;
      probe_pose_component_request_iteration_ = physics_iteration_;
    }
    probe_sensor_entity_ = *sensors.begin();
    return probe_machine_.BindFixture(
        *models.begin(), *collisions.begin(), floor_collision_entity_);
  }

  void RequestProbeLift()
  {
    if (!probe_transport_.pose_ready || !probe_transport_.set_pose ||
        !probe_transport_.pose_ready())
    {
      probe_machine_.LiftRequested();
      probe_machine_.LiftCompleted(false);
      return;
    }
    if (!probe_machine_.LiftRequested()) return;
    probe_lift_request_iteration_ = physics_iteration_;
    auto request = std::make_shared<SetEntityPose::Request>();
    request->entity.id = probe_machine_.ModelEntity();
    request->entity.name = "b2_capability_probe";
    request->entity.type = ros_gz_interfaces::msg::Entity::MODEL;
    request->pose.position.x = -2.0;
    request->pose.position.y = 0.0;
    request->pose.position.z = 0.20;
    request->pose.orientation.w = 1.0;
    const auto start_sequence = probe_machine_.StartSequence();
    probe_transport_.set_pose(*request,
        [mailbox = probe_service_mailbox_, start_sequence](bool success) {
      backend_detail::EnqueueProbeServiceResult(
          mailbox, start_sequence, ProbeServiceKind::Lift, success);
    });
    probe_lift_sent_ = true;
  }

  void RequestProbeRemoval()
  {
    if (!probe_transport_.remove_ready || !probe_transport_.remove ||
        !probe_transport_.remove_ready()) return;
    if (!probe_machine_.RemoveRequested()) return;
    auto request = std::make_shared<DeleteEntity::Request>();
    request->entity.id = probe_machine_.ModelEntity();
    request->entity.name = "b2_capability_probe";
    request->entity.type = ros_gz_interfaces::msg::Entity::MODEL;
    const auto start_sequence = probe_machine_.StartSequence();
    probe_transport_.remove(*request,
        [mailbox = probe_service_mailbox_, start_sequence](bool success) {
      backend_detail::EnqueueProbeServiceResult(
          mailbox, start_sequence, ProbeServiceKind::Remove, success);
    });
    probe_remove_sent_ = true;
  }

  static std::string Sha256(const std::string &input)
  {
    unsigned char digest[SHA256_DIGEST_LENGTH]{};
    SHA256(reinterpret_cast<const unsigned char *>(input.data()),
           input.size(), digest);
    std::ostringstream out;
    out << std::hex << std::setfill('0');
    for (const auto value : digest) out << std::setw(2) << unsigned(value);
    return out.str();
  }

  static std::filesystem::path ResolvePhysicsEngineLibrary(
      const std::string &plugin)
  {
    if (plugin.empty()) return {};
    std::filesystem::path library(plugin);
    if (!library.is_absolute())
    {
      gz::common::SystemPaths paths;
      paths.SetPluginPathEnv("GZ_SIM_PHYSICS_ENGINE_PATH");
      const auto resolved = paths.FindSharedLibrary(plugin);
      if (resolved.empty()) return {};
      library = resolved;
    }
    std::error_code path_error;
    library = std::filesystem::canonical(library, path_error);
    if (path_error || !std::filesystem::is_regular_file(library)) return {};
    return library;
  }

  void CapturePhysicsEngineFingerprint(
      const gz::sim::EntityComponentManager &ecm)
  {
    const auto fail = [this](const std::string &reason) {
      engine_fingerprint_reason_ = reason;
      SetFault(BackendState::FAULT_CONTEXT, reason);
    };
    const auto *engine = ecm.Component<gz::sim::components::PhysicsEnginePlugin>(
        world_entity_);
    if (!engine || engine->Data().empty())
    {
      fail("physics_engine_plugin_identity_missing");
      return;
    }
    const auto library = ResolvePhysicsEngineLibrary(engine->Data());
    if (library.empty())
    {
      fail("physics_engine_plugin_binary_unresolved:" + engine->Data());
      return;
    }
    std::ifstream input(library, std::ios::binary);
    if (!input)
    {
      fail("physics_engine_plugin_binary_unreadable:" + library.string());
      return;
    }
    std::unique_ptr<EVP_MD_CTX, decltype(&EVP_MD_CTX_free)> context(
        EVP_MD_CTX_new(), EVP_MD_CTX_free);
    if (!context || EVP_DigestInit_ex(context.get(), EVP_sha256(), nullptr) != 1)
    {
      fail("physics_engine_fingerprint_initialization_failed");
      return;
    }
    std::array<char, 64 * 1024> block{};
    while (input)
    {
      input.read(block.data(), static_cast<std::streamsize>(block.size()));
      const auto count = input.gcount();
      if (count > 0 && EVP_DigestUpdate(
            context.get(), block.data(), static_cast<std::size_t>(count)) != 1)
      {
        fail("physics_engine_fingerprint_update_failed");
        return;
      }
    }
    if (!input.eof())
    {
      fail("physics_engine_plugin_binary_read_failed");
      return;
    }
    std::array<unsigned char, EVP_MAX_MD_SIZE> digest{};
    unsigned int digest_size = 0;
    if (EVP_DigestFinal_ex(
          context.get(), digest.data(), &digest_size) != 1 ||
        digest_size != SHA256_DIGEST_LENGTH)
    {
      fail("physics_engine_fingerprint_finalization_failed");
      return;
    }
    std::ostringstream out;
    out << std::hex << std::setfill('0');
    for (unsigned int index = 0; index < digest_size; ++index)
      out << std::setw(2) << unsigned(digest[index]);
    observed_engine_plugin_path_ = library.string();
    proof_physics_engine_fingerprint_sha256_ = out.str();
    engine_fingerprint_reason_.clear();
  }

  void RecordVerifiedProbeProof(
      const gz::sim::EntityComponentManager &ecm,
      std::int64_t sim_stamp_ns)
  {
    const auto *engine = ecm.Component<gz::sim::components::PhysicsEnginePlugin>(
        world_entity_);
    if (!engine || engine->Data().empty() ||
        probe_machine_.ModelEntity() == 0 || probe_machine_.CollisionEntity() == 0)
    {
      probe_machine_.Invalidate();
      ClearContactCapability();
      probe_reason_ = "observed_physics_engine_or_probe_identity_missing";
      return;
    }
    const auto resolved_engine_path =
        ResolvePhysicsEngineLibrary(engine->Data()).string();
    if (resolved_engine_path != observed_engine_plugin_path_ ||
        proof_physics_engine_fingerprint_sha256_.size() != 64)
    {
      probe_machine_.Invalidate();
      ClearContactCapability();
      probe_reason_ = "observed_physics_engine_binary_fingerprint_unavailable:" +
          resolved_engine_path + ":" + observed_engine_plugin_path_;
      return;
    }
    std::vector<std::string> names;
    names.reserve(collision_bits_.size());
    for (const auto &[name, bit] : collision_bits_)
    {
      (void)bit;
      names.push_back(name);
    }
    std::sort(names.begin(), names.end());
    std::ostringstream registry;
    for (const auto &name : names)
      registry << name << '|'
               << (wheel_floor_collisions_.find(name) !=
                       wheel_floor_collisions_.end() ? "wheel" : "solid")
               << '\n';
    proof_collision_registry_sha256_ = Sha256(registry.str());
    proof_physics_engine_plugin_ = engine->Data();
    proof_gz_sim_version_ = GZ_SIM_VERSION_FULL;
    proof_world_name_ = world_name_;
    proof_probe_model_name_ = world_name_ + "::b2_capability_probe";
    proof_probe_collision_name_ = proof_probe_model_name_ + "::link::collision";
    proof_floor_collision_name_ = world_name_ + "::ground_plane::link::collision";
    proof_contact_first_iteration_ = probe_machine_.FirstContactIteration();
    proof_contact_last_iteration_ = probe_machine_.LastContactIteration();
    proof_contact_first_stamp_ns_ = probe_machine_.FirstContactStampNs();
    proof_contact_last_stamp_ns_ = probe_machine_.LastContactStampNs();
    proof_empty_first_iteration_ = probe_machine_.FirstEmptyIteration();
    proof_empty_last_iteration_ = probe_machine_.LastEmptyIteration();
    proof_empty_first_stamp_ns_ = probe_machine_.FirstEmptyStampNs();
    proof_empty_last_stamp_ns_ = probe_machine_.LastEmptyStampNs();
    proof_stamp_ns_ = sim_stamp_ns;
    proof_backend_instance_id_ = backend_instance_id_;
    proof_session_id_ = session_id_;
    proof_config_hash_ = config_hash_;
    proof_asset_manifest_hash_ = asset_manifest_hash_;
    contact_capability_verified_ = true;
    ++capability_revision_;
    probe_reason_.clear();
  }

  void PopulateProbeResponse(ControlResponse &response) const
  {
    response.contact_capability_state = contact_capability_verified_ ?
        ControlResponse::CAPABILITY_VERIFIED :
        (probe_machine_.Running() ? ControlResponse::CAPABILITY_RUNNING :
         (probe_machine_.Phase() == ProbePhase::Failed ||
          probe_machine_.Phase() == ProbePhase::Cancelled ?
            ControlResponse::CAPABILITY_FAILED : ControlResponse::CAPABILITY_UNKNOWN));
    response.capability_revision = capability_revision_;
    // Không xuất counter/stamp của proof cũ trong QUERY mới sau thu hồi.
    if (!contact_capability_verified_ && !probe_machine_.Running())
      return;
    response.proof_backend_instance_id = contact_capability_verified_ ?
        proof_backend_instance_id_ : 0;
    if (contact_capability_verified_)
    {
      response.proof_session_id = proof_session_id_;
      response.proof_config_hash = proof_config_hash_;
      response.proof_asset_manifest_sha256 = proof_asset_manifest_hash_;
      response.proof_collision_registry_sha256 = proof_collision_registry_sha256_;
      response.proof_world_name = proof_world_name_;
      response.proof_physics_engine_plugin = proof_physics_engine_plugin_;
      response.proof_gz_sim_version = proof_gz_sim_version_;
      response.proof_physics_engine_fingerprint_sha256 =
          proof_physics_engine_fingerprint_sha256_;
      response.probe_model_scoped_name = proof_probe_model_name_;
      response.probe_model_entity_id = probe_machine_.ModelEntity();
      response.probe_collision_scoped_name = proof_probe_collision_name_;
      response.probe_collision_entity_id = probe_machine_.CollisionEntity();
      response.floor_collision_scoped_name = proof_floor_collision_name_;
      response.floor_collision_entity_id = probe_machine_.FloorEntity();
    }
    response.contact_sample_count = probe_machine_.ContactSampleCount();
    response.contact_first_iteration = probe_machine_.FirstContactIteration();
    response.contact_last_iteration = probe_machine_.LastContactIteration();
    response.covered_empty_sample_count = probe_machine_.EmptySampleCount();
    response.empty_first_iteration = probe_machine_.FirstEmptyIteration();
    response.empty_last_iteration = probe_machine_.LastEmptyIteration();
    const auto set_time = [](std::int64_t ns, builtin_interfaces::msg::Time &stamp) {
      if (ns < 0) return;
      stamp.sec = static_cast<std::int32_t>(ns / 1'000'000'000LL);
      stamp.nanosec = static_cast<std::uint32_t>(ns % 1'000'000'000LL);
    };
    set_time(probe_machine_.FirstContactStampNs(), response.contact_first_stamp);
    set_time(probe_machine_.LastContactStampNs(), response.contact_last_stamp);
    set_time(probe_machine_.FirstEmptyStampNs(), response.empty_first_stamp);
    set_time(probe_machine_.LastEmptyStampNs(), response.empty_last_stamp);
  }

  void AdvanceContactProbe(
      const gz::sim::UpdateInfo &info,
      gz::sim::EntityComponentManager &ecm,
      std::int64_t steady_now_ns)
  {
    if (late_spawn_cleanup_pending_)
    {
      if (steady_now_ns >= probe_machine_.DeadlineNs())
      {
        late_spawn_cleanup_pending_ = false;
        late_spawn_remove_sent_ = false;
        probe_reason_ = "late_probe_fixture_residue_possible_cleanup_deadline_expired";
        SetFault(BackendState::FAULT_CONTEXT, probe_reason_);
        return;
      }
      const auto observed_models = FindProbeModels(ecm);
      std::vector<gz::sim::Entity> late_models;
      std::copy_if(
          observed_models.begin(), observed_models.end(),
          std::back_inserter(late_models), [this](gz::sim::Entity entity) {
            return std::find(
                probe_spawn_baseline_entity_ids_.begin(),
                probe_spawn_baseline_entity_ids_.end(), entity) ==
                probe_spawn_baseline_entity_ids_.end();
          });
      if (late_models.size() > 1)
      {
        probe_reason_ = "late_probe_fixture_ownership_ambiguous_residue_possible";
        late_spawn_cleanup_pending_ = false;
        SetFault(BackendState::FAULT_CONTEXT, probe_reason_);
        return;
      }
      if (late_models.size() == 1 && !late_spawn_remove_sent_ &&
          steady_now_ns >= probe_machine_.DeadlineNs() -
              ContactProbeMachine::kCleanupReserveNs)
      {
        probe_reason_ =
            "late_owned_probe_fixture_cleanup_reserve_unavailable_residue_possible";
        late_spawn_cleanup_pending_ = false;
        SetFault(BackendState::FAULT_CONTEXT, probe_reason_);
        return;
      }
      if (late_models.size() == 1 && !late_spawn_remove_sent_ &&
          probe_transport_.remove_ready && probe_transport_.remove &&
          probe_transport_.remove_ready())
      {
        auto request = std::make_shared<DeleteEntity::Request>();
        request->entity.id = late_models.front();
        request->entity.name = "b2_capability_probe";
        request->entity.type = ros_gz_interfaces::msg::Entity::MODEL;
        const auto sequence = probe_machine_.StartSequence();
        probe_transport_.remove(*request,
            [mailbox = probe_service_mailbox_, sequence](bool success) {
          backend_detail::EnqueueProbeServiceResult(
              mailbox, sequence, ProbeServiceKind::Remove, success);
        });
        late_spawn_remove_sent_ = true;
      }
      if (late_spawn_remove_sent_ && late_models.empty())
      {
        late_spawn_cleanup_pending_ = false;
        late_spawn_remove_sent_ = false;
        probe_reason_ = "late_owned_probe_fixture_removed_after_abort";
      }
    }
    if (probe_machine_.Running() && probe_machine_.Expire(steady_now_ns))
    {
      probe_reason_ = "probe_deadline_cleanup_reserve_started";
      probe_running_ = false;
    }
    switch (probe_machine_.Phase())
    {
      case ProbePhase::AwaitSpawn:
        if (!probe_spawn_sent_) RequestProbeSpawn(ecm);
        break;
      case ProbePhase::AwaitFixture:
        if (!probe_machine_.NeedsCleanup()) ResolveProbeFixture(ecm);
        break;
      case ProbePhase::AwaitLift:
        if (!probe_lift_sent_) RequestProbeLift();
        break;
      case ProbePhase::AwaitRemove:
      case ProbePhase::Failed:
      case ProbePhase::Cancelled:
        if (probe_machine_.NeedsCleanup() && !probe_remove_sent_ &&
            steady_now_ns < probe_machine_.DeadlineNs() &&
            !late_spawn_cleanup_pending_)
          RequestProbeRemoval();
        break;
      case ProbePhase::AwaitRemoval:
      {
        const auto remaining = FindProbeModels(ecm);
        if (remaining.empty())
        {
          const bool verified = probe_machine_.ObserveRemoval(true);
          probe_running_ = false;
          if (verified)
            RecordVerifiedProbeProof(ecm, TimeNs(info));
          else
            probe_reason_ = "probe_finished_without_complete_verified_proof";
          probe_remove_sent_ = false;
          probe_spawn_sent_ = false;
          probe_lift_sent_ = false;
          if (contact_probe_only_)
            gzmsg << "B22_CONTACT_REMOVAL session=" << session_id_ << " backend="
                  << backend_instance_id_ << " iteration=" << info.iterations
                  << " stamp_ns=" << TimeNs(info) << " absent=1 verified="
                  << contact_capability_verified_ << std::endl;
        }
        break;
      }
      default:
        break;
    }
    if (steady_now_ns >= probe_machine_.DeadlineNs() &&
        probe_machine_.NeedsCleanup())
    {
      probe_running_ = false;
      if (probe_machine_.ModelEntity() != 0)
        probe_reason_ = "probe_cleanup_deadline_expired_fixture_residue_possible";
    }
    if (probe_machine_.Phase() == ProbePhase::Failed ||
        probe_machine_.Phase() == ProbePhase::Cancelled)
      probe_running_ = false;
  }

  void ObserveContactProbe(
      const gz::sim::UpdateInfo &info,
      const gz::sim::EntityComponentManager &ecm,
      std::int64_t sim_stamp_ns)
  {
    const auto phase = probe_machine_.Phase();
    if (phase != ProbePhase::AwaitContact &&
        phase != ProbePhase::AwaitSeparation &&
        phase != ProbePhase::AwaitEmpty)
      return;
    const auto collision_entity = probe_machine_.CollisionEntity();
    const auto *collision = ecm.Component<gz::sim::components::Collision>(
        collision_entity);
    const auto *component = collision ?
        ecm.Component<gz::sim::components::ContactSensorData>(collision_entity) :
        nullptr;
    ProbeObservation observation;
    observation.iteration = info.iterations;
    observation.sim_stamp_ns = sim_stamp_ns;
    observation.component_present = component != nullptr;
    observation.coverage_complete = component != nullptr;
    observation.paused = info.paused;
    if (component)
    {
      const auto &contacts = component->Data();
      for (int index = 0; index < contacts.contact_size(); ++index)
      {
        const auto &contact = contacts.contact(index);
        const auto first = static_cast<gz::sim::Entity>(contact.collision1().id());
        const auto second = static_cast<gz::sim::Entity>(contact.collision2().id());
        const bool fixture_first = first == probe_machine_.CollisionEntity();
        const bool fixture_second = second == probe_machine_.CollisionEntity();
        if (!fixture_first && !fixture_second) continue;
        const auto other = fixture_first ? second : first;
        if (other == probe_machine_.FloorEntity())
        {
          observation.exact_fixture_floor_pair = true;
          const bool this_pair_valid = contact.normal_size() > 0 &&
              contact.normal_size() == contact.depth_size();
          if (this_pair_valid)
          {
            bool valid = true;
            for (int normal_index = 0;
                 normal_index < contact.normal_size(); ++normal_index)
            {
              const auto &normal = contact.normal(normal_index);
              const auto depth = contact.depth(normal_index);
              const double norm = std::sqrt(normal.x()*normal.x() +
                  normal.y()*normal.y() + normal.z()*normal.z());
              if (!std::isfinite(normal.x()) || !std::isfinite(normal.y()) ||
                  !std::isfinite(normal.z()) || !std::isfinite(depth) ||
                  norm <= 0.0 || depth < 0.0)
                valid = false;
            }
            observation.normal_depth_valid = observation.normal_depth_valid || valid;
            if (!valid) observation.coverage_complete = false;
          }
          else
          {
            observation.normal_depth_valid = false;
            observation.coverage_complete = false;
          }
        }
        else if (collision_entity_names_.find(other) != collision_entity_names_.end())
          observation.exact_fixture_robot_pair = true;
        else
          observation.coverage_complete = false;
      }
      if (!observation.exact_fixture_floor_pair)
        observation.normal_depth_valid = true;
    }
    const auto *collision_parent = ecm.Component<gz::sim::components::ParentEntity>(
        probe_machine_.CollisionEntity());
    const auto *probe_pose = ecm.Component<gz::sim::components::WorldPose>(
        probe_link_entity_);
    const auto pose_state = probe_link_entity_ != gz::sim::kNullEntity ?
        ecm.ComponentState(
            probe_link_entity_, gz::sim::components::WorldPose::typeId) :
        gz::sim::ComponentState::NoChange;
    const auto *probe_link_parent = ecm.Component<gz::sim::components::ParentEntity>(
        probe_link_entity_);
    const bool exact_probe_link = collision_parent && probe_pose &&
        collision_parent->Data() == probe_link_entity_ &&
        ecm.Component<gz::sim::components::Link>(probe_link_entity_) &&
        probe_link_parent &&
        probe_link_parent->Data() == probe_machine_.ModelEntity();
    const bool post_physics_measurement = exact_probe_link &&
        pose_state == gz::sim::ComponentState::PeriodicChange &&
        info.iterations > probe_pose_component_request_iteration_ &&
        probe_lift_ack_iteration_ != 0 &&
        info.iterations >= probe_lift_ack_iteration_ &&
        info.iterations > probe_lift_request_iteration_ &&
        info.iterations > last_probe_pose_iteration_;
    observation.fixture_measured_separated = post_physics_measurement &&
        Finite(probe_pose->Data()) && probe_pose->Data().Pos().Z() > 0.07;
    if (observation.fixture_measured_separated)
      last_probe_pose_iteration_ = info.iterations;
    if (contact_probe_only_ && (observation.exact_fixture_floor_pair ||
        observation.fixture_measured_separated || phase == ProbePhase::AwaitEmpty))
    {
      gzmsg << "B22_CONTACT_SAMPLE session=" << session_id_ << " backend="
            << backend_instance_id_ << " iteration=" << info.iterations
            << " stamp_ns=" << sim_stamp_ns << " phase=" << static_cast<int>(phase)
            << " component=" << observation.component_present
            << " coverage=" << observation.coverage_complete
            << " floor_pair=" << observation.exact_fixture_floor_pair
            << " normal_depth_valid=" << observation.normal_depth_valid
            << " separated=" << observation.fixture_measured_separated << std::endl;
      if (component)
      {
        const auto raw = component->Data().ShortDebugString();
        gzmsg << "B22_CONTACT_RAW session=" << session_id_ << " backend="
              << backend_instance_id_ << " iteration=" << info.iterations
              << " raw_bytes=" << raw.size() << " truncated=" << (raw.size() > 8192)
              << " data=" << raw.substr(0, 8192) << std::endl;
      }
    }
    if (!probe_machine_.Observe(observation))
    {
      probe_running_ = false;
      ClearContactCapability();
      probe_reason_ = "probe_contact_coverage_or_identity_invalid";
      gzerr << "B23_CONTACT_OBSERVATION_FAILED session=" << session_id_
            << " backend=" << backend_instance_id_ << " iteration="
            << info.iterations << " stamp_ns=" << sim_stamp_ns << " phase="
            << static_cast<int>(phase) << " component="
            << observation.component_present << " coverage="
            << observation.coverage_complete << " floor_pair="
            << observation.exact_fixture_floor_pair << " robot_pair="
            << observation.exact_fixture_robot_pair << " normal_depth_valid="
            << observation.normal_depth_valid << " separated="
            << observation.fixture_measured_separated << " reason="
            << probe_reason_ << std::endl;
    }
  }

  ControlResponse NewControlResponse(std::uint64_t request_sequence) const
  {
    ControlResponse response;
    response.schema_version = ControlResponse::RESPONSE_SCHEMA_VERSION;
    response.result = ControlResponse::RESULT_REJECTED;
    response.reason_code = ControlResponse::REASON_NONE;
    response.request_sequence = request_sequence;
    response.backend_instance_id = backend_instance_id_;
    response.binding_revision = 0;
    response.applied_binding_revision = 0;
    response.applied_physics_iteration = 0;
    response.applied_sim_stamp.sec = 0;
    response.applied_sim_stamp.nanosec = 0;
    response.contact_capability_state = ControlResponse::CAPABILITY_UNKNOWN;
    response.capability_revision = 0;
    response.proof_backend_instance_id = 0;
    response.proof_session_id.clear();
    response.proof_config_hash.clear();
    response.proof_asset_manifest_sha256.clear();
    response.proof_collision_registry_sha256.clear();
    response.proof_world_name.clear();
    response.proof_physics_engine_plugin.clear();
    response.proof_gz_sim_version.clear();
    response.proof_physics_engine_fingerprint_sha256.clear();
    response.probe_model_scoped_name.clear();
    response.probe_model_entity_id = 0;
    response.probe_collision_scoped_name.clear();
    response.probe_collision_entity_id = 0;
    response.floor_collision_scoped_name.clear();
    response.floor_collision_entity_id = 0;
    response.contact_sample_count = 0;
    response.contact_first_iteration = 0;
    response.contact_last_iteration = 0;
    response.contact_first_stamp.sec = 0;
    response.contact_first_stamp.nanosec = 0;
    response.contact_last_stamp.sec = 0;
    response.contact_last_stamp.nanosec = 0;
    response.covered_empty_sample_count = 0;
    response.empty_first_iteration = 0;
    response.empty_last_iteration = 0;
    response.empty_first_stamp.sec = 0;
    response.empty_first_stamp.nanosec = 0;
    response.empty_last_stamp.sec = 0;
    response.empty_last_stamp.nanosec = 0;
    return response;
  }

  void CacheControlResponse(
      std::uint64_t sequence, std::vector<std::uint8_t> request_bytes,
      ControlResponse response)
  {
    control_cache_[sequence] = {std::move(request_bytes), std::move(response)};
    while (control_cache_.size() > 128)
    {
      auto victim = control_cache_.begin();
      if (victim->first == inhibit_writing_) ++victim;
      control_cache_.erase(victim);
    }
  }

  void CreateActualRuntimeResource(backend_detail::RuntimeResourceKind resource)
  {
    switch (resource)
    {
      case backend_detail::RuntimeResourceKind::Context:
        context_ = std::make_shared<rclcpp::Context>();
        context_->init(0, nullptr);
        if (!context_->is_valid())
          throw std::runtime_error("runtime_context_invalid");
        return;
      case backend_detail::RuntimeResourceKind::Node:
      {
        rclcpp::NodeOptions options;
        options.context(context_);
        node_ = std::make_shared<rclcpp::Node>("mecanum_sim_backend", options);
        if (!node_) throw std::runtime_error("runtime_node_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::ReceiptNode:
      {
        rclcpp::NodeOptions options;
        options.context(context_);
        receipt_node_ = std::make_shared<rclcpp::Node>(
            "mecanum_sim_backend_receipt_ingress", options);
        if (!receipt_node_) throw std::runtime_error("receipt_node_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::ReceiptSubscription:
      {
        const auto qos = rclcpp::QoS(rclcpp::KeepLast(1)).reliable().transient_local();
        receipt_sub_ = receipt_node_->create_subscription<Receipt>(
            "/mecanum/final_issued_command", qos,
            [this](Receipt::ConstSharedPtr msg) { OnReceipt(*msg); });
        if (!receipt_sub_) throw std::runtime_error("receipt_subscription_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::ReceiptExecutor:
      {
        rclcpp::ExecutorOptions options;
        options.context = context_;
        receipt_executor_ = std::make_shared<rclcpp::executors::SingleThreadedExecutor>(
            options);
        if (!receipt_executor_) throw std::runtime_error("receipt_executor_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::ReceiptExecutorNodeRegistration:
        receipt_executor_->add_node(receipt_node_);
        return;
      case backend_detail::RuntimeResourceKind::ReceiptExecutorThread:
        receipt_executor_thread_ = std::thread([this] { receipt_executor_->spin(); });
        if (!receipt_executor_thread_.joinable())
          throw std::runtime_error("receipt_executor_thread_missing");
        return;
      case backend_detail::RuntimeResourceKind::TwistSubscription:
      {
        const auto qos = rclcpp::QoS(rclcpp::KeepLast(1)).reliable().durability_volatile();
        twist_sub_ = node_->create_subscription<geometry_msgs::msg::Twist>(
            "/cmd_vel", qos,
            [this](geometry_msgs::msg::Twist::ConstSharedPtr msg) {
              if (shutdown_started_.load()) return;
              std::lock_guard<std::mutex> lock(callback_mutex_);
              if (shutdown_started_.load()) return;
              captured_twist_ = *msg;
              captured_twist_received_steady_ns_ = steady_clock_now_();
            });
        if (!twist_sub_) throw std::runtime_error("twist_subscription_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::SafetySubscription:
      {
        const auto qos = rclcpp::QoS(rclcpp::KeepLast(10)).reliable().durability_volatile();
        safety_sub_ = node_->create_subscription<SafetyInput>(
            "/mecanum/local_training/safety_input", qos,
            [this](SafetyInput::ConstSharedPtr msg) { OnSafetyInput(*msg); });
        if (!safety_sub_) throw std::runtime_error("safety_subscription_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::BackendStatePublisher:
      {
        const auto qos = rclcpp::QoS(rclcpp::KeepLast(50)).reliable().durability_volatile();
        state_pub_ = node_->create_publisher<BackendState>(
            "/mecanum/local_training/backend_state", qos);
        if (!state_pub_) throw std::runtime_error("backend_state_publisher_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::BackendControlService:
        control_service_ = node_->create_service<BackendControl>(
            "/mecanum/local_training/backend_control",
            [this](const std::shared_ptr<ControlRequest> request,
                   std::shared_ptr<ControlResponse> response) {
              OnBackendControl(*request, *response);
            });
        if (!control_service_) throw std::runtime_error("control_service_missing");
        return;
      case backend_detail::RuntimeResourceKind::ProbeSpawnClient:
        probe_spawn_client_ = node_->create_client<SpawnEntity>(
            "/world/" + world_name_ + "/create");
        if (!probe_spawn_client_) throw std::runtime_error("probe_spawn_client_missing");
        return;
      case backend_detail::RuntimeResourceKind::ProbePoseClient:
        probe_pose_client_ = node_->create_client<SetEntityPose>(
            "/world/" + world_name_ + "/set_pose");
        if (!probe_pose_client_) throw std::runtime_error("probe_pose_client_missing");
        return;
      case backend_detail::RuntimeResourceKind::ProbeDeleteClient:
        probe_delete_client_ = node_->create_client<DeleteEntity>(
            "/world/" + world_name_ + "/remove");
        if (!probe_delete_client_) throw std::runtime_error("probe_remove_client_missing");
        probe_transport_.spawn_ready = [this] {
          return probe_spawn_client_ && probe_spawn_client_->service_is_ready();
        };
        probe_transport_.pose_ready = [this] {
          return probe_pose_client_ && probe_pose_client_->service_is_ready();
        };
        probe_transport_.remove_ready = [this] {
          return probe_delete_client_ && probe_delete_client_->service_is_ready();
        };
        probe_transport_.spawn = [this](
            const SpawnEntity::Request &request,
            std::function<void(bool)> completion) {
          auto req = std::make_shared<SpawnEntity::Request>(request);
          probe_spawn_client_->async_send_request(req,
              [completion = std::move(completion)](
                  rclcpp::Client<SpawnEntity>::SharedFuture future) {
                bool success = false;
                try { success = future.get() && future.get()->success; }
                catch (const std::exception &) { success = false; }
                completion(success);
              });
        };
        probe_transport_.set_pose = [this](
            const SetEntityPose::Request &request,
            std::function<void(bool)> completion) {
          auto req = std::make_shared<SetEntityPose::Request>(request);
          probe_pose_client_->async_send_request(req,
              [completion = std::move(completion)](
                  rclcpp::Client<SetEntityPose>::SharedFuture future) {
                bool success = false;
                try { success = future.get() && future.get()->success; }
                catch (const std::exception &) { success = false; }
                completion(success);
              });
        };
        probe_transport_.remove = [this](
            const DeleteEntity::Request &request,
            std::function<void(bool)> completion) {
          auto req = std::make_shared<DeleteEntity::Request>(request);
          probe_delete_client_->async_send_request(req,
              [completion = std::move(completion)](
                  rclcpp::Client<DeleteEntity>::SharedFuture future) {
                bool success = false;
                try { success = future.get() && future.get()->success; }
                catch (const std::exception &) { success = false; }
                completion(success);
              });
        };
        probe_model_sdf_path_ = ament_index_cpp::get_package_share_directory(
            "ROBOT_URDF_final_description") +
            "/models/b2_contact_probe/model.sdf";
        return;
      case backend_detail::RuntimeResourceKind::ResetPauseClient:
      {
        const char *pause_ack_fault_env = std::getenv("B23_PAUSE_ACK_FAULT");
        const std::string pause_ack_fault = pause_ack_fault_env ? pause_ack_fault_env : "";
        if (!pause_ack_fault.empty() && pause_ack_fault != "delay_1500ms_once" &&
            pause_ack_fault != "drop_once")
          throw std::runtime_error("unsupported_b23_pause_ack_fault");
        auto pause_ack_fault_used = std::make_shared<std::atomic_bool>(false);
        reset_pause_client_ = node_->create_client<backend_detail::ControlWorld>(
            "/world/" + world_name_ + "/control");
        if (!reset_pause_client_) throw std::runtime_error("reset_pause_client_missing");
        reset_pause_ready_ = [this] { return reset_pause_client_ && reset_pause_client_->service_is_ready(); };
        reset_pause_dispatch_ = [this, pause_ack_fault, pause_ack_fault_used](
            std::function<void(bool, std::int64_t)> completion) {
          auto request = std::make_shared<backend_detail::ControlWorld::Request>();
          request->world_control.pause = true;
          const auto clock = steady_clock_now_;
          reset_pause_client_->async_send_request(request,
              [this, completion = std::move(completion), clock, pause_ack_fault,
               pause_ack_fault_used](
                  rclcpp::Client<backend_detail::ControlWorld>::SharedFuture future) {
                bool success = false;
                try { auto response = future.get(); success = response && response->success; }
                catch (const std::exception &) { success = false; }
                const auto response_received_ns = clock();
                EmitStructuredDiagnostic([&]() {
                  gzmsg << "B23_PAUSE_SERVICE_RESPONSE success=" << (success ? 1 : 0)
                      << " received_ns=" << response_received_ns << std::endl;
                  std::fflush(stdout);
                });
                const bool inject = !pause_ack_fault.empty() &&
                    !pause_ack_fault_used->exchange(true, std::memory_order_acq_rel);
                if (inject && pause_ack_fault == "delay_1500ms_once")
                {
                  EmitStructuredDiagnostic([&]() {
                    gzmsg << "B23_PAUSE_ACK_FAULT mode=delay_1500ms_once delay_ms=1500"
                        << std::endl;
                    std::fflush(stdout);
                  });
                  pause_ack_fault_timer_ = node_->create_wall_timer(
                      std::chrono::milliseconds(1500),
                      [this, completion = std::move(completion), clock, success]() {
                        completion(success, clock());
                        if (pause_ack_fault_timer_) pause_ack_fault_timer_->cancel();
                      });
                  return;
                }
                else if (inject && pause_ack_fault == "drop_once")
                {
                  EmitStructuredDiagnostic([&]() {
                    gzmsg << "B23_PAUSE_ACK_FAULT mode=drop_once completion=omitted"
                        << std::endl;
                    std::fflush(stdout);
                  });
                  return;
                }
                completion(success, clock());
              });
        };
        pause_ack_watchdog_timer_ = node_->create_wall_timer(
            std::chrono::milliseconds(10), [this]() {
              ExpireOrCompleteResetPause(steady_clock_now_());
            });
        if (!pause_ack_watchdog_timer_)
          throw std::runtime_error("pause_ack_watchdog_timer_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::Executor:
      {
        rclcpp::ExecutorOptions options;
        options.context = context_;
        executor_ = std::make_shared<rclcpp::executors::SingleThreadedExecutor>(
            options);
        if (!executor_) throw std::runtime_error("backend_executor_missing");
        return;
      }
      case backend_detail::RuntimeResourceKind::ExecutorNodeRegistration:
        executor_->add_node(node_);
        return;
      case backend_detail::RuntimeResourceKind::ExecutorThread:
        executor_thread_ = std::thread([this] { executor_->spin(); });
        if (!executor_thread_.joinable())
          throw std::runtime_error("backend_executor_thread_missing");
        return;
      case backend_detail::RuntimeResourceKind::GazeboTransportNode:
        gt_pub_ = std::make_unique<gz::transport::Node>();
        if (!gt_pub_) throw std::runtime_error("ground_truth_node_missing");
        return;
      case backend_detail::RuntimeResourceKind::GroundTruthPublisher:
        gt_publisher_ = std::make_unique<gz::transport::Node::Publisher>(
            gt_pub_->Advertise<gz::msgs::Odometry>("/b2/ground_truth/odom"));
        if (!gt_publisher_)
          throw std::runtime_error("ground_truth_publisher_missing");
        return;
    }
    throw std::runtime_error("unknown_runtime_resource_kind");
  }

  void OnBackendControl(
      const ControlRequest &request, ControlResponse &response)
  {
    const auto ingress_steady_ns = steady_clock_now_();
    const bool trace_pending_bind =
        request.operation == ControlRequest::OP_BIND_PENDING_STEP;
    const bool trace_contact_query =
        request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
        request.probe_action == ControlRequest::PROBE_ACTION_QUERY;
    std::int64_t callback_mutex_acquired_ns = 0;
    auto trace_contact_query_done = [&, ingress_steady_ns](void *) {
      if (!trace_contact_query && !trace_pending_bind) return;
      const auto completed_ns = steady_clock_now_();
      const auto elapsed_ns = completed_ns - ingress_steady_ns;
      if (trace_pending_bind)
      {
        gzmsg << "B23_BIND_CALLBACK_COMPLETE request="
              << request.request_sequence << " step="
              << request.pending_step_index << " result=" << response.result
              << " reason=" << response.reason_code
              << " lock_wait_ns="
              << (callback_mutex_acquired_ns == 0 ? -1 :
                  callback_mutex_acquired_ns - ingress_steady_ns)
              << " callback_ns=" << elapsed_ns
              << " completed_ns=" << completed_ns << std::endl;
        std::fflush(stdout);
        return;
      }
      if (elapsed_ns >= 10'000'000)
      {
        gzmsg << "B23_CONTACT_QUERY_CALLBACK_SLOW request="
              << request.request_sequence << " result=" << response.result
              << " reason=" << response.reason_code
              << " capability=" << response.contact_capability_state
              << " lock_wait_ns="
              << (callback_mutex_acquired_ns == 0 ? -1 :
                  callback_mutex_acquired_ns - ingress_steady_ns)
              << " callback_ns=" << elapsed_ns
              << " completed_ns=" << completed_ns << std::endl;
        std::fflush(stdout);
      }
    };
    std::unique_ptr<void, decltype(trace_contact_query_done)>
        trace_contact_query_guard(
            (trace_contact_query || trace_pending_bind) ?
                reinterpret_cast<void *>(1) : nullptr,
            trace_contact_query_done);
    if (trace_pending_bind)
    {
      gzmsg << "B23_BIND_CALLBACK_ENTRY request=" << request.request_sequence
            << " step=" << request.pending_step_index
            << " ingress_ns=" << ingress_steady_ns << std::endl;
      std::fflush(stdout);
    }
    response = NewControlResponse(request.request_sequence);
    if (shutdown_started_.load())
    {
      response.result = ControlResponse::RESULT_REJECTED;
      response.reason_code = ControlResponse::REASON_FAULT_LATCHED;
      return;
    }
    if (request.schema_version != ControlRequest::SCHEMA_VERSION)
    {
      response.reason_code = ControlResponse::REASON_BAD_SCHEMA;
      return;
    }
    if (request.coordinator_ingress_instance_id == 0 ||
        request.coordinator_ingress_instance_id !=
            coordinator_ingress_instance_id_ ||
        request.expected_backend_instance_id != backend_instance_id_ ||
        request.session_id != session_id_ ||
        request.config_hash != config_hash_ ||
        request.asset_manifest_sha256 != asset_manifest_hash_ ||
        !LowerHex64(request.config_hash) ||
        !LowerHex64(request.asset_manifest_sha256))
    {
      response.reason_code = ControlResponse::REASON_IDENTITY_MISMATCH;
      return;
    }
    const auto request_bytes = SerializeControlRequest(request);
    std::lock_guard<std::mutex> lock(callback_mutex_);
    callback_mutex_acquired_ns = steady_clock_now_();
    response.binding_revision = control_binding_revision_;
    const auto cached = control_cache_.find(request.request_sequence);
    if (cached != control_cache_.end())
    {
      if (cached->second.request_bytes != request_bytes)
      {
        MECANUM_BACKEND_TRACE(r1_boundary_for_test_, "detected");
        PublishCallbackFault(BackendState::FAULT_COMMAND_INVALID);
        response.result = ControlResponse::RESULT_FAULTED;
        response.reason_code =
            ControlResponse::REASON_DUPLICATE_CONTENT_CONFLICT;
        return;
      }
      // Cache vẫn giữ replay/exactly-once. Một proof thuộc generation đã thu
      // hồi không được xuất lại, kể cả khi phiên sau có proof mới.
      if (cached->second.response.contact_capability_state == ControlResponse::CAPABILITY_VERIFIED &&
          cached->second.contact_proof_generation !=
              contact_proof_generation_.load(std::memory_order_acquire))
      {
        // INHIBIT đã được áp dụng vẫn phải có ACK replay; không xuất proof cũ.
        // Không áp dụng ngoại lệ này cho QUERY hoặc lệnh mở POLICY.
        if (request.operation == ControlRequest::OP_INHIBIT &&
            cached->second.response.result == ControlResponse::RESULT_APPLIED)
        {
          const auto &applied = cached->second.response;
          response.result = applied.result;
          response.reason_code = applied.reason_code;
          response.binding_revision = applied.binding_revision;
          response.applied_binding_revision = applied.applied_binding_revision;
          response.applied_physics_iteration = applied.applied_physics_iteration;
          response.applied_sim_stamp = applied.applied_sim_stamp;
          response.contact_capability_state = ControlResponse::CAPABILITY_FAILED;
          return;
        }
        if (request.operation == ControlRequest::OP_PREPARE_RESET_PAUSE)
        {
          // Pause không được biến thành lỗi QUERY chỉ vì response QUEUED hoặc
          // REJECTED mang capability snapshot cũ. Giữ kết quả giao dịch pause,
          // nhưng loại proof đã hết generation khỏi ACK replay.
          response = cached->second.response;
          response.contact_capability_state = ControlResponse::CAPABILITY_FAILED;
          response.capability_revision = capability_revision_;
          response.proof_backend_instance_id = 0;
          response.proof_session_id.clear();
          response.proof_config_hash.clear();
          response.proof_asset_manifest_sha256.clear();
          response.proof_collision_registry_sha256.clear();
          response.proof_world_name.clear();
          response.proof_physics_engine_plugin.clear();
          response.proof_gz_sim_version.clear();
          response.proof_physics_engine_fingerprint_sha256.clear();
          response.probe_model_scoped_name.clear();
          response.probe_model_entity_id = 0;
          response.probe_collision_scoped_name.clear();
          response.probe_collision_entity_id = 0;
          response.floor_collision_scoped_name.clear();
          response.floor_collision_entity_id = 0;
          response.contact_sample_count = 0;
          response.contact_first_iteration = 0;
          response.contact_last_iteration = 0;
          response.contact_first_stamp.sec = 0;
          response.contact_first_stamp.nanosec = 0;
          response.contact_last_stamp.sec = 0;
          response.contact_last_stamp.nanosec = 0;
          response.covered_empty_sample_count = 0;
          response.empty_first_iteration = 0;
          response.empty_last_iteration = 0;
          response.empty_first_stamp.sec = 0;
          response.empty_first_stamp.nanosec = 0;
          response.empty_last_stamp.sec = 0;
          response.empty_last_stamp.nanosec = 0;
          return;
        }
        // Response mới khởi tạo phía trên có toàn bộ proof/counter/stamp zero.
        response.result = ControlResponse::RESULT_REJECTED;
        response.reason_code = ControlResponse::REASON_CONTACT_PROBE_FAILED;
        response.contact_capability_state = ControlResponse::CAPABILITY_FAILED;
        return;
      }
      response = cached->second.response;
      // R05 only arms after the client polls the cached, exact QUERY result
      // while the capability generation is still current. Defer masking so
      // the worker can observe the VERIFIED ACK before the next physics fault.
      if (contact_coverage_fault_mode_ == "mask_coverage_after_verified" &&
          request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
          request.probe_action == ControlRequest::PROBE_ACTION_QUERY &&
          response.result == ControlResponse::RESULT_APPLIED &&
          response.contact_capability_state == ControlResponse::CAPABILITY_VERIFIED)
      {
        contact_coverage_fault_query_ack_ns_.store(
            ingress_steady_ns, std::memory_order_release);
      }
      return;
    }
    if (request.request_sequence < next_control_request_sequence_)
    {
      response.reason_code = ControlResponse::REASON_REQUEST_REPLAY;
      return;
    }
    if (request.request_sequence != next_control_request_sequence_)
    {
      PublishCallbackFault(BackendState::FAULT_COMMAND_SEQUENCE);
      EmitStructuredDiagnostic([&]() {
        gzerr << "B23_CONTROL_SEQUENCE_GAP request="
            << request.request_sequence
            << " expected=" << next_control_request_sequence_
            << " operation=" << static_cast<unsigned>(request.operation)
            << " backend=" << backend_instance_id_
            << " ingress=" << request.coordinator_ingress_instance_id
            << " session=" << request.session_id << std::endl;
        std::fflush(stderr);
      });
      response.result = ControlResponse::RESULT_FAULTED;
      response.reason_code = ControlResponse::REASON_REQUEST_GAP;
      return;
    }
    ++next_control_request_sequence_;
    if (request.operation < ControlRequest::OP_BIND_SESSION ||
        request.operation > ControlRequest::OP_PREPARE_RESET_PAUSE)
    {
      response.reason_code = ControlResponse::REASON_BAD_OPERATION;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (!OperationFieldsValid(request))
    {
      response.reason_code = ControlResponse::REASON_UNUSED_FIELD_NONZERO;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (contact_probe_only_ &&
        (request.operation != ControlRequest::OP_INHIBIT &&
         request.operation != ControlRequest::OP_VERIFY_CONTACT_CAPABILITY))
    {
      response.reason_code = ControlResponse::REASON_BAD_OPERATION;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (contact_probe_only_ && (!LifecycleFieldsZero(request) || !SourceFieldsZero(request)))
    {
      response.reason_code = ControlResponse::REASON_UNUSED_FIELD_NONZERO;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (request.operation != ControlRequest::OP_INHIBIT &&
        request.expected_binding_revision != control_binding_revision_)
    {
      response.reason_code = ControlResponse::REASON_REVISION_MISMATCH;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (request.operation == ControlRequest::OP_PREPARE_RESET_PAUSE &&
        (fault_flags_ != 0 || reset_pause_failed_ ||
         (last_backend_state_ && last_backend_state_->paused)))
    {
      // Một pause ngoài intent đã đóng session. Trả barrier failure ngay ở
      // service receiver thay vì xếp mutation vào hàng đợi khi world đứng.
      response.reason_code = ControlResponse::REASON_BARRIER_INVALID;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if (control_queue_.size() >= 8)
    {
      RecordQueueFault(1, "backend_control_requests", "capacity=8");
      response.result = ControlResponse::RESULT_FAULTED;
      response.reason_code = ControlResponse::REASON_QUEUE_OVERFLOW;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    if ((control_mutation_pending_ || inhibit_writing_) &&
        request.operation != ControlRequest::OP_INHIBIT &&
        !(request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
          request.probe_action == ControlRequest::PROBE_ACTION_QUERY) &&
        !(request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
          request.probe_action == ControlRequest::PROBE_ACTION_ABORT))
    {
      response.reason_code = ControlResponse::REASON_BUSY;
      CacheControlResponse(request.request_sequence, request_bytes, response);
      return;
    }
    PendingControl control{request, request_bytes, ingress_steady_ns};
    if (request.operation == ControlRequest::OP_INHIBIT)
    {
      for (auto it = control_queue_.begin(); it != control_queue_.end();) {
        const auto pending_sequence = it->request.request_sequence;
        auto pending_cache = control_cache_.find(pending_sequence);
        if (pending_cache != control_cache_.end()) {
          pending_cache->second.response.result =
              ControlResponse::RESULT_REJECTED;
          pending_cache->second.response.reason_code =
              ControlResponse::REASON_CANCELLED;
        }
        it = control_queue_.erase(it);
      }
      control_mutation_pending_ = false;
      control_queue_.push_front(std::move(control));
    }
    else
    {
      control_queue_.push_back(std::move(control));
      if (request.operation != ControlRequest::OP_VERIFY_CONTACT_CAPABILITY ||
          request.probe_action == ControlRequest::PROBE_ACTION_START)
        control_mutation_pending_ = true;
    }
    response.result = ControlResponse::RESULT_QUEUED;
    response.reason_code = ControlResponse::REASON_NONE;
    CacheControlResponse(request.request_sequence, request_bytes, response);
    if (trace_contact_query)
      gzmsg << "B23_CONTACT_QUERY_ENQUEUED request="
            << request.request_sequence << " ingress_ns="
            << ingress_steady_ns << " queue_size=" << control_queue_.size()
            << " mutation_pending=" << control_mutation_pending_ << std::endl;
  }

  void ProcessBackendControlRequests(
      gz::sim::EntityComponentManager &ecm,
      std::int64_t sim_stamp_ns, std::uint64_t update_iteration,
      std::int64_t steady_now_ns,
      bool world_paused)
  {
    std::unique_lock<std::mutex> lock(callback_mutex_);
    if (control_queue_.empty() ||
        control_queue_.front().ingress_steady_ns > steady_now_ns) return;
    auto pending = std::move(control_queue_.front());
    control_queue_.pop_front();
    auto &request = pending.request;
    auto cached = control_cache_.find(request.request_sequence);
    if (cached == control_cache_.end()) return;
    auto &response = cached->second.response;
    std::uint16_t reason = ControlResponse::REASON_NONE;
    bool applied = false;
    if (steady_now_ns < pending.ingress_steady_ns ||
        steady_now_ns - pending.ingress_steady_ns > 1'000'000'000)
    {
      reason = ControlResponse::REASON_CONTROL_EXPIRED;
    }
    else if (request.operation != ControlRequest::OP_INHIBIT &&
        request.expected_binding_revision != control_binding_revision_)
    {
      reason = ControlResponse::REASON_REVISION_MISMATCH;
    }
    else if (request.operation == ControlRequest::OP_INHIBIT)
    {
      if (pause_intent_) FailPauseLocked(ControlResponse::REASON_CANCELLED, "pause_cancelled_by_inhibit");
      policy_open_ = false;
      if (gate_) gate_->Invalidate("backend_control_inhibit");
      if (probe_machine_.Running())
      {
        probe_machine_.Abort();
        probe_running_ = false;
        ++capability_revision_;
      }
      // Ghim entry QUEUED cho đến khi cả hai setter trả về. Callback
      // vẫn đọc được revision cũ và công bố lỗi khi ghi zero.
      inhibit_writing_ = request.request_sequence;
      lock.unlock();
      const bool valid = base_link_.Valid(ecm);
      if (valid) ApplyEmergencyZero(ecm);
      lock.lock();
      inhibit_writing_ = 0;
      local_zero_override_ = true;
      applied = true;
      ++control_binding_revision_;
    }
    else if (request.operation == ControlRequest::OP_BIND_SESSION)
    {
      const auto barrier_ns = TimeNs(request.barrier_stamp);
      const auto lifecycle_ns = TimeNs(request.lifecycle_header_stamp);
      if (control_session_bound_ || policy_open_ || world_paused ||
          request.primary_state > ControlRequest::PRIMARY_ACTIVE ||
          request.barrier_state != ControlRequest::BARRIER_READY ||
          request.lifecycle_sequence == 0 || barrier_ns <= 0 ||
          lifecycle_ns < 0 || request.lifecycle_frame_id != world_name_ ||
          request.final_publisher_instance_id == 0 ||
          request.policy_source_instance_id == 0 ||
          request.safe_stop_source_instance_id == 0 ||
          request.next_safe_stop_sequence == 0)
      {
        reason = ControlResponse::REASON_LIFECYCLE_MISMATCH;
      }
      else
      {
        GateBinding binding;
        binding.session_id = session_id_;
        binding.config_hash = config_hash_;
        binding.require_policy_admission = true;
        binding.final_publisher_instance_id =
            request.final_publisher_instance_id;
        binding.safe_stop_source_instance_id =
            request.safe_stop_source_instance_id;
        binding.policy_source_instance_id = request.policy_source_instance_id;
        binding.next_safe_stop_sequence = request.next_safe_stop_sequence;
        binding.barrier_stamp_ns = barrier_ns;
        binding.episode_generation = request.episode_generation;
        binding.reset_epoch = request.reset_epoch;
        binding.runtime_generation = request.runtime_generation;
        gate_ = gate_factory_(std::move(binding));
        if (!gate_)
          reason = ControlResponse::REASON_FAULT_LATCHED;
        else
        {
          control_session_bound_ = true;
          bound_final_publisher_instance_id_ =
              request.final_publisher_instance_id;
          bound_policy_source_instance_id_ =
              request.policy_source_instance_id;
          bound_safe_stop_source_instance_id_ =
              request.safe_stop_source_instance_id;
          lifecycle_sequence_ = request.lifecycle_sequence;
          bound_barrier_state_ = request.barrier_state;
          lifecycle_header_stamp_ns_ = lifecycle_ns;
          barrier_stamp_ns_ = barrier_ns;
          episode_generation_ = request.episode_generation;
          reset_epoch_ = request.reset_epoch;
          runtime_generation_ = request.runtime_generation;
          applied = true;
          ++control_binding_revision_;
        }
      }
    }
    else if (request.operation == ControlRequest::OP_BIND_PENDING_STEP)
    {
      const auto action_barrier_ns = TimeNs(request.action_barrier_stamp);
      if (!control_session_bound_ || request.motion_permitted || !gate_ ||
          probe_machine_.Running() || probe_machine_.NeedsCleanup() ||
          request.pending_step_index == 0 ||
          request.pending_source_sequence != request.pending_step_index ||
          request.pending_transition_id.empty() ||
          action_barrier_ns <= barrier_stamp_ns_)
      {
        reason = ControlResponse::REASON_PENDING_STEP_MISMATCH;
      }
      else
      {
        AdmissionToken token{};
        if (RAND_bytes(token.data(), token.size()) != 1 ||
            std::all_of(token.begin(), token.end(), [](auto v) { return v == 0; }))
          reason = ControlResponse::REASON_FAULT_LATCHED;
        else if (!gate_->SetExpectedPolicyStep(
                     request.pending_step_index, request.pending_source_sequence,
                     request.pending_transition_id, action_barrier_ns,
                     token, sim_stamp_ns, steady_now_ns))
          reason = ControlResponse::REASON_PENDING_STEP_MISMATCH;
        else
        {
          response.pending_admission_token = token;
          applied = true;
          ++control_binding_revision_;
          EmitStructuredDiagnostic([&]() {
            gzmsg << "B23_PENDING_BOUND request=" << request.request_sequence
                << " step=" << request.pending_step_index << " iteration=" << update_iteration
                << " sim_ns=" << sim_stamp_ns << " steady_ns=" << steady_now_ns << std::endl;
            std::fflush(stdout);
          });
        }
      }
    }
    else if (request.operation == ControlRequest::OP_CONFIRM_OBSERVATION0)
    {
      const auto cutoff_ns = TimeNs(request.observation0_cutoff);
      const auto lifecycle_ns = TimeNs(request.lifecycle_header_stamp);
      const bool lifecycle_matches = control_session_bound_ &&
          gate_ &&
          request.primary_state == ControlRequest::PRIMARY_ACTIVE &&
          request.barrier_state == ControlRequest::BARRIER_READY &&
          request.lifecycle_sequence == lifecycle_sequence_ &&
          request.episode_generation == episode_generation_ &&
          request.reset_epoch == reset_epoch_ &&
          request.runtime_generation == runtime_generation_ &&
          request.lifecycle_frame_id == world_name_ &&
          lifecycle_ns >= lifecycle_header_stamp_ns_ &&
          lifecycle_ns <= sim_stamp_ns &&
          sim_stamp_ns - lifecycle_ns <= 500'000'000 &&
          TimeNs(request.barrier_stamp) == barrier_stamp_ns_ &&
          request.selected_zero_final_publisher_instance_id ==
              bound_final_publisher_instance_id_ &&
          request.adjacent_boundary_final_publisher_instance_id ==
              bound_final_publisher_instance_id_ &&
          cutoff_ns > barrier_stamp_ns_ && cutoff_ns <= sim_stamp_ns;
      if (!lifecycle_matches || observation0_authorized_ || probe_running_ ||
          probe_machine_.Running() || probe_machine_.NeedsCleanup())
      {
        reason = ControlResponse::REASON_OBSERVATION0_PROOF_MISMATCH;
      }
      else
      {
        const auto proof = ValidateObservation0Proof(
            accepted_receipt_history_, application_history_, contact_history_,
            session_id_, config_hash_,
            bound_final_publisher_instance_id_,
            bound_safe_stop_source_instance_id_, episode_generation_,
            reset_epoch_, runtime_generation_, barrier_stamp_ns_,
            request.selected_zero_final_publish_sequence,
            request.adjacent_boundary_final_publish_sequence,
            cutoff_ns, sim_stamp_ns);
        if (!proof.valid)
        {
          EmitStructuredDiagnostic([&]() {
            gzerr << "B23_OBSERVATION0_PROOF_REJECT reason=" << proof.reason
                << " selected_sequence=" << request.selected_zero_final_publish_sequence
                << " adjacent_sequence=" << request.adjacent_boundary_final_publish_sequence
                << " cutoff_ns=" << cutoff_ns << " now_ns=" << sim_stamp_ns
                << " barrier_ns=" << barrier_stamp_ns_
                << " publications=" << accepted_receipt_history_.size()
                << " applications=" << application_history_.size()
                << " contacts=" << contact_history_.size() << std::endl;
          });
          reason = ControlResponse::REASON_OBSERVATION0_PROOF_MISMATCH;
        }
        else
        {
          observation0_authorized_ = true;
          observation0_cutoff_ns_ = cutoff_ns;
          observation0_publisher_id_ = request.selected_zero_final_publisher_instance_id;
          observation0_publish_sequence_ = request.selected_zero_final_publish_sequence;
          policy_open_ = false;
          local_zero_override_ = true;
          applied = true;
          ++control_binding_revision_;
        }
      }
    }
    else if (request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY)
    {
      const auto lifecycle_ns = TimeNs(request.lifecycle_header_stamp);
      if (request.probe_action == ControlRequest::PROBE_ACTION_START)
      {
        const auto existing_fixture = FindProbeModels(ecm);
        const bool lifecycle_matches = control_session_bound_ && gate_ &&
            request.primary_state == ControlRequest::PRIMARY_ACTIVE &&
            request.barrier_state == ControlRequest::BARRIER_READY &&
            request.lifecycle_sequence == lifecycle_sequence_ &&
            request.episode_generation == episode_generation_ &&
            request.reset_epoch == reset_epoch_ &&
            request.runtime_generation == runtime_generation_ &&
            request.lifecycle_frame_id == world_name_ &&
            lifecycle_ns >= lifecycle_header_stamp_ns_ &&
            lifecycle_ns <= sim_stamp_ns &&
            sim_stamp_ns - lifecycle_ns <= 500'000'000 &&
            TimeNs(request.barrier_stamp) == barrier_stamp_ns_;
        const bool services_ready = probe_transport_.spawn_ready &&
            probe_transport_.pose_ready && probe_transport_.remove_ready &&
            probe_transport_.spawn_ready() && probe_transport_.pose_ready() &&
            probe_transport_.remove_ready() && probe_transport_.spawn &&
            probe_transport_.set_pose && probe_transport_.remove;
        const bool fixture_context = contact_probe_only_ && !gate_ && !control_session_bound_ &&
            backend_instance_id_ != 0 && coordinator_ingress_instance_id_ != 0 &&
            !session_id_.empty() && LowerHex64(config_hash_) && LowerHex64(asset_manifest_hash_);
        const auto admission = EvaluateProbeAdmission(
            contact_probe_only_ ? fixture_context : lifecycle_matches,
            !policy_open_, world_paused, fault_flags_ != 0,
            observation0_authorized_, gate_ && gate_->HasPendingPolicyStep(),
            probe_machine_.Running() || probe_machine_.NeedsCleanup() ||
              probe_spawn_inflight_ || late_spawn_cleanup_pending_,
            contact_capability_verified_, !existing_fixture.empty(),
            services_ready && !probe_model_sdf_path_.empty() &&
              std::filesystem::is_regular_file(probe_model_sdf_path_) &&
              !observed_engine_plugin_path_.empty() &&
              LowerHex64(proof_physics_engine_fingerprint_sha256_));
        if (admission != ProbeAdmission::Ready)
        {
          reason = admission == ProbeAdmission::FixtureConflict ?
              ControlResponse::REASON_FIXTURE_CONFLICT :
              ControlResponse::REASON_CONTACT_PROBE_NOT_READY;
        }
        else if (!probe_machine_.Start(
                     request.request_sequence, pending.ingress_steady_ns))
        {
          reason = ControlResponse::REASON_BUSY;
        }
        else
        {
          probe_start_request_sequence_ = request.request_sequence;
          probe_running_ = true;
          probe_spawn_sent_ = probe_lift_sent_ = probe_remove_sent_ = false;
          probe_spawn_inflight_ = false;
          late_spawn_cleanup_pending_ = false;
          late_spawn_remove_sent_ = false;
          last_probe_pose_iteration_ = 0;
          probe_pose_component_request_iteration_ = 0;
          probe_lift_request_iteration_ = 0;
          probe_lift_ack_iteration_ = 0;
          probe_link_entity_ = gz::sim::kNullEntity;
          ClearContactCapability();
          ++capability_revision_;
          probe_reason_.clear();
          if (contact_probe_only_) CaptureContactOnlyContext(sim_stamp_ns);
          applied = true;
        }
      }
      else if (request.probe_action == ControlRequest::PROBE_ACTION_QUERY)
      {
        if (request.probe_start_request_sequence !=
                probe_start_request_sequence_ ||
            request.probe_start_request_sequence == 0)
          reason = ControlResponse::REASON_CONTACT_PROBE_NOT_READY;
        else if (probe_machine_.Phase() == ProbePhase::Failed ||
                 probe_machine_.Phase() == ProbePhase::Cancelled)
          reason = ControlResponse::REASON_CONTACT_PROBE_FAILED;
        else
          applied = true;
      }
      else if (request.probe_action == ControlRequest::PROBE_ACTION_ABORT)
      {
        if (request.probe_start_request_sequence !=
                probe_start_request_sequence_ ||
            request.probe_start_request_sequence == 0 ||
            (!probe_machine_.Running() && !probe_machine_.NeedsCleanup()))
          reason = ControlResponse::REASON_CONTACT_PROBE_NOT_READY;
        else
        {
          probe_machine_.Abort();
          probe_running_ = false;
          ClearContactCapability();
          ++capability_revision_;
          probe_reason_ = "probe_aborted_by_control_request";
          applied = true;
        }
      }
      else reason = ControlResponse::REASON_BAD_OPERATION;
    }
    else if (request.operation == ControlRequest::OP_BIND_RESET_CONTEXT)
    {
      const auto barrier_ns = TimeNs(request.barrier_stamp);
      const auto lifecycle_ns = TimeNs(request.lifecycle_header_stamp);
      // A reset intentionally freezes the command stream after its applied
      // W0 zero. If lifecycle delivery takes longer than the unchanged
      // receipt watchdog, the gate may latch only actuator_watchdog_expired
      // while that exact applied zero remains selected. A new reset context
      // may re-anchor that case; never clear a stale fault from motion, an
      // unverified receipt, or any other fault source.
      const bool recover_zero_watchdog = fault_flags_ == BackendState::FAULT_COMMAND_STALE &&
          gate_ && gate_->Faulted() &&
          gate_->FaultReason() == "actuator_watchdog_expired" &&
          !policy_open_ && selected_receipt_ && IsZeroSafeStop(*selected_receipt_) &&
          selected_receipt_->session_id == session_id_ &&
          selected_receipt_->config_hash == config_hash_ &&
          selected_receipt_->key.publisher_instance_id == bound_final_publisher_instance_id_ &&
          selected_receipt_->source_instance_id == bound_safe_stop_source_instance_id_ &&
          selected_receipt_->episode_generation == episode_generation_ &&
          selected_receipt_->reset_epoch == reset_epoch_ &&
          selected_receipt_->runtime_generation == runtime_generation_ &&
          !application_history_.empty() &&
          application_history_.back().publisher_instance_id == bound_final_publisher_instance_id_ &&
          application_history_.back().publish_sequence == selected_receipt_->key.publish_sequence &&
          application_history_.back().physics_iteration != 0 &&
          application_history_.back().sim_stamp_ns >= selected_receipt_->stamp_ns &&
          application_history_.back().sim_stamp_ns <= sim_stamp_ns &&
          application_history_.back().receipt_valid &&
          !application_history_.back().local_zero_override;
      const bool context_forward = gate_ && IsForwardResetContext(
          lifecycle_sequence_, request.lifecycle_sequence,
          barrier_stamp_ns_, barrier_ns, episode_generation_,
          request.episode_generation, reset_epoch_, request.reset_epoch,
          runtime_generation_, request.runtime_generation,
          gate_->ExpectedSafeStopSequence(), request.next_safe_stop_sequence);
      const bool interrupted_by_inhibit = std::any_of(
          control_queue_.begin(), control_queue_.end(),
          [](const PendingControl &queued) {
            return queued.request.operation == ControlRequest::OP_INHIBIT;
          });
      const bool reset_context_rejected =
          !control_session_bound_ || !gate_ ||
          (request.motion_permitted && request.barrier_state != ControlRequest::BARRIER_READY) ||
          policy_open_ || interrupted_by_inhibit || probe_running_ ||
          probe_machine_.Running() || probe_machine_.NeedsCleanup() ||
          request.primary_state == ControlRequest::PRIMARY_UNCONFIGURED ||
          request.primary_state > ControlRequest::PRIMARY_ACTIVE ||
          (request.barrier_state != ControlRequest::BARRIER_READY &&
           request.barrier_state != ControlRequest::BARRIER_NON_READY) ||
          world_paused || reset_pause_failed_ ||
          (reset_pause_hold_ && (request.barrier_state != ControlRequest::BARRIER_READY ||
            request.runtime_generation <= runtime_generation_ ||
            request.episode_generation != episode_generation_ || request.reset_epoch != reset_epoch_)) ||
          request.lifecycle_sequence <= lifecycle_sequence_ ||
          lifecycle_ns < 0 || lifecycle_ns <= lifecycle_header_stamp_ns_ ||
          lifecycle_ns > sim_stamp_ns || lifecycle_ns < barrier_ns ||
          request.lifecycle_frame_id != world_name_ ||
          barrier_ns <= barrier_stamp_ns_ || barrier_ns > sim_stamp_ns ||
          !context_forward ||
          request.final_publisher_instance_id !=
              bound_final_publisher_instance_id_ ||
          request.policy_source_instance_id !=
              bound_policy_source_instance_id_ ||
          request.safe_stop_source_instance_id !=
              bound_safe_stop_source_instance_id_ ||
          request.next_safe_stop_sequence == 0;
      if (reset_context_rejected)
      {
        gzerr << "B23_BIND_RESET_CONTEXT_REJECT stage=backend_predicate"
              << " bound=" << control_session_bound_
              << " gate=" << static_cast<bool>(gate_)
              << " policy_open=" << policy_open_
              << " inhibit_queued=" << interrupted_by_inhibit
              << " probe_running=" << probe_running_
              << " probe_machine_running=" << probe_machine_.Running()
              << " probe_needs_cleanup=" << probe_machine_.NeedsCleanup()
              << " primary=" << request.primary_state
              << " barrier_state=" << request.barrier_state
              << " world_paused=" << world_paused
              << " pause_failed=" << reset_pause_failed_
              << " pause_hold=" << reset_pause_hold_
              << " lifecycle_seq=" << request.lifecycle_sequence
              << " current_lifecycle_seq=" << lifecycle_sequence_
              << " lifecycle_ns=" << lifecycle_ns
              << " current_lifecycle_ns=" << lifecycle_header_stamp_ns_
              << " sim_ns=" << sim_stamp_ns
              << " barrier_ns=" << barrier_ns
              << " current_barrier_ns=" << barrier_stamp_ns_
              << " lifecycle_frame=" << request.lifecycle_frame_id
              << " world=" << world_name_
              << " context_forward=" << context_forward
              << " episode_generation=" << request.episode_generation
              << " current_episode_generation=" << episode_generation_
              << " reset_epoch=" << request.reset_epoch
              << " current_reset_epoch=" << reset_epoch_
              << " runtime_generation=" << request.runtime_generation
              << " current_runtime_generation=" << runtime_generation_
              << " final_publisher=" << request.final_publisher_instance_id
              << " expected_final_publisher=" << bound_final_publisher_instance_id_
              << " policy_source=" << request.policy_source_instance_id
              << " expected_policy_source=" << bound_policy_source_instance_id_
              << " safe_stop_source=" << request.safe_stop_source_instance_id
              << " expected_safe_stop_source=" << bound_safe_stop_source_instance_id_
              << " next_safe_stop=" << request.next_safe_stop_sequence
              << " expected_next_safe_stop=" << (gate_ ? gate_->ExpectedSafeStopSequence() : 0)
              << std::endl;
        reason = ControlResponse::REASON_CONTEXT_NOT_NEW;
      }
      else if (!gate_->BindResetContext(
                   barrier_ns, request.episode_generation,
                   request.reset_epoch, request.runtime_generation,
                   request.next_safe_stop_sequence))
      {
        gzerr << "B23_BIND_RESET_CONTEXT_REJECT stage=receipt_gate"
              << " barrier_ns=" << barrier_ns
              << " current_barrier_ns=" << barrier_stamp_ns_
              << " episode_generation=" << request.episode_generation
              << " current_episode_generation=" << episode_generation_
              << " reset_epoch=" << request.reset_epoch
              << " current_reset_epoch=" << reset_epoch_
              << " runtime_generation=" << request.runtime_generation
              << " current_runtime_generation=" << runtime_generation_
              << " next_safe_stop=" << request.next_safe_stop_sequence
              << " expected_next_safe_stop=" << gate_->ExpectedSafeStopSequence()
              << std::endl;
        reason = ControlResponse::REASON_CONTEXT_NOT_NEW;
      }
      else
      {
        policy_open_ = false;
        observation0_authorized_ = false;
        observation0_cutoff_ns_ = 0;
        observation0_publisher_id_ = 0;
        observation0_publish_sequence_ = 0;
        safety_admission_candidate_ = false;
        reset_pause_hold_ = false;
        reset_resume_seen_ = false;
        selected_receipt_.reset();
        pending_applied_receipt_.reset();
        lifecycle_sequence_ = request.lifecycle_sequence;
        bound_barrier_state_ = request.barrier_state;
        lifecycle_header_stamp_ns_ = lifecycle_ns;
        barrier_stamp_ns_ = barrier_ns;
        episode_generation_ = request.episode_generation;
        reset_epoch_ = request.reset_epoch;
        runtime_generation_ = request.runtime_generation;
        local_zero_override_ = true;
        if (recover_zero_watchdog)
        {
          fault_flags_ &= ~BackendState::FAULT_COMMAND_STALE;
          EmitStructuredDiagnostic([&]() {
            gzmsg << "B23_RESET_ZERO_WATCHDOG_REANCHORED request="
                << request.request_sequence
                << " prior_zero_publish_sequence="
                << application_history_.back().publish_sequence
                << " prior_zero_iteration="
                << application_history_.back().physics_iteration
                << " prior_zero_stamp_ns="
                << application_history_.back().sim_stamp_ns
                << " steady_ns=" << steady_now_ns << std::endl;
            std::fflush(stdout);
          });
        }
        applied = true;
        ++control_binding_revision_;
      }
    }
    else if (request.operation == ControlRequest::OP_PREPARE_RESET_PAUSE)
    {
      const bool identity = control_session_bound_ && gate_ && !contact_probe_only_ &&
          request.primary_state == ControlRequest::PRIMARY_ACTIVE &&
          request.barrier_state == ControlRequest::BARRIER_NON_READY &&
          bound_barrier_state_ == ControlRequest::BARRIER_NON_READY && !request.motion_permitted &&
          request.lifecycle_sequence == lifecycle_sequence_ &&
          request.episode_generation == episode_generation_ && request.reset_epoch == reset_epoch_ &&
          request.runtime_generation == runtime_generation_ &&
          request.lifecycle_frame_id == world_name_ &&
          TimeNs(request.lifecycle_header_stamp) >= lifecycle_header_stamp_ns_ &&
          TimeNs(request.lifecycle_header_stamp) <= sim_stamp_ns &&
          sim_stamp_ns - TimeNs(request.lifecycle_header_stamp) <= 500'000'000 &&
          TimeNs(request.barrier_stamp) == barrier_stamp_ns_ &&
          request.final_publisher_instance_id == bound_final_publisher_instance_id_;
      const auto fence = request.pause_fence_final_publish_sequence;
      const bool applied_zero = selected_receipt_ && IsZeroSafeStop(*selected_receipt_) &&
          selected_receipt_->key.publish_sequence == fence && !application_history_.empty() &&
          application_history_.back().publish_sequence == fence &&
          application_history_.back().publisher_instance_id == bound_final_publisher_instance_id_ &&
          application_history_.back().receipt_valid && !application_history_.back().local_zero_override;
      if (!identity || world_paused || policy_open_ || fault_flags_ != 0 || pause_intent_ ||
          reset_pause_hold_ || reset_pause_failed_ || !applied_zero || !reset_pause_ready_ ||
          !reset_pause_ready_() || !reset_pause_dispatch_ || !gate_->QueueEmpty() ||
          steady_now_ns < gate_->LastAcceptedSteadyNs() ||
          steady_now_ns - gate_->LastAcceptedSteadyNs() > ReceiptGate::kWatchdogNs)
        reason = ControlResponse::REASON_BARRIER_INVALID;
      else
      {
        const auto enter_deadline = std::min(
            pending.ingress_steady_ns + static_cast<std::int64_t>(request.pause_enter_budget_ms) * 1'000'000,
            gate_->LastAcceptedSteadyNs() + ReceiptGate::kWatchdogNs);
        if (enter_deadline <= steady_now_ns || !gate_->PinResetFence(fence))
          reason = ControlResponse::REASON_CONTROL_EXPIRED;
        else
        {
          pause_intent_ = PauseIntent{request.request_sequence, control_binding_revision_,
              update_iteration, enter_deadline, pending.ingress_steady_ns + 1'000'000'000};
          response.result = ControlResponse::RESULT_QUEUED;
          response.reason_code = ControlResponse::REASON_NONE;
          EmitStructuredDiagnostic([&]() {
            gzmsg << "B23_PAUSE_INTENT_ARMED request=" << request.request_sequence
                << " fence=" << fence << " iteration=" << update_iteration
                << " pending_ingress_ns=" << pending.ingress_steady_ns
                << " pause_enter_budget_ms=" << request.pause_enter_budget_ms
                << " watchdog_deadline_ns=" << gate_->LastAcceptedSteadyNs() + ReceiptGate::kWatchdogNs
                << " steady_ns=" << steady_now_ns << " enter_deadline_ns=" << enter_deadline << std::endl;
            std::fflush(stdout);
          });
          return;
        }
      }
    }
    else
    {
      reason = ControlResponse::REASON_BAD_OPERATION;
    }
    if (applied)
    {
      response.result = ControlResponse::RESULT_APPLIED;
      response.reason_code = ControlResponse::REASON_NONE;
      response.binding_revision = control_binding_revision_;
      response.applied_binding_revision = control_binding_revision_;
      response.applied_physics_iteration = update_iteration;
      if (sim_stamp_ns >= 0)
      {
        response.applied_sim_stamp.sec = static_cast<std::int32_t>(
            sim_stamp_ns / 1'000'000'000LL);
        response.applied_sim_stamp.nanosec = static_cast<std::uint32_t>(
            sim_stamp_ns % 1'000'000'000LL);
      }
    }
    else
    {
      response.result = ControlResponse::RESULT_REJECTED;
      response.reason_code = reason;
    }
    response.backend_instance_id = backend_instance_id_;
    PopulateProbeResponse(response);
    // Cùng callback_mutex_ bảo vệ response và generation của entry cache.
    cached->second.contact_proof_generation =
        contact_proof_generation_.load(std::memory_order_acquire);
    control_mutation_pending_ = false;
    if (request.operation == ControlRequest::OP_INHIBIT ||
        request.operation == ControlRequest::OP_BIND_SESSION ||
        request.operation == ControlRequest::OP_BIND_PENDING_STEP ||
        request.operation == ControlRequest::OP_BIND_RESET_CONTEXT ||
        request.operation == ControlRequest::OP_CONFIRM_OBSERVATION0 ||
        (request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
         request.probe_action == ControlRequest::PROBE_ACTION_START))
      control_mutation_pending_ = false;
    if (request.operation == ControlRequest::OP_VERIFY_CONTACT_CAPABILITY &&
        request.probe_action == ControlRequest::PROBE_ACTION_QUERY)
      gzmsg << "B23_CONTACT_QUERY_PROCESSED request="
            << request.request_sequence << " result=" << response.result
            << " reason=" << response.reason_code
            << " capability=" << response.contact_capability_state
            << " contact_samples=" << response.contact_sample_count
            << " empty_samples=" << response.covered_empty_sample_count
            << " phase=" << static_cast<unsigned>(probe_machine_.Phase())
            << " queue_size=" << control_queue_.size()
            << " processed_ns=" << steady_now_ns << std::endl;
    (void)steady_now_ns;
  }

  // callback_mutex_ phải được giữ khi ghi terminal cache/mutation state.
  struct StatusPublishTiming
  {
    std::int64_t mutex_wait_ns{};
    std::int64_t publish_ns{};
  };

  void FailPauseLocked(std::uint16_t reason, const std::string &detail)
  {
    const bool first_failure = !reset_pause_failed_;
    const auto failed_request_sequence = pause_intent_ ? pause_intent_->request_sequence : 0;
    if (first_failure)
    {
      const auto dispatched_ns = pause_intent_ ? pause_intent_->dispatched_ns : 0;
      const auto edge_ns = pause_intent_ ? pause_intent_->edge_ns : 0;
      const auto intent_revision = pause_intent_ ? pause_intent_->revision : 0;
      const auto enter_deadline_ns = pause_intent_ ? pause_intent_->enter_deadline_ns : 0;
      const auto mutation_deadline_ns = pause_intent_ ? pause_intent_->mutation_deadline_ns : 0;
      gzerr << "B23_PAUSE_FAILURE detail=" << detail
          << " reason=" << reason << " request=" << failed_request_sequence
          << " dispatched_ns=" << dispatched_ns << " edge_ns=" << edge_ns
          << " intent_revision=" << intent_revision
          << " binding_revision=" << control_binding_revision_
          << " fault_flags=" << fault_flags_
          << " enter_deadline_ns=" << enter_deadline_ns
          << " mutation_deadline_ns=" << mutation_deadline_ns << std::endl;
      std::fflush(stderr);
    }
    if (pause_intent_)
    {
      const auto found = control_cache_.find(pause_intent_->request_sequence);
      if (found != control_cache_.end())
      {
        found->second.response.result = ControlResponse::RESULT_REJECTED;
        found->second.response.reason_code = reason;
      }
    }
    pause_intent_.reset();
    reset_pause_failed_ = true;
    control_mutation_pending_ = false;
    local_zero_override_ = true;
    if (gate_) gate_->Invalidate(detail);
    SetFault(BackendState::FAULT_CONTEXT, detail);
    if (first_failure && detail == "UNEXPECTED_PAUSE")
    {
      // This post-latch record is consumed by the bounded R01b evidence path.
      // Gazebo prefixes stderr diagnostics with [Err] and source location, so
      // the runner recognizes only this exact marker and validates its fields.
      gzerr << "B23_PAUSE_FAILURE_LATCHED detail=UNEXPECTED_PAUSE"
          << " reason=" << reason
          << " fault_flags=" << fault_flags_
          << " local_zero_override=" << (local_zero_override_ ? 1 : 0)
          << " policy_open=" << (policy_open_ ? 1 : 0)
          << " reset_pause_failed=" << (reset_pause_failed_ ? 1 : 0)
          << " binding_revision=" << control_binding_revision_
          << " steady_ns=" << steady_clock_now_() << std::endl;
      std::fflush(stderr);
    }
    const auto status_timing = PublishPauseFaultStatusLocked(
        detail, reason, failed_request_sequence);
    constexpr std::int64_t kSlowPauseFaultStatusNs = 20'000'000;
    if (status_timing.mutex_wait_ns >= kSlowPauseFaultStatusNs ||
        status_timing.publish_ns >= kSlowPauseFaultStatusNs)
    {
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_PAUSE_FAULT_STATUS_SLOW"
              << " mutex_wait_ns=" << status_timing.mutex_wait_ns
              << " publish_ns=" << status_timing.publish_ns
              << " detail=" << detail << std::endl;
      });
    }
  }

  // A wall-clock pause watchdog can expire while Gazebo is paused, when no
  // PostUpdate will publish the newly latched fault. Publish the last measured
  // status as a fault/inhibit update without inventing a physics iteration,
  // timestamp, receipt application, or sensor measurement.
  StatusPublishTiming PublishPauseFaultStatusLocked(
      const std::string &failure_detail, std::uint16_t failure_reason,
      std::uint64_t failed_request_sequence)
  {
    std::lock_guard<std::recursive_mutex> trace_lock(heartbeat_trace_mutex_);
    if (shutdown_started_.load()) return {};
    StatusPublishTiming timing;
    const auto lock_wait_started_ns = steady_clock_now_();
    std::lock_guard<std::mutex> status_lock(status_publish_mutex_);
    timing.mutex_wait_ns = steady_clock_now_() - lock_wait_started_ns;
    if (!last_backend_state_) return timing;

    auto msg = *last_backend_state_;
    msg.status_sequence = ++status_sequence_;
    msg.fault_flags = fault_flags_;
    msg.local_zero_override = true;
    msg.actuator_inhibited = true;
    msg.applied_receipt_valid = false;
    msg.applied_final_publisher_instance_id = 0;
    msg.applied_final_publish_sequence = 0;
    msg.applied_physics_iteration = 0;
    msg.applied_sim_stamp.sec = 0;
    msg.applied_sim_stamp.nanosec = 0;

    const auto emit_pause_status = [&]() {
      const auto stamp_ns = TimeNs(msg.header.stamp);
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_PAUSE_FAULT_STATUS_PUBLISHED"
            << " request=" << failed_request_sequence
            << " detail=" << failure_detail
            << " reason=" << failure_reason
            << " status_sequence=" << msg.status_sequence
            << " physics_iteration=" << msg.physics_iteration
            << " sim_stamp_ns=" << stamp_ns
            << " paused=" << (msg.paused ? 1 : 0)
            << " fault_flags=" << msg.fault_flags
            << " local_zero_override=" << (msg.local_zero_override ? 1 : 0)
            << " actuator_inhibited=" << (msg.actuator_inhibited ? 1 : 0)
            << " applied_receipt_valid=" << (msg.applied_receipt_valid ? 1 : 0)
            << " steady_ns=" << steady_clock_now_() << std::endl;
        std::fflush(stdout);
      });
    };

    if (backend_state_sink_)
    {
      const auto publish_started_ns = steady_clock_now_();
      backend_state_sink_(msg);
      timing.publish_ns = steady_clock_now_() - publish_started_ns;
      emit_pause_status();
      last_backend_state_ = msg;
      last_backend_state_publish_steady_ns_ = steady_clock_now_();
      last_backend_state_publish_paused_ = msg.paused;
      return timing;
    }
    if (!state_pub_) return timing;
    if (heartbeat_trace_writer_)
      RecordHeartbeatTrace(1, msg.status_sequence);
    const auto publish_started_ns = steady_clock_now_();
    try
    {
      state_pub_->publish(msg);
    }
    catch (...)
    {
      if (heartbeat_trace_writer_)
        RecordHeartbeatTrace(3, msg.status_sequence);
      throw;
    }
    timing.publish_ns = steady_clock_now_() - publish_started_ns;
    emit_pause_status();
    if (heartbeat_trace_writer_)
      RecordHeartbeatTrace(2, msg.status_sequence);
    last_backend_state_ = msg;
    last_backend_state_publish_steady_ns_ = steady_clock_now_();
    last_backend_state_publish_paused_ = msg.paused;
    return timing;
  }

  bool ProcessPauseAcksLocked(std::int64_t now_ns)
  {
    std::deque<PauseAck> results;
    bool overflow = false;
    {
      std::lock_guard<std::mutex> mailbox_lock(pause_mailbox_->mutex);
      results.swap(pause_mailbox_->results);
      overflow = pause_mailbox_->overflow;
    }
    if (!pause_intent_) return true;
    if (overflow)
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_ack_mailbox_overflow");
      return false;
    }
    auto &intent = *pause_intent_;
    for (const auto &ack : results)
    {
      if (ack.request_sequence != intent.request_sequence) continue;
      const bool before_dispatch = ack.received_ns < intent.dispatched_ns;
      const bool future_ack = ack.received_ns > now_ns;
      const bool after_mutation_deadline = ack.received_ns > intent.mutation_deadline_ns;
      const bool after_ack_ceiling = ack.received_ns > intent.dispatched_ns + 1'000'000'000;
      if (intent.dispatched_ns == 0 || before_dispatch || future_ack ||
          after_mutation_deadline || after_ack_ceiling || !ack.success)
      {
        EmitStructuredDiagnostic([&]() {
          gzerr << "B23_PAUSE_ACK_VALIDATION request=" << ack.request_sequence
              << " success=" << (ack.success ? 1 : 0)
              << " received_ns=" << ack.received_ns << " now_ns=" << now_ns
              << " dispatched_ns=" << intent.dispatched_ns
              << " mutation_deadline_ns=" << intent.mutation_deadline_ns
              << " before_dispatch=" << (before_dispatch ? 1 : 0)
              << " future_ack=" << (future_ack ? 1 : 0)
              << " after_mutation_deadline=" << (after_mutation_deadline ? 1 : 0)
              << " after_ack_ceiling=" << (after_ack_ceiling ? 1 : 0)
              << std::endl;
          std::fflush(stderr);
        });
        FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_ack_invalid_or_late");
        return false;
      }
      if (intent.ack &&
          (intent.ack->success != ack.success || intent.ack->received_ns != ack.received_ns))
      {
        FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_ack_conflict");
        return false;
      }
      intent.ack = ack;
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_PAUSE_ACK request=" << intent.request_sequence
            << " received_ns=" << ack.received_ns << std::endl;
        std::fflush(stdout);
      });
    }
    return true;
  }

  void CompleteResetPauseLocked(std::int64_t now_ns)
  {
    if (!pause_intent_ || pause_intent_->edge_ns == 0 || !pause_intent_->ack) return;
    const auto intent = *pause_intent_;
    const auto found = control_cache_.find(intent.request_sequence);
    if (found == control_cache_.end())
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_cache_missing");
      return;
    }
    auto &response = found->second.response;
    response.result = ControlResponse::RESULT_APPLIED;
    response.reason_code = ControlResponse::REASON_NONE;
    response.binding_revision = ++control_binding_revision_;
    response.applied_binding_revision = control_binding_revision_;
    response.applied_physics_iteration = intent.edge_iteration;
    response.applied_sim_stamp.sec = static_cast<std::int32_t>(intent.edge_sim_ns / 1'000'000'000);
    response.applied_sim_stamp.nanosec = static_cast<std::uint32_t>(intent.edge_sim_ns % 1'000'000'000);
    EmitStructuredDiagnostic([&]() {
      gzmsg << "B23_PAUSE_APPLIED request=" << intent.request_sequence
          << " steady_ns=" << now_ns << " revision=" << control_binding_revision_ << std::endl;
      std::fflush(stdout);
    });
    control_mutation_pending_ = false;
    pause_intent_.reset();
  }

  void ExpireOrCompleteResetPause(std::int64_t now_ns)
  {
    std::lock_guard<std::mutex> lock(callback_mutex_);
    if (contact_probe_only_ || !control_session_bound_ || !pause_intent_ ||
        pause_intent_->dispatched_ns == 0)
      return;
    if (pause_intent_->revision != control_binding_revision_ || fault_flags_ != 0)
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_context_or_clock_changed");
      return;
    }
    if (!ProcessPauseAcksLocked(now_ns)) return;
    if (!pause_intent_) return;
    if (pause_intent_->edge_ns == 0 && now_ns > pause_intent_->enter_deadline_ns)
    {
      FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_edge_missing_steady_watchdog");
      return;
    }
    if (!pause_intent_->ack && now_ns > pause_intent_->mutation_deadline_ns)
    {
      FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_ack_missing_steady_watchdog");
      return;
    }
    CompleteResetPauseLocked(now_ns);
  }

  void ProgressResetPause(const gz::sim::UpdateInfo &info, std::int64_t now_ns)
  {
    if (contact_probe_only_ || !control_session_bound_) return;
    std::lock_guard<std::mutex> lock(callback_mutex_);
    if (info.paused && ((!pause_intent_ && !reset_pause_hold_) ||
        (pause_intent_ && pause_intent_->dispatched_ns == 0) || reset_resume_seen_))
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "UNEXPECTED_PAUSE");
      return;
    }
    if (pause_intent_ && pause_intent_->edge_ns != 0 && !info.paused)
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "resume_before_pause_applied");
      return;
    }
    if (reset_pause_hold_ && !info.paused)
    {
      reset_resume_seen_ = true;
      if (TimeNs(info) > reset_hold_sim_ns_)
      {
        reset_hold_sim_ns_ = TimeNs(info);
        reset_hold_advance_ns_ = now_ns;
      }
      else if (now_ns - reset_hold_advance_ns_ > 1'000'000'000)
        FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "reset_resume_clock_stall");
    }
    if (!pause_intent_) return;
    if (pause_intent_->revision != control_binding_revision_ || fault_flags_ != 0 ||
        now_ns < pause_intent_->enter_deadline_ns - 100'000'000)
    {
      FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_context_or_clock_changed");
      return;
    }
    auto &intent = *pause_intent_;
    if (!ProcessPauseAcksLocked(now_ns)) return;
    if (!pause_intent_) return;
    auto &current_intent = *pause_intent_;
    if (current_intent.dispatched_ns == 0)
    {
      if (now_ns >= current_intent.enter_deadline_ns)
      {
        FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_dispatch_budget_expired");
        return;
      }
      // Đợi update kế tiếp: pause ngoài intent trước dispatch phải được thấy và từ chối.
      if (info.iterations <= current_intent.arm_iteration) return;
      current_intent.dispatched_ns = now_ns;
      const auto mailbox = pause_mailbox_;
      const auto sequence = current_intent.request_sequence;
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_PAUSE_REQUEST_DISPATCHED request=" << sequence
            << " steady_ns=" << now_ns << " enter_deadline_ns=" << intent.enter_deadline_ns << std::endl;
        std::fflush(stdout);
      });
      try
      {
        reset_pause_dispatch_([mailbox, sequence](bool success, std::int64_t received_ns) {
          std::lock_guard<std::mutex> mailbox_lock(mailbox->mutex);
          if (mailbox->closed) return;
          if (mailbox->results.size() >= 8)
          {
            mailbox->publish_overflow();
            mailbox->overflow = true;
            return;
          }
          mailbox->results.push_back({sequence, success, received_ns});
        });
      }
      catch (const std::exception &)
      { FailPauseLocked(ControlResponse::REASON_BARRIER_INVALID, "pause_dispatch_failed"); }
      return;
    }
    if (info.paused && current_intent.edge_ns == 0)
    {
      if (now_ns > current_intent.enter_deadline_ns)
      { FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_edge_late"); return; }
      current_intent.edge_ns = now_ns;
      current_intent.edge_iteration = info.iterations;
      current_intent.edge_sim_ns = TimeNs(info);
      reset_pause_hold_ = true;
      reset_hold_sim_ns_ = TimeNs(info);
      reset_hold_advance_ns_ = now_ns;
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_PAUSE_EDGE request=" << current_intent.request_sequence
            << " steady_ns=" << now_ns << " iteration=" << info.iterations << std::endl;
        std::fflush(stdout);
      });
    }
    if ((current_intent.edge_ns == 0 && now_ns > current_intent.enter_deadline_ns) ||
        (!current_intent.ack && now_ns > current_intent.mutation_deadline_ns))
    { FailPauseLocked(ControlResponse::REASON_CONTROL_EXPIRED, "pause_edge_or_ack_missing"); return; }
    CompleteResetPauseLocked(now_ns);
  }

  struct ReceiptIngressItem
  {
    Receipt receipt;
    std::int64_t receive_steady_ns{};
    std::int64_t enqueue_lock_wait_started_ns{};
    std::int64_t enqueue_lock_acquired_ns{};
    std::int64_t enqueue_completed_ns{};
  };

  struct ReceiptIngressTiming
  {
    std::int64_t receipt_ingress_ns{};
    std::int64_t enqueue_lock_wait_started_ns{};
    std::int64_t enqueue_lock_acquired_ns{};
    std::int64_t enqueue_completed_ns{};
    std::int64_t processing_started_ns{};
    std::int64_t callback_lock_wait_started_ns{};
    std::int64_t callback_lock_acquired_ns{};
    std::int64_t callback_enqueue_completed_ns{};
    std::int64_t callback_completed_ns{};
  };

  void OnReceipt(const Receipt &msg)
  {
    if (shutdown_started_.load()) return;
    const auto received_ns = steady_clock_now_();
    const auto enqueue_lock_wait_started_ns = steady_clock_now_();
    {
      std::unique_lock<std::mutex> ingress_lock(receipt_ingress_mutex_);
      const auto enqueue_lock_acquired_ns = steady_clock_now_();
      if (receipt_ingress_queue_.size() >= ReceiptGate::kQueueCapacity)
      {
        PublishCallbackFault(BackendState::FAULT_QUEUE);
        receipt_ingress_overflow_.store(true);
        return;
      }
      receipt_ingress_queue_.push_back({msg, received_ns,
          enqueue_lock_wait_started_ns, enqueue_lock_acquired_ns, 0});
      receipt_ingress_queue_.back().enqueue_completed_ns = steady_clock_now_();
    }
  }

  void ProcessReceipt(const ReceiptIngressItem &item)
  {
    if (shutdown_started_.load()) return;
    const auto processing_started_ns = steady_clock_now_();
    const auto &msg = item.receipt;
    const auto receive_ns = item.receive_steady_ns;
    ReceiptFacts facts;
    facts.session_id = session_id_; facts.config_hash = config_hash_;
    facts.key = {msg.final_publisher_instance_id, msg.final_publish_sequence};
    facts.episode_generation = msg.episode_generation; facts.reset_epoch = msg.reset_epoch;
    facts.runtime_generation = msg.runtime_generation; facts.step_index = msg.step_index;
    facts.transition_id = msg.transition_id; facts.source = msg.source; facts.sequence = msg.sequence;
    facts.source_instance_id = msg.source_instance_id;
    facts.stamp_ns = static_cast<std::int64_t>(msg.header.stamp.sec) * 1'000'000'000LL + msg.header.stamp.nanosec;
    const auto receipt_stamp_ns = facts.stamp_ns;
    facts.frame_id = msg.header.frame_id;
    facts.twist = {msg.final_command.linear.x, msg.final_command.linear.y,
                   msg.final_command.linear.z, msg.final_command.angular.x,
                   msg.final_command.angular.y, msg.final_command.angular.z};
    const auto lock_wait_started_ns = steady_clock_now_();
    std::int64_t lock_acquired_ns = 0;
    std::int64_t enqueue_completed_ns = 0;
    std::vector<std::function<void()>> deferred_diagnostics;
    {
    std::unique_lock<std::mutex> lock(callback_mutex_);
    lock_acquired_ns = steady_clock_now_();
    auto flush_diagnostics = std::unique_ptr<void, std::function<void(void *)>>(
        reinterpret_cast<void *>(1), [&](void *) {
          if (lock.owns_lock()) lock.unlock();
          for (auto &diagnostic : deferred_diagnostics)
            EmitStructuredDiagnostic(diagnostic);
        });
    const auto defer_diagnostic = [&](std::function<void()> diagnostic) {
      deferred_diagnostics.push_back(std::move(diagnostic));
    };
    // R02d holds the first real POLICY receipt until a later INHIBIT closes
    // admission. Suppress subsequent POLICY receipts while that exact receipt
    // is held; otherwise a later publication can cross the injected hold and
    // fault the gate on the missing sequence before the intended close edge.
    if (msg.source == Receipt::SOURCE_POLICY && held_policy_receipt_ &&
        receipt_fault_mode_ == "hold_policy_until_inhibit")
    {
      defer_diagnostic([=]() {
        gzmsg << "B23_POLICY_RECEIPT_SUPPRESSED_WHILE_HELD"
            << " publisher=" << msg.final_publisher_instance_id
            << " sequence=" << msg.final_publish_sequence
            << " source_sequence=" << msg.sequence
            << " held_sequence=" << held_policy_receipt_->first.key.publish_sequence
            << " receive_ns=" << receive_ns << std::endl;
        std::fflush(stdout);
      });
      return;
    }
    if (msg.source == Receipt::SOURCE_POLICY &&
        receipt_fault_mode_ == "drop_policy_until_watchdog")
    {
      const bool first_dropped_receipt = !receipt_fault_used_;
      receipt_fault_used_ = true;
      defer_diagnostic([=]() {
        if (first_dropped_receipt)
        {
          gzmsg << "B23_RECEIPT_FAULT mode=drop_policy_until_watchdog";
        }
        else
        {
          gzmsg << "B23_POLICY_RECEIPT_SUPPRESSED mode=drop_policy_until_watchdog";
        }
        gzmsg << " publisher=" << msg.final_publisher_instance_id
            << " sequence=" << msg.final_publish_sequence
            << " step=" << msg.step_index
            << " source_sequence=" << msg.sequence
            << " receive_ns=" << receive_ns << std::endl;
        std::fflush(stdout);
      });
      return;
    }
    if (msg.source == Receipt::SOURCE_POLICY && !receipt_fault_used_ &&
        !receipt_fault_mode_.empty())
    {
      receipt_fault_used_ = true;
      if (receipt_fault_mode_ == "mutate_policy_transition_id_once")
      {
        const auto original_transition_id = facts.transition_id;
        facts.transition_id += ".b23-injected-mismatch";
        defer_diagnostic([=]() {
          gzmsg << "B23_RECEIPT_FAULT mode=mutate_policy_transition_id_once publisher="
              << msg.final_publisher_instance_id << " sequence="
              << msg.final_publish_sequence << " source_sequence="
              << msg.sequence << " original_transition_id="
              << original_transition_id << " mutated_transition_id="
              << facts.transition_id << " receive_ns=" << receive_ns << std::endl;
          std::fflush(stdout);
        });
      }
      if (receipt_fault_mode_ == "hold_policy_until_safe_stop" ||
          receipt_fault_mode_ == "hold_policy_until_inhibit")
      {
        held_policy_receipt_ = std::make_pair(std::move(facts), receive_ns);
        defer_diagnostic([=]() {
          gzmsg << "B23_POLICY_RECEIPT_HELD mode=" << receipt_fault_mode_
              << " publisher=" << msg.final_publisher_instance_id
              << " sequence=" << msg.final_publish_sequence
              << " source_sequence=" << msg.sequence
              << " receive_ns=" << receive_ns << std::endl;
          std::fflush(stdout);
        });
        return;
      }
    }
    if (msg.source == Receipt::SOURCE_POLICY)
    {
      defer_diagnostic([=]() {
        gzmsg << "B23_POLICY_RECEIPT_INGRESS publisher="
            << msg.final_publisher_instance_id << " sequence="
            << msg.final_publish_sequence << " step=" << msg.step_index
            << " receive_ns=" << receive_ns << std::endl;
        std::fflush(stdout);
      });
    }
    bool enqueue_accepted = false;
    if (!gate_)
    {
      RecordQueueFault(2, "receipt_gate_enqueue", "gate=missing");
    }
    else if (!(enqueue_accepted = gate_->Enqueue(std::move(facts), receive_ns)))
    {
      // A callback can race a deliberate fail-closed invalidation (for
      // example UNEXPECTED_PAUSE). That rejection is already represented by
      // the gate/context fault; only Enqueue's own queue/clock failures are
      // callback queue faults.
      const auto gate_reason = gate_->FaultReason();
      if (gate_reason == "invalid_receive_clock" || gate_reason == "queue_overflow")
        RecordQueueFault(2, "receipt_gate_enqueue", gate_reason.c_str());
    }
    enqueue_completed_ns = steady_clock_now_();
    if (msg.source == Receipt::SOURCE_POLICY && gate_ &&
        (gate_->Faulted() || receive_ns - gate_->LastAcceptedSteadyNs() >= 70'000'000))
    {
      const auto front = gate_->FrontReceiptIdentity();
      const bool gate_faulted = gate_->Faulted();
      const auto gate_reason = gate_->FaultReason();
      const auto gate_watermark = gate_->Watermark();
      const auto front_key = front ? front->key.publish_sequence : 0;
      defer_diagnostic([=]() {
        gzmsg << "B23_POLICY_RECEIPT_ENQUEUE_RESULT"
            << " sequence=" << msg.final_publish_sequence
            << " step=" << msg.step_index
            << " receive_ns=" << receive_ns
            << " completed_ns=" << enqueue_completed_ns
            << " accepted=" << enqueue_accepted
            << " gate_faulted=" << gate_faulted
            << " gate_reason=" << gate_reason
            << " watermark=" << gate_watermark
            << " front_key=" << front_key
            << std::endl;
        std::fflush(stdout);
      });
    }
    if (msg.source == Receipt::SOURCE_SAFE_STOP &&
        receipt_fault_mode_ == "hold_policy_until_safe_stop" && held_policy_receipt_)
    {
      const auto held = std::move(*held_policy_receipt_);
      held_policy_receipt_.reset();
      if (!gate_)
        RecordQueueFault(3, "receipt_gate_release_after_safe_stop", "receipt=held_policy");
      else if (!gate_->Enqueue(held.first, held.second))
      {
        // Hook lỗi cố ý chỉ thả POLICY receipt bị giữ sau SAFE_STOP. Nếu gate
        // đã vô hiệu hóa luồng (ví dụ thiếu publication sequence hoặc watchdog),
        // việc từ chối receipt là kết quả fail-closed dự kiến, không phải một
        // lỗi hạ tầng hàng đợi thứ hai.
        if (gate_->Faulted())
        {
          const auto gate_reason = gate_->FaultReason();
          defer_diagnostic([=]() {
            gzmsg << "B23_POLICY_RECEIPT_RELEASE_REJECTED_AFTER_CLOSE reason=gate_faulted"
                << " gate_reason=" << gate_reason
                << " publisher=" << held.first.key.publisher_instance_id
                << " sequence=" << held.first.key.publish_sequence
                << " source_sequence=" << held.first.sequence << std::endl;
            std::fflush(stdout);
          });
        }
        else
          RecordQueueFault(3, "receipt_gate_release_after_safe_stop", "receipt=held_policy");
      }
      defer_diagnostic([=]() {
        gzmsg << "B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE reason=safe_stop"
            << " publisher=" << held.first.key.publisher_instance_id
            << " sequence=" << held.first.key.publish_sequence
            << " source_sequence=" << held.first.sequence
            << " receive_ns=" << receive_ns << std::endl;
        std::fflush(stdout);
      });
    }
    }
    if (receipt_timing_observer_for_test_)
      receipt_timing_observer_for_test_({receive_ns,
          item.enqueue_lock_wait_started_ns, item.enqueue_lock_acquired_ns,
          item.enqueue_completed_ns, processing_started_ns,
          lock_wait_started_ns, lock_acquired_ns, enqueue_completed_ns,
          steady_clock_now_()});
    if (msg.source == Receipt::SOURCE_SAFE_STOP)
    {
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_SAFE_STOP_RECEIPT_INGRESS publisher="
            << msg.final_publisher_instance_id << " key="
            << msg.final_publish_sequence << " source_sequence="
            << msg.sequence << " stamp_ns=" << receipt_stamp_ns
            << " receive_ns=" << receive_ns
            << " receipt_ingress_ns=" << receive_ns
            << " enqueue_lock_wait_started_ns=" << item.enqueue_lock_wait_started_ns
            << " enqueue_lock_acquired_ns=" << item.enqueue_lock_acquired_ns
            << " ingress_enqueue_completed_ns=" << item.enqueue_completed_ns
            << " processing_started_ns=" << processing_started_ns
            << " queue_delay_ns=" << std::max<std::int64_t>(
                0, processing_started_ns - item.enqueue_completed_ns)
            << " callback_lock_wait_started_ns=" << lock_wait_started_ns
            << " callback_lock_acquired_ns=" << lock_acquired_ns
            << " callback_lock_wait_ns=" << std::max<std::int64_t>(
                0, lock_acquired_ns - lock_wait_started_ns)
            << " gate_enqueue_completed_ns=" << enqueue_completed_ns
            << " callback_completed_ns=" << steady_clock_now_()
            << std::endl;
        std::fflush(stdout);
      });
    }
  }

  void DrainReceiptIngress()
  {
    std::deque<ReceiptIngressItem> receipts;
    {
      std::lock_guard<std::mutex> ingress_lock(receipt_ingress_mutex_);
      receipts.swap(receipt_ingress_queue_);
    }
    if (receipt_ingress_overflow_.exchange(false))
      RecordQueueFault(2, "receipt_callback_ingress", "capacity=receipt_gate");
    for (const auto &receipt : receipts)
      ProcessReceipt(receipt);
  }

  void OnSafetyInput(const SafetyInput &msg)
  {
    if (shutdown_started_.load()) return;
    const auto received_ns = steady_clock_now_();
    bool overflow = false;
    {
      std::lock_guard<std::mutex> lock(callback_mutex_);
      if (safety_queue_.size() >= ReceiptGate::kQueueCapacity)
      {
        PublishCallbackFault(BackendState::FAULT_QUEUE);
        overflow = true;
      }
      else
        safety_queue_.push_back({msg, received_ns});
    }
    if (overflow)
    {
      RecordQueueDiagnostic(4, "safety_input_queue", "capacity=receipt_gate");
      return;
    }
    EmitStructuredDiagnostic([&]() {
      gzmsg << "B23_SAFETY_INPUT_ENQUEUED session=" << msg.session_id
          << " backend=" << backend_instance_id_ << " ingress=" << msg.ingress_instance_id
          << " sample=" << msg.sample_sequence << " admission=" << static_cast<unsigned>(msg.admission_state)
          << " source_ns=" << TimeNs(msg.header.stamp)
          << " receive_ns=" << received_ns << std::endl;
      std::fflush(stdout);
    });
  }

  void ProcessCallbackInputs(std::int64_t sim_now_ns,
                             std::int64_t steady_now_ns)
  {
    DrainReceiptIngress();
    FlushQueueFaultDiagnostics();

    std::deque<std::pair<SafetyInput, std::int64_t>> pending;
    std::vector<std::function<void()>> callback_diagnostics;
    {
      std::lock_guard<std::mutex> lock(callback_mutex_);
      while (!safety_queue_.empty() && safety_queue_.front().second <= steady_now_ns)
      {
        const auto &front = safety_queue_.front();
        // A closing input must not revoke a slot before a receipt that had
        // already reached the callback queue. Process one such receipt in
        // the normal gate path first; the close remains queued for the next
        // physics update. Receipts received after the close still see the
        // revoked token and fail closed.
        if (gate_ &&
            front.first.admission_state != SafetyInput::ADMISSION_POLICY_OPEN)
        {
          const auto receipt_receive_ns = gate_->FrontPolicyReceiveSteadyNs();
          if (receipt_receive_ns && *receipt_receive_ns <= front.second)
          {
            const auto sample_sequence = front.first.sample_sequence;
            const auto input_receive_ns = front.second;
            callback_diagnostics.emplace_back([=]() {
              gzmsg << "B23_SAFETY_INPUT_CLOSE_DEFERRED_FOR_PRIOR_RECEIPT sample="
                  << sample_sequence << " input_receive_ns="
                  << input_receive_ns << " receipt_receive_ns="
                  << *receipt_receive_ns << std::endl;
              std::fflush(stdout);
            });
            break;
          }
        }
        if (policy_order_fault_ == "receipt_before_admission" && gate_ &&
            front.first.admission_state == SafetyInput::ADMISSION_POLICY_OPEN &&
            gate_->QueueEmpty())
        {
          const auto held_ns = steady_now_ns - front.second;
          if (!policy_order_hold_reported_)
          {
            const auto sample_sequence = front.first.sample_sequence;
            const auto input_receive_ns = front.second;
            callback_diagnostics.emplace_back([=]() {
              gzmsg << "B23_POLICY_ADMISSION_HELD sample=" << sample_sequence
                  << " receive_ns=" << input_receive_ns << " held_ns=" << held_ns
                  << " limit_ns=" << backend_detail::kAdmissionOrderFaultHoldLimitNs
                  << std::endl;
              std::fflush(stdout);
            });
            policy_order_hold_reported_ = true;
          }
          if (!backend_detail::AdmissionOrderFaultHoldExpired(held_ns)) break;
          // The fault hook never turns an expired admission into a success.
          RecordQueueFault(5, "policy_order_admission_hold_expired",
              "limit_ns=60000000");
          break;
        }
        pending.push_back(std::move(safety_queue_.front()));
        safety_queue_.pop_front();
      }
    }
    for (auto &diagnostic : callback_diagnostics)
      EmitStructuredDiagnostic(diagnostic);
    for (const auto &[msg, received_ns] : pending)
    {
      if (msg.session_id != session_id_ || msg.config_hash != config_hash_ ||
          msg.schema_version != SafetyInput::SCHEMA_VERSION ||
          msg.ingress_instance_id == 0 ||
          msg.ingress_instance_id != coordinator_ingress_instance_id_ ||
          msg.sample_sequence == 0 ||
          msg.sample_sequence <= last_safety_sample_sequence_ ||
          msg.runtime_generation == 0 || msg.episode_generation == 0 ||
          msg.episode_generation != episode_generation_ ||
          msg.reset_epoch != reset_epoch_ ||
          msg.runtime_generation != runtime_generation_ ||
          msg.header.frame_id != "base_link" ||
          msg.admission_state > SafetyInput::ADMISSION_POLICY_OPEN)
      {
        SetFault(BackendState::FAULT_CONTEXT, "safety_input_identity_invalid");
        safety_admission_candidate_ = false;
        policy_open_ = false;
        continue;
      }
      const auto safety_stamp_ns = TimeNs(msg.header.stamp);
      if (safety_stamp_ns < 0 || safety_stamp_ns > sim_now_ns ||
          sim_now_ns - safety_stamp_ns > 250'000'000 ||
          steady_now_ns < received_ns ||
          steady_now_ns - received_ns > 250'000'000)
      {
        EmitStructuredDiagnostic([&]() {
          gzmsg << "B23_SAFETY_INPUT_REJECTED_TIME session=" << msg.session_id
              << " backend=" << backend_instance_id_ << " ingress=" << msg.ingress_instance_id
              << " sample=" << msg.sample_sequence << " source_ns=" << safety_stamp_ns
              << " receive_ns=" << received_ns << " processed_ns=" << steady_now_ns
              << " sim_now_ns=" << sim_now_ns << " iteration=" << physics_iteration_ << std::endl;
          std::fflush(stdout);
        });
        safety_admission_candidate_ = false;
        policy_open_ = false;
        continue;
      }
      // Quyền đóng được xử lý trước token mở, kể cả token sai/rỗng/đã thu hồi.
      if (msg.admission_state != SafetyInput::ADMISSION_POLICY_OPEN)
      {
        std::lock_guard<std::mutex> lock(callback_mutex_);
        if (gate_) gate_->RevokePolicyAdmission();
        safety_admission_candidate_ = false;
        policy_open_ = false;
      }
      std::optional<ReceiptFacts> released_policy_receipt;
      if (msg.admission_state != SafetyInput::ADMISSION_POLICY_OPEN &&
          receipt_fault_mode_ == "hold_policy_until_inhibit")
      {
        std::lock_guard<std::mutex> lock(callback_mutex_);
        if (held_policy_receipt_)
        {
          const auto held = std::move(*held_policy_receipt_);
          held_policy_receipt_.reset();
          released_policy_receipt = held.first;
          if (!gate_ || !gate_->Enqueue(held.first, held.second))
            RecordQueueFault(6, "receipt_gate_release_after_inhibit", "receipt=held_policy");
        }
      }
      if (released_policy_receipt)
      {
        const auto released = *released_policy_receipt;
        EmitStructuredDiagnostic([=]() {
          gzmsg << "B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE reason=admission_inhibited"
              << " publisher=" << released.key.publisher_instance_id
              << " sequence=" << released.key.publish_sequence
              << " source_sequence=" << released.sequence
              << " receive_ns=" << received_ns << std::endl;
          std::fflush(stdout);
        });
      }
      if (msg.odometry_status == SafetyInput::ODOM_VALID)
      {
        if (msg.measured_twist.size() != 3 ||
            !std::all_of(msg.measured_twist.begin(), msg.measured_twist.end(),
              [](double value) { return std::isfinite(value); }))
        {
          SetFault(BackendState::FAULT_CONTEXT, "safety_input_twist_invalid");
          continue;
        }
      }
      else if (!msg.measured_twist.empty())
      {
        SetFault(BackendState::FAULT_CONTEXT, "nonvalid_odometry_has_twist");
        continue;
      }
      safety_input_ = msg;
      safety_receive_steady_ns_ = received_ns;
      last_safety_sample_sequence_ = msg.sample_sequence;
      if (msg.admission_state != SafetyInput::ADMISSION_POLICY_OPEN)
      {
        EmitStructuredDiagnostic([&]() {
          gzmsg << "B23_SAFETY_INPUT_OBSERVED session=" << session_id_
              << " backend=" << backend_instance_id_ << " ingress=" << msg.ingress_instance_id
              << " sample=" << msg.sample_sequence << " admission=" << static_cast<unsigned>(msg.admission_state)
              << " episode=" << msg.episode_generation << " reset=" << msg.reset_epoch
              << " runtime=" << msg.runtime_generation << " source_ns=" << safety_stamp_ns
              << " receive_ns=" << received_ns << " processed_ns=" << steady_now_ns
              << " iteration=" << physics_iteration_ << std::endl;
          std::fflush(stdout);
        });
      }
      const auto cutoff_ns = TimeNs(msg.observation0_cutoff);
      safety_admission_candidate_ =
          msg.admission_state == SafetyInput::ADMISSION_POLICY_OPEN &&
          observation0_authorized_ && cutoff_ns == observation0_cutoff_ns_ &&
          msg.observation0_final_publisher_instance_id ==
              observation0_publisher_id_ &&
          msg.observation0_final_publish_sequence ==
              observation0_publish_sequence_ &&
          contact_capability_verified_ && msg.odometry_status == SafetyInput::ODOM_VALID &&
          msg.measured_twist.size() == 3;
      if (safety_admission_candidate_)
      {
        {
          std::lock_guard<std::mutex> lock(callback_mutex_);
          safety_admission_candidate_ = gate_ && gate_->RecordPolicyAdmission(
              msg.admission_token, safety_stamp_ns, received_ns);
        }
        if (safety_admission_candidate_)
        {
          EmitStructuredDiagnostic([&]() {
            gzmsg << "B23_ADMISSION_ACCEPTED session=" << session_id_
                << " backend=" << backend_instance_id_
                << " ingress=" << msg.ingress_instance_id << " sample=" << msg.sample_sequence
                << " source_ns=" << safety_stamp_ns << " receive_ns=" << received_ns
                << " processed_ns=" << steady_now_ns
                << " iteration=" << physics_iteration_ << std::endl;
            std::fflush(stdout);
          });
        }
      }
      if (!safety_admission_candidate_) policy_open_ = false;
    }
  }

  GateResult ProcessReceiptGateTick(
      std::int64_t sim_now_ns, std::uint64_t iteration,
      std::optional<ReceiptQueueIdentity> &attempted_receipt,
      TimedGateResult &timed_decision)
  {
    GateResult decision;
    bool log_result = false, log_watchdog = false;
    std::uint64_t key = 0, source_sequence = 0, watermark = 0, next_safe_stop = 0;
    unsigned source = 0;
    std::int64_t last_accepted_ns = 0;
    std::string gate_fault_reason;
    {
      std::lock_guard<std::mutex> lock(callback_mutex_);
      if (!gate_)
        return {GateDisposition::Inhibited, "receipt_gate_missing", {}, false};
      attempted_receipt = gate_->FrontReceiptIdentity();
      timed_decision = gate_->ConsumeNextAtCurrentTime(
          sim_now_ns, [this]() { return steady_clock_now_(); });
      decision = timed_decision.result;
      log_result = decision.disposition == GateDisposition::Pending ||
          decision.disposition == GateDisposition::Faulted ||
          decision.disposition == GateDisposition::Rejected ||
          decision.disposition == GateDisposition::Anchored ||
          decision.disposition == GateDisposition::Applied;
      const auto &reported = timed_decision.prefix_fault ?
          timed_decision.prefix_fault : attempted_receipt;
      key = decision.accepted ? decision.accepted->key.publish_sequence :
          (reported ? reported->key.publish_sequence : 0);
      source = decision.accepted ? static_cast<unsigned>(decision.accepted->source) :
          (reported ? static_cast<unsigned>(reported->source) : 0);
      source_sequence = decision.accepted ? decision.accepted->sequence :
          (reported ? reported->source_sequence : 0);
      last_accepted_ns = gate_->LastAcceptedSteadyNs();
      watermark = gate_->Watermark();
      next_safe_stop = gate_->ExpectedSafeStopSequence();
      if (gate_->WatchdogExpired(timed_decision.steady_now_ns))
      {
        log_watchdog = !gate_->Faulted();
        fault_flags_ |= BackendState::FAULT_COMMAND_STALE;
        gate_->Invalidate("actuator_watchdog_expired");
        policy_open_ = false;
        local_zero_override_ = true;
      }
      gate_fault_reason = gate_->FaultReason();
    }
    if (log_result)
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_RECEIPT_GATE_RESULT disposition="
            << static_cast<unsigned>(decision.disposition)
            << " reason=" << decision.reason
            << " sim_ns=" << sim_now_ns
            << " steady_ns=" << timed_decision.steady_now_ns
            << " accepted_receive_steady_ns=" << (decision.accepted ? last_accepted_ns : 0)
            << " watermark=" << watermark << " next_safe_stop=" << next_safe_stop
            << " key=" << key << " source=" << source
            << " source_sequence=" << source_sequence << std::endl;
        std::fflush(stdout);
      });
    if (log_watchdog)
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_WATCHDOG_INVALIDATED"
            << " sim_ns=" << sim_now_ns << " iteration=" << iteration
            << " steady_ns=" << timed_decision.steady_now_ns
            << " last_accepted_ns=" << last_accepted_ns << " watermark=" << watermark
            << " front_key=" << (attempted_receipt ? attempted_receipt->key.publish_sequence : 0)
            << " disposition=" << static_cast<unsigned>(decision.disposition)
            << " reason=" << decision.reason << std::endl;
        std::fflush(stdout);
      });
    if (decision.disposition == GateDisposition::Faulted &&
        !backend_detail::IsRepeatedZeroWatchdogFault(
            decision, fault_flags_, gate_fault_reason))
      SetFault(BackendState::FAULT_COMMAND_SEQUENCE, decision.reason);
    return decision;
  }

  void ApplyEmergencyZero(gz::sim::EntityComponentManager &ecm)
  {
    WriteAxis(ecm, false, {}, true);
    WriteAxis(ecm, true, {}, true);
    pending_applied_receipt_.reset();
    local_zero_override_ = true;
  }

  bool RetainedSafetyInputFresh(
      std::int64_t sim_now_ns, std::int64_t steady_now_ns) const
  {
    const auto stamp_ns = TimeNs(safety_input_.header.stamp);
    return safety_receive_steady_ns_ > 0 && stamp_ns >= 0 &&
        stamp_ns <= sim_now_ns && sim_now_ns - stamp_ns <= 250'000'000 &&
        steady_now_ns >= safety_receive_steady_ns_ &&
        steady_now_ns - safety_receive_steady_ns_ <= 250'000'000;
  }

  ContactSample BuildContactSample(const gz::sim::UpdateInfo &info,
                                   const gz::sim::EntityComponentManager &ecm)
  {
    ContactSample out; out.physics_iteration = info.iterations;
    out.sim_stamp_ns = TimeNs(info); out.required_mask = collision_bits_.empty() ? 0 :
      ((collision_bits_.size() == 64) ? ~std::uint64_t{0} : ((std::uint64_t{1} << collision_bits_.size()) - 1));
    out.paused = info.paused;
    for (const auto &[collision, bit] : collision_contact_bits_)
    {
      // Mask only the backend's pinned coverage sample. Removing the ECS
      // ContactSensorData component would race Gazebo's Contact::PostUpdate
      // consumer and can crash the simulator.
      if (contact_coverage_fault_fired_ &&
          info.iterations == contact_coverage_fault_target_iteration_ &&
          collision == contact_coverage_fault_target_entity_ &&
          bit == contact_coverage_fault_target_bit_)
        continue;
      const auto *component = ecm.Component<gz::sim::components::ContactSensorData>(collision);
      if (!component) continue;
      const auto &contacts = component->Data();
      out.observed_mask |= bit;
      out.component_present = true;
      for (int i = 0; i < contacts.contact_size(); ++i)
      {
        const auto &contact = contacts.contact(i);
        const auto collision1 = static_cast<gz::sim::Entity>(
          contact.collision1().id());
        const auto collision2 = static_cast<gz::sim::Entity>(
          contact.collision2().id());
        const auto pair = ClassifyContactPair(
          collision1, collision2, floor_collision_entity_,
          collision_entity_names_, wheel_floor_collisions_);
        if (!pair.tracked) continue;
        const bool floor_pair = pair.exact_floor_pair;
        const bool wheel_floor_ignore = pair.wheel_floor_ignore;
        if (floor_pair && wheel_floor_ignore)
        {
          out.wheel_floor_pair = true;
          out.wheel_floor_aggregated = true;
          if (contact.normal_size() == 0 || contact.depth_size() == 0 ||
              contact.normal_size() != contact.depth_size())
          {
            out.wheel_floor_unclassifiable = true;
            continue;
          }
          for (int j = 0; j < contact.normal_size(); ++j)
          {
            const auto &normal = contact.normal(j);
            const double nx = normal.x(), ny = normal.y(), nz = normal.z();
            const double depth = contact.depth(j);
            const double norm = std::sqrt(nx * nx + ny * ny + nz * nz);
            if (!std::isfinite(nx) || !std::isfinite(ny) || !std::isfinite(nz) ||
                !std::isfinite(depth) || norm <= 0.0 || depth < 0.0)
            {
              out.wheel_floor_unclassifiable = true;
              continue;
            }
            constexpr double cos15 = 0.9659258262890683;
            if (std::abs(nz) / norm < cos15 || depth > 0.005)
              out.wheel_floor_contact = true;
          }
        }
        else out.has_robot_external_contact = true;
      }
    }
    out.capability_valid = contact_capability_verified_;
    return out;
  }

  void PublishGroundTruth(const gz::math::Pose3d &pose,
                          const std::array<double,3> &linear,
                          const std::array<double,3> &angular,
                          std::int64_t stamp_ns)
  {
    gz::msgs::Odometry msg;
    auto *frame = msg.mutable_header()->add_data();
    frame->set_key("frame_id"); frame->add_value("world");
    auto *child_frame = msg.mutable_header()->add_data();
    child_frame->set_key("child_frame_id"); child_frame->add_value("base_link");
    auto *p = msg.mutable_pose(); auto *pos = p->mutable_position();
    pos->set_x(pose.Pos().X()); pos->set_y(pose.Pos().Y()); pos->set_z(pose.Pos().Z());
    auto *q = p->mutable_orientation(); q->set_x(pose.Rot().X()); q->set_y(pose.Rot().Y());
    q->set_z(pose.Rot().Z()); q->set_w(pose.Rot().W());
    auto *t = msg.mutable_twist(); auto *l=t->mutable_linear();
    l->set_x(linear[0]); l->set_y(linear[1]); l->set_z(linear[2]);
    auto *a=t->mutable_angular(); a->set_x(angular[0]); a->set_y(angular[1]); a->set_z(angular[2]);
    auto *stamp=msg.mutable_header()->mutable_stamp();
    stamp->set_sec(stamp_ns / 1'000'000'000LL); stamp->set_nsec(stamp_ns % 1'000'000'000LL);
    if (ground_truth_sink_)
    {
      ground_truth_sink_(msg);
      return;
    }
    if (!gt_pub_ || !gt_publisher_)
    {
      SetFault(BackendState::FAULT_CONTEXT,
               "ground_truth_transport_not_initialized");
      return;
    }
    gt_publisher_->Publish(msg);
  }

  std::int64_t PublishBackendState(
      const gz::sim::UpdateInfo &info, std::int64_t stamp_ns,
      std::int64_t *trace_before_elapsed_ns,
      std::int64_t *ros_publish_elapsed_ns,
      std::int64_t *trace_after_elapsed_ns)
  {
    std::lock_guard<std::recursive_mutex> trace_lock(heartbeat_trace_mutex_);
    if (shutdown_started_.load()) return 0;
    const auto lock_wait_started_ns = steady_clock_now_();
    std::lock_guard<std::mutex> status_lock(status_publish_mutex_);
    const auto status_lock_wait_ns = steady_clock_now_() - lock_wait_started_ns;
    const auto publish_steady_ns = steady_clock_now_();
    // Gazebo continues to call PostUpdate while paused. In that state sim
    // time and physics iteration are unchanged, so publishing every callback
    // only floods reliable readers with duplicate status. Keep the paused
    // heartbeat bounded to the existing 10 ms physics-step cadence, while
    // publishing the pause/resume edge immediately. This does not advance
    // contact coverage or relax any consumer freshness limit.
    constexpr std::int64_t kPausedStatusPeriodNs = 10'000'000;
    if (info.paused && last_backend_state_publish_paused_ &&
        publish_steady_ns - last_backend_state_publish_steady_ns_ <
            kPausedStatusPeriodNs)
    {
      return status_lock_wait_ns;
    }
    BackendState msg;
    msg.header.stamp.sec = static_cast<std::int32_t>(stamp_ns / 1'000'000'000LL);
    msg.header.stamp.nanosec = static_cast<std::uint32_t>(stamp_ns % 1'000'000'000LL);
    msg.header.frame_id = world_name_; msg.schema_version = BackendState::SCHEMA_VERSION;
    msg.session_id = session_id_; msg.config_hash = config_hash_;
    msg.backend_instance_id = backend_instance_id_; msg.status_sequence = status_sequence_;
    msg.episode_generation = control_session_bound_ ? episode_generation_ : safety_input_.episode_generation;
    msg.reset_epoch = control_session_bound_ ? reset_epoch_ : safety_input_.reset_epoch;
    msg.runtime_generation = control_session_bound_ ? runtime_generation_ : safety_input_.runtime_generation;
    msg.physics_iteration = info.iterations;
    msg.required_collision_mask = contact_decision_.coverage_complete ? contact_decision_.observed_mask :
      (collision_bits_.size() == 64 ? ~std::uint64_t{0} : ((std::uint64_t{1} << collision_bits_.size()) - 1));
    msg.observed_collision_mask = contact_decision_.observed_mask;
    msg.coverage_complete = contact_decision_.coverage_complete;
    msg.contact_source_healthy = contact_decision_.healthy;
    msg.contact_active = contact_decision_.contact_active;
    MECANUM_BACKEND_TRACE(r1_boundary_for_test_, "snapshot");
    // Sau giao đủ (kể cả HELD), chốt lỗi đã công bố cùng trạng thái chặn.
    // Zero cục bộ đã chặn từ Pre, giữ thời điểm báo lỗi ở exchange kế tiếp.
    const auto late_faults = local_zero_override_ ? 0u : callback_fault_flags_.load();
    if (late_faults) policy_open_ = false;
    msg.paused = info.paused;
    msg.local_zero_override = local_zero_override_;
    msg.fault_flags = fault_flags_ | late_faults;
    msg.actuator_inhibited = !policy_open_ || local_zero_override_ || msg.fault_flags != 0;
    if (!local_zero_override_ && pending_applied_receipt_)
    {
      msg.applied_receipt_valid = true;
      msg.applied_final_publisher_instance_id = pending_applied_receipt_->key.publisher_instance_id;
      msg.applied_final_publish_sequence = pending_applied_receipt_->key.publish_sequence;
      msg.applied_physics_iteration = info.iterations;
      msg.applied_sim_stamp.sec = static_cast<std::int32_t>(stamp_ns / 1'000'000'000LL);
      msg.applied_sim_stamp.nanosec = static_cast<std::uint32_t>(stamp_ns % 1'000'000'000LL);
      application_history_.push_back({
          pending_applied_receipt_->key.publisher_instance_id,
          pending_applied_receipt_->key.publish_sequence, info.iterations,
          stamp_ns, true, false});
      if (application_history_.size() > 128)
        application_history_.erase(application_history_.begin());
    }
    else
    {
      msg.applied_receipt_valid = false;
      msg.applied_final_publisher_instance_id = 0; msg.applied_final_publish_sequence = 0;
      msg.applied_physics_iteration = 0; msg.applied_sim_stamp.sec = 0; msg.applied_sim_stamp.nanosec = 0;
    }
    if (!msg.paused && last_backend_state_ && !last_backend_state_->paused &&
        last_backend_state_->physics_iteration == msg.physics_iteration &&
        TimeNs(last_backend_state_->header.stamp) == stamp_ns)
    {
      const auto repeat_observed_steady_ns = steady_clock_now_();
      const auto repeat_observed_system_ns = NowSystemNs();
      const auto thread_id = std::hash<std::thread::id>{}(std::this_thread::get_id());
      EmitStructuredDiagnostic([&]() {
        gzmsg << "B23_BACKEND_STATUS_REPEAT_PHYSICS_TICK"
            << " status_sequence=" << msg.status_sequence
            << " previous_status_sequence=" << last_backend_state_->status_sequence
            << " physics_iteration=" << msg.physics_iteration
            << " sim_stamp_ns=" << stamp_ns
            << " paused=" << msg.paused
            << " previous_paused=" << last_backend_state_->paused
            << " fault_flags=" << msg.fault_flags
            << " previous_fault_flags=" << last_backend_state_->fault_flags
            << " actuator_inhibited=" << msg.actuator_inhibited
            << " previous_actuator_inhibited=" << last_backend_state_->actuator_inhibited
            << " local_zero_override=" << msg.local_zero_override
            << " previous_local_zero_override=" << last_backend_state_->local_zero_override
            << " applied_receipt_valid=" << msg.applied_receipt_valid
            << " applied_publish_sequence=" << msg.applied_final_publish_sequence
            << " previous_applied_receipt_valid=" << last_backend_state_->applied_receipt_valid
            << " previous_applied_publish_sequence=" << last_backend_state_->applied_final_publish_sequence
            << " steady_ns=" << repeat_observed_steady_ns
            << " system_ns=" << repeat_observed_system_ns
            << " thread_hash=" << thread_id
            << std::endl;
        std::fflush(stdout);
      });
    }
    if (backend_state_sink_)
    {
      backend_state_sink_(msg);
    }
    else
    {
      const auto trace_before_started_ns = steady_clock_now_();
      if (heartbeat_trace_writer_)
        RecordHeartbeatTrace(1, msg.status_sequence);
      if (trace_before_elapsed_ns)
        *trace_before_elapsed_ns = steady_clock_now_() - trace_before_started_ns;
      const auto ros_publish_started_ns = steady_clock_now_();
      const auto ros_publish_started_system_ns = NowSystemNs();
      try
      {
        state_pub_->publish(msg);
      }
      catch (...)
      {
        if (heartbeat_trace_writer_)
          RecordHeartbeatTrace(3, msg.status_sequence);
        throw;
      }
      if (ros_publish_elapsed_ns)
        *ros_publish_elapsed_ns = steady_clock_now_() - ros_publish_started_ns;
      if (msg.applied_receipt_valid)
      {
        const auto publish_return_ns = steady_clock_now_();
        const auto publish_return_system_ns = NowSystemNs();
        EmitStructuredDiagnostic([&]() {
          gzmsg << "B23_APPLIED_STATUS_PUBLISH_TIMING"
              << " publisher_instance=" << msg.applied_final_publisher_instance_id
              << " publish_sequence=" << msg.applied_final_publish_sequence
              << " physics_iteration=" << msg.applied_physics_iteration
              << " sim_stamp_ns=" << stamp_ns
              << " status_sequence=" << msg.status_sequence
              << " publish_begin_ns=" << ros_publish_started_ns
              << " publish_return_ns=" << publish_return_ns
              << " publish_duration_ns=" << publish_return_ns - ros_publish_started_ns
              << " publish_begin_system_ns=" << ros_publish_started_system_ns
              << " publish_return_system_ns=" << publish_return_system_ns
              << std::endl;
          std::fflush(stdout);
        });
      }
      const auto trace_after_started_ns = steady_clock_now_();
      if (heartbeat_trace_writer_)
        RecordHeartbeatTrace(2, msg.status_sequence);
      if (trace_after_elapsed_ns)
        *trace_after_elapsed_ns = steady_clock_now_() - trace_after_started_ns;
    }
    if (pending_applied_receipt_)
      last_accepted_key_ = pending_applied_receipt_->key;
    pending_applied_receipt_.reset();
    last_backend_state_ = msg;
    last_backend_state_publish_steady_ns_ = publish_steady_ns;
    last_backend_state_publish_paused_ = info.paused;
    return status_lock_wait_ns;
  }

  void RecordQueueFault(std::uint32_t cause_id, const char *cause,
                       const char *details)
  {
    PublishCallbackFault(BackendState::FAULT_QUEUE);
    RecordQueueDiagnostic(cause_id, cause, details);
  }

  void RecordQueueDiagnostic(std::uint32_t cause_id, const char *cause,
                             const char *details)
  {
    const auto mask = std::uint32_t{1} << cause_id;
    const auto reported = queue_fault_reported_mask_.fetch_or(mask);
    if ((reported & mask) == 0)
    {
      std::lock_guard<std::mutex> lock(queue_fault_diagnostic_mutex_);
      if (queue_fault_diagnostics_.size() < 32)
        queue_fault_diagnostics_.emplace_back(cause, details);
      else
        queue_fault_diagnostic_overflow_.store(true);
    }
  }

  void FlushQueueFaultDiagnostics()
  {
    std::deque<std::pair<std::string, std::string>> pending;
    {
      std::lock_guard<std::mutex> lock(queue_fault_diagnostic_mutex_);
      pending.swap(queue_fault_diagnostics_);
    }
    for (const auto &[cause, details] : pending)
      EmitStructuredDiagnostic([&]() {
        gzerr << "B23_QUEUE_FAULT cause=" << cause << " " << details << std::endl;
      });
    if (queue_fault_diagnostic_overflow_.exchange(false))
      EmitStructuredDiagnostic([&]() {
        gzerr << "B23_QUEUE_FAULT_DIAGNOSTIC_OVERFLOW capacity=32" << std::endl;
      });
  }

  void SetFault(std::uint32_t flag, std::string reason)
  {
    fault_flags_ |= flag;
    if (fault_reason_.empty())
    {
      fault_reason_ = std::move(reason);
      gzerr << "mecanum_sim_backend inhibited: " << fault_reason_ << std::endl;
    }
    policy_open_ = false;
    if (contact_capability_verified_ || probe_machine_.Running())
    {
      ClearContactCapability();
      ++capability_revision_;
      probe_machine_.Invalidate();
      probe_running_ = false;
      probe_reason_ = "backend_fault_invalidated_contact_capability";
    }
  }

  gz::sim::Entity world_entity_{gz::sim::kNullEntity};
  gz::sim::Entity model_entity_{gz::sim::kNullEntity};
  gz::sim::Entity floor_collision_entity_{gz::sim::kNullEntity};
  gz::sim::Entity probe_sensor_entity_{gz::sim::kNullEntity};
  gz::sim::World world_{gz::sim::kNullEntity};
  gz::sim::Model model_{gz::sim::kNullEntity};
  gz::sim::Link base_link_{gz::sim::kNullEntity};
  bool has_ground_truth_pose_sample_{false};
  std::int64_t last_ground_truth_stamp_ns_{0};
  std::array<double, 3> last_ground_truth_position_{};
  std::array<double, 4> last_ground_truth_orientation_{0, 0, 0, 1};
  InitializationState initialization_state_{InitializationState::UNCONFIGURED};
  std::shared_ptr<const sdf::Element> pending_sdf_;
  std::string configured_model_name_;
  std::string world_name_, model_name_, base_link_name_, session_id_, config_hash_, asset_manifest_hash_;
  std::string probe_collision_name_, fault_reason_;
  std::shared_ptr<ReceiptGate> gate_;
  std::shared_ptr<ContactCoverage> contact_coverage_;
  std::function<std::shared_ptr<ReceiptGate>(GateBinding)> gate_factory_;
  std::function<std::shared_ptr<ContactCoverage>(std::uint32_t)>
      contact_coverage_factory_;
  std::function<void()> after_native_resources_created_;
  std::function<std::function<void()>(
      backend_detail::RuntimeResourceKind, const std::function<void()> &)>
      runtime_resource_factory_;
  std::function<void(backend_detail::RuntimeResourceKind)>
      after_runtime_resource_created_;
  std::vector<std::pair<backend_detail::RuntimeResourceKind,
                        std::function<void()>>> runtime_resource_releases_;
  std::function<void(const BackendState &)> backend_state_sink_;
  std::mutex status_publish_mutex_;
  std::optional<BackendState> last_backend_state_;
  std::int64_t last_backend_state_publish_steady_ns_{};
  bool last_backend_state_publish_paused_{};
  std::function<void(const gz::msgs::Odometry &)> ground_truth_sink_;
  std::unordered_map<std::string,std::uint64_t> collision_bits_;
  std::unordered_map<std::uint64_t,std::string> collision_entity_names_;
  std::unordered_map<gz::sim::Entity,std::uint64_t> collision_contact_bits_;
  std::unordered_set<std::string> wheel_floor_collisions_;
  std::shared_ptr<rclcpp::Context> context_;
  rclcpp::Node::SharedPtr node_;
  rclcpp::Node::SharedPtr receipt_node_;
  std::shared_ptr<rclcpp::executors::SingleThreadedExecutor> executor_;
  std::shared_ptr<rclcpp::executors::SingleThreadedExecutor> receipt_executor_;
  std::thread executor_thread_;
  std::thread receipt_executor_thread_;
  rclcpp::Subscription<Receipt>::SharedPtr receipt_sub_;
  rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr twist_sub_;
  rclcpp::Subscription<SafetyInput>::SharedPtr safety_sub_;
  rclcpp::Publisher<BackendState>::SharedPtr state_pub_;
  rclcpp::Service<BackendControl>::SharedPtr control_service_;
  rclcpp::Client<SpawnEntity>::SharedPtr probe_spawn_client_;
  rclcpp::Client<SetEntityPose>::SharedPtr probe_pose_client_;
  rclcpp::Client<DeleteEntity>::SharedPtr probe_delete_client_;
  ProbeServiceTransport probe_transport_;
  rclcpp::Client<backend_detail::ControlWorld>::SharedPtr reset_pause_client_;
  rclcpp::TimerBase::SharedPtr pause_ack_fault_timer_;
  rclcpp::TimerBase::SharedPtr pause_ack_watchdog_timer_;
  std::function<bool()> reset_pause_ready_;
  std::function<void(std::function<void(bool, std::int64_t)>)> reset_pause_dispatch_;
  std::shared_ptr<PauseMailbox> pause_mailbox_{std::make_shared<PauseMailbox>()};
  std::optional<PauseIntent> pause_intent_;
  bool reset_pause_hold_{}, reset_resume_seen_{}, reset_pause_failed_{};
  std::int64_t reset_hold_sim_ns_{}, reset_hold_advance_ns_{};
  std::uint8_t bound_barrier_state_{};
  std::unique_ptr<gz::transport::Node> gt_pub_;
  std::unique_ptr<gz::transport::Node::Publisher> gt_publisher_;
  hbtrace_writer *heartbeat_trace_writer_{};
  std::recursive_mutex heartbeat_trace_mutex_;
  std::function<void()> heartbeat_trace_append_hook_for_test_;
  std::string heartbeat_trace_error_;
  mutable std::mutex receipt_ingress_mutex_;
  std::deque<ReceiptIngressItem> receipt_ingress_queue_;
  std::function<void(const ReceiptIngressTiming &)>
      receipt_timing_observer_for_test_;
  std::atomic_bool receipt_ingress_overflow_{};
  std::mutex callback_mutex_;
  std::mutex structured_event_log_mutex_;
  std::deque<std::pair<SafetyInput, std::int64_t>> safety_queue_;
  std::string policy_order_fault_;
  std::string receipt_fault_mode_;
  std::string contact_coverage_fault_mode_;
  std::uint64_t contact_coverage_fault_target_iteration_{};
  std::atomic<std::int64_t> contact_coverage_fault_query_ack_ns_{};
  gz::sim::Entity contact_coverage_fault_target_entity_{};
  std::uint64_t contact_coverage_fault_target_bit_{};
  bool contact_coverage_fault_fired_{};
  bool receipt_fault_used_{};
  std::optional<std::pair<ReceiptFacts, std::int64_t>> held_policy_receipt_;
  bool policy_order_hold_reported_{};
  std::deque<PendingControl> control_queue_;
  std::shared_ptr<ProbeServiceMailbox> probe_service_mailbox_{
      std::make_shared<ProbeServiceMailbox>()};
  std::map<std::uint64_t, CachedControl> control_cache_;
  std::uint64_t inhibit_writing_{};
  // Một luồng update duy nhất. CAS và fetch_or dùng chung thứ tự nguyên tử.
  // Bit quyền chỉ sống trong một setter POLICY, không xuất ra BackendState.
  struct AxisInterlock
  {
    static_assert(std::atomic<std::uint64_t>::is_always_lock_free);
    static constexpr std::uint64_t grant = 1ULL << 32;
    std::atomic<std::uint64_t> word{};
    std::uint32_t load() const { return static_cast<std::uint32_t>(word.load()); }
    void Publish(std::uint32_t bits) { word.fetch_or(bits); }
    std::uint32_t Drain()
    {
      // Chỉ PreUpdate lấy lỗi về fault_flags_ trước mọi lần cấp quyền.
      return static_cast<std::uint32_t>(word.fetch_and(grant));
    }
    bool Acquire()
    {
      std::uint64_t empty = 0;
      return word.compare_exchange_strong(empty, grant);
    }
    struct Release
    {
      AxisInterlock *owner;
      ~Release() { if (owner) owner->word.fetch_and(~grant); }
    };
  };
  std::shared_ptr<AxisInterlock> interlock_{std::make_shared<AxisInterlock>()};
  AxisInterlock &callback_fault_flags_{*interlock_};
  std::atomic<std::uint32_t> queue_fault_reported_mask_{};
  std::mutex queue_fault_diagnostic_mutex_;
  std::deque<std::pair<std::string, std::string>> queue_fault_diagnostics_;
  std::atomic_bool queue_fault_diagnostic_overflow_{};
  SafetyInput safety_input_;
  geometry_msgs::msg::Twist captured_twist_;
  std::int64_t captured_twist_received_steady_ns_{};
  std::int64_t safety_receive_steady_ns_{};
  std::uint64_t policy_instance_id_{}, backend_instance_id_{1}, status_sequence_{}, physics_iteration_{};
  std::uint64_t coordinator_ingress_instance_id_{};
  std::uint64_t bound_final_publisher_instance_id_{};
  std::uint64_t bound_policy_source_instance_id_{};
  std::uint64_t bound_safe_stop_source_instance_id_{};
  std::uint64_t next_control_request_sequence_{1};
  std::uint64_t control_binding_revision_{};
  std::uint64_t lifecycle_sequence_{}, episode_generation_{};
  std::int64_t barrier_stamp_ns_{};
  std::int64_t lifecycle_header_stamp_ns_{};
  std::uint32_t reset_epoch_{}, runtime_generation_{};
  std::uint32_t fault_flags_{};
  std::int64_t last_sim_ns_{}, last_sim_advance_steady_ns_{}, selected_steady_ns_{};
  bool configured_{}, runtime_resources_ready_{}, policy_open_{};
  std::function<std::int64_t()> steady_clock_now_{[] { return NowSteadyNs(); }};
  bool local_zero_override_{true}, measurement_healthy_{};
  bool contact_capability_verified_{};
  std::atomic<std::uint64_t> contact_proof_generation_{};
  bool probe_running_{};
  bool contact_probe_only_{};
  std::string contact_only_engine_fingerprint_;
  std::int64_t last_probe_sim_ns_{};
  bool observation0_authorized_{};
  bool safety_admission_candidate_{};
  std::int64_t observation0_cutoff_ns_{};
  std::uint64_t observation0_publisher_id_{}, observation0_publish_sequence_{};
  std::uint64_t last_safety_sample_sequence_{};
  bool control_session_bound_{}, control_mutation_pending_{};
  std::optional<ReceiptFacts> selected_receipt_, pending_applied_receipt_;
  std::optional<ReceiptKey> last_accepted_key_;
  std::vector<ReceiptFacts> accepted_receipt_history_;
  std::vector<AppliedReceiptFact> application_history_;
  std::vector<ContactHistoryFact> contact_history_;
  ContactProbeMachine probe_machine_;
  ContactDecision contact_decision_;
  std::string probe_model_sdf_path_, probe_reason_;
  std::string proof_collision_registry_sha256_, proof_world_name_;
  std::string proof_physics_engine_plugin_, proof_gz_sim_version_;
  std::string engine_fingerprint_reason_;
  std::string observed_engine_plugin_path_;
  std::string proof_physics_engine_fingerprint_sha256_;
  std::string proof_probe_model_name_, proof_probe_collision_name_;
  std::string proof_floor_collision_name_, proof_session_id_;
  std::string proof_config_hash_, proof_asset_manifest_hash_;
  std::uint64_t capability_revision_{}, probe_start_request_sequence_{};
  std::uint64_t proof_backend_instance_id_{}, proof_contact_first_iteration_{};
  std::uint64_t proof_contact_last_iteration_{}, proof_empty_first_iteration_{};
  std::uint64_t proof_empty_last_iteration_{};
  std::int64_t proof_contact_first_stamp_ns_{}, proof_contact_last_stamp_ns_{};
  std::int64_t proof_empty_first_stamp_ns_{}, proof_empty_last_stamp_ns_{};
  std::int64_t proof_stamp_ns_{};
  std::uint64_t last_probe_pose_iteration_{};
  std::uint64_t probe_pose_component_request_iteration_{};
  std::uint64_t probe_lift_request_iteration_{};
  std::uint64_t probe_lift_ack_iteration_{};
  gz::sim::Entity probe_link_entity_{gz::sim::kNullEntity};
  bool probe_spawn_sent_{}, probe_lift_sent_{}, probe_remove_sent_{};
  bool late_spawn_cleanup_pending_{}, late_spawn_remove_sent_{};
  bool probe_spawn_inflight_{};
  std::vector<gz::sim::Entity> probe_spawn_baseline_entity_ids_;
};
}  // namespace mecanum_sim_backend

GZ_ADD_PLUGIN(mecanum_sim_backend::BackendSystem, gz::sim::System,
              gz::sim::ISystemConfigure, gz::sim::ISystemReset,
              gz::sim::ISystemPreUpdate,
              gz::sim::ISystemPostUpdate)
GZ_ADD_PLUGIN_ALIAS(mecanum_sim_backend::BackendSystem,
                    "mecanum_sim_backend::BackendSystem")
