// Chỉ dùng trong phiên nghiên cứu B23 biệt lập, không có đầu lệnh chuyển động.
#include <gz/sim/System.hh>
#include <gz/sim/EventManager.hh>
#include <gz/sim/Events.hh>
#include <gz/sim/rendering/Events.hh>
#include <gz/plugin/Register.hh>
#include <unistd.h>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <string>
#include <stdexcept>

namespace b23 {
namespace sim = gz::sim;
static long long mono() {
  using namespace std::chrono;
  return duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
}

class StopAtPause final : public sim::System, public sim::ISystemConfigure,
                          public sim::ISystemPreUpdate {
  sim::EventManager *events = nullptr;
  std::string partition, root;
  bool issued = false;
  gz::common::ConnectionPtr teardown;

  public: void Configure(const sim::Entity &, const std::shared_ptr<const sdf::Element> &,
                         sim::EntityComponentManager &, sim::EventManager &manager) override {
    const char *home = std::getenv("HOME");
    const char *part = std::getenv("GZ_PARTITION");
    if (!home || !part || std::string(part).rfind("b23-lite-b2edc5a8-",0)!=0)
      throw std::runtime_error("Sai phiên nghiên cứu");
    partition = part;
    root = std::string(home) + "/close.";
    if (std::ifstream(root+"request") || std::ifstream(root+"ack") ||
        std::ifstream(root+"render"))
      throw std::runtime_error("Có dấu đóng từ trước");
    events = &manager;
    // Callback không giữ con trỏ tới plugin. Gazebo quản lý luồng render.
    teardown = manager.Connect<sim::events::RenderTeardown>([path=root+"render"] {
      std::ofstream(path,std::ios::app) << getpid() << ' ' << mono() << std::endl;
    });
  }

  public: void PreUpdate(const sim::UpdateInfo &info, sim::EntityComponentManager &) override {
    if (issued || !info.paused) return;
    std::ifstream in(root+"request");
    if (!in) return;
    std::string id,extra;
    long long pid,stamp,epoch,nonce;
    using namespace std::chrono;
    const auto now = duration_cast<nanoseconds>(info.simTime).count();
    if (!(in>>id>>pid>>stamp>>epoch>>nonce) || in>>extra || id!=partition ||
        pid!=getpid() || epoch<=0 || stamp!=now || now<=0 || nonce<=0 || nonce>mono())
      return;
    issued = true;
    const auto begin = mono();
    // Phát đồng bộ trên luồng cập nhật. Không tạo stopThread qua ServerControl.
    events->Emit<sim::events::Stop>();
    std::ofstream(root+"ack") << id << ' ' << pid << ' ' << stamp << ' ' << epoch
       << ' ' << nonce << ' ' << begin << ' ' << mono() << std::endl;
  }
};
}
GZ_ADD_PLUGIN(b23::StopAtPause,gz::sim::System,gz::sim::ISystemConfigure,gz::sim::ISystemPreUpdate)
