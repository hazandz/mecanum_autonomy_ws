#pragma once

#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <optional>
#include <string>
#include <utility>

namespace mecanum_sim_backend
{
using AdmissionToken = std::array<std::uint8_t, 16>;

struct ReceiptKey
{
  std::uint64_t publisher_instance_id{};
  std::uint64_t publish_sequence{};
};

struct ReceiptQueueIdentity
{
  ReceiptKey key;
  std::uint8_t source{};
  std::uint64_t source_sequence{};
};

struct ReceiptFacts
{
  std::string session_id;
  std::string config_hash;
  ReceiptKey key;
  std::uint64_t episode_generation{};
  std::uint32_t reset_epoch{};
  std::uint32_t runtime_generation{};
  std::uint64_t step_index{};
  std::string transition_id;
  std::uint8_t source{};
  std::uint64_t sequence{};
  std::uint64_t source_instance_id{};
  std::int64_t stamp_ns{};
  std::string frame_id;
  std::array<double, 6> twist{};
};

enum class GateDisposition
{
  Inhibited, Pending, Anchored, Applied, Duplicate, Rejected, Faulted
};

struct GateResult
{
  GateDisposition disposition{GateDisposition::Inhibited};
  std::string reason;
  std::optional<ReceiptFacts> accepted;
  bool refresh_watchdog{};
};

struct TimedGateResult
{
  GateResult result;
  std::int64_t steady_now_ns{};
  // Chỉ chặn motion. Không chứng nhận, tiêu thụ hay làm mới tuổi của STOP.
  bool stop_queued{};
  std::optional<ReceiptQueueIdentity> prefix_fault{};
};

struct GateBinding
{
  std::string session_id;
  std::string config_hash;
  std::string frame_id{"base_link"};
  std::uint64_t final_publisher_instance_id{};
  std::int64_t barrier_stamp_ns{};
  std::uint64_t episode_generation{};
  std::uint32_t reset_epoch{};
  std::uint32_t runtime_generation{};
  std::uint64_t safe_stop_source_instance_id{};
  std::uint64_t next_safe_stop_sequence{};
  std::uint64_t policy_source_instance_id{};
  std::uint64_t next_policy_sequence{};
  std::uint64_t expected_step_index{};
  std::string expected_transition_id;
  std::int64_t max_ros_age_ns{500'000'000};
  std::int64_t max_steady_age_ns{500'000'000};
  bool require_policy_admission{};
  double max_vx{0.25};
  double max_vy{0.20};
  double max_wz{0.80};
};

class ReceiptGate
{
public:
  static constexpr std::size_t kQueueCapacity = 128;
  static constexpr std::int64_t kWatchdogNs = 100'000'000;
  explicit ReceiptGate(GateBinding binding);
  bool Enqueue(ReceiptFacts receipt, std::int64_t receive_steady_ns);
  GateResult ConsumeNext(std::int64_t now_ros_ns, std::int64_t now_steady_ns);
  TimedGateResult ConsumeNextAtCurrentTime(
      std::int64_t now_ros_ns, const std::function<std::int64_t()> &steady_now);
  bool WatchdogExpired(std::int64_t now_steady_ns) const;
  bool SetExpectedPolicyStep(std::uint64_t step_index,
                             std::uint64_t source_sequence,
                             std::string transition_id,
                             std::int64_t action_barrier_ns = 0,
                             AdmissionToken token = {},
                             std::int64_t bound_ros_ns = -1,
                             std::int64_t bound_steady_ns = -1);
  bool RecordPolicyAdmission(const AdmissionToken &token,
                            std::int64_t source_ros_ns,
                            std::int64_t receive_steady_ns);
  void RevokePolicyAdmission();
  bool PinResetFence(std::uint64_t sequence);
  bool ResetFenceHeld() const;
  bool QueueEmpty() const;
  std::optional<std::int64_t> FrontPolicyReceiveSteadyNs() const;
  std::optional<ReceiptQueueIdentity> FrontReceiptIdentity() const;
  bool BindResetContext(std::int64_t barrier_stamp_ns,
                        std::uint64_t episode_generation,
                        std::uint32_t reset_epoch,
                        std::uint32_t runtime_generation,
                        std::uint64_t next_safe_stop_sequence);
  void Invalidate(std::string reason);
  bool Faulted() const;
  std::uint64_t Watermark() const;
  std::uint64_t ExpectedSafeStopSequence() const;
  bool HasPendingPolicyStep() const;
  std::int64_t LastAcceptedSteadyNs() const;
  std::string FaultReason() const;

private:
  friend class ReceiptGateTestPeer;
  struct PolicyIdentity
  {
    std::uint64_t step_index{};
    std::uint64_t source_sequence{};
    std::string transition_id;
    std::int64_t action_barrier_ns{};
    AdmissionToken token{};
    std::int64_t bound_ros_ns{-1};
    std::int64_t bound_steady_ns{-1};
    std::optional<std::pair<std::int64_t, std::int64_t>> admission;

  };
  struct QueuedReceipt { ReceiptFacts facts; std::int64_t receive_steady_ns{}; };
  GateResult Fault(std::string reason);
  bool ValidPayload(const ReceiptFacts &, std::string &) const;
  bool HasFreshQueuedSafeStop(std::int64_t now_steady_ns) const;
  static bool Equal(const ReceiptFacts &, const ReceiptFacts &);
  GateBinding binding_;
  std::deque<QueuedReceipt> queue_;
  std::optional<ReceiptFacts> last_receipt_;
  std::optional<std::int64_t> last_source_stamp_ns_;
  std::optional<PolicyIdentity> pending_policy_;
  std::optional<PolicyIdentity> current_policy_;
  std::optional<std::uint64_t> reset_fence_;
  std::deque<ReceiptFacts> replay_history_;
  std::int64_t current_action_barrier_ns_{};
  std::uint64_t watermark_{};
  std::int64_t last_accepted_steady_ns_{};
  bool anchored_{};
  bool require_contiguous_anchor_{};
  bool faulted_{};
  std::string fault_reason_;
};
}  // namespace mecanum_sim_backend
