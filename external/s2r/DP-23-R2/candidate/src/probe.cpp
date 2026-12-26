#include <gz/sim/System.hh>
#include <gz/sim/Link.hh>
#include <gz/sim/Model.hh>
#include <gz/sim/World.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/Pose.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/ParentEntity.hh>
#include <gz/sim/components/Sensor.hh>
#include <gz/plugin/Register.hh>
#include <gz/sim/components/GpuLidar.hh>
#include <atomic>
#include <set>
#include <gz/sim/components/Model.hh>
#include <gz/sim/components/World.hh>
#include <gz/sim/ServerConfig.hh>
#include <chrono>
#include <stdexcept>
namespace sim=gz::sim;
namespace cp=sim::components;
using Sink=void(*)(uint64_t,uint64_t,uint64_t,int64_t,const double*);
static Sink sink=nullptr;
static std::string actual;
static std::atomic<bool> configured{false};
extern "C" const char *observed_scene(){
 return configured.load()?actual.c_str():nullptr;
}
// Liên kết cùng DSO trong tiến trình máy chủ. Chỉ cấu hình, không chạy server.
extern "C" bool configure_owner(sim::ServerConfig *cfg,const char *world,Sink out){
 if(!cfg||!out||sink||!cfg->SetSdfFile(world)) return false;
 cfg->SetHeadlessRendering(true);
 cfg->SetSeed(20261029);
 sink=out;
 return true;
}
class Probe final: public sim::System,public sim::ISystemConfigure,public sim::ISystemPostUpdate{
 sim::Entity model{},link{},world{},sensor{};
 bool valid(const sim::EntityComponentManager &e) const {
  auto name=[&](auto id){return e.ComponentData<cp::Name>(id);};
  auto parent=[&](auto id){return e.ComponentData<cp::ParentEntity>(id);};
  auto lidar=sim::Model(model).LinkByName(e,"lidar_frame");
  auto gpu=e.Component<cp::GpuLidar>(sensor);
  // Đếm cả thực thể ngoài tên đích, kể cả mô hình tĩnh của cảnh.
  std::multiset<std::string> models;
  e.Each<cp::Model>([&](const sim::Entity &id,const cp::Model*){
    models.insert(name(id).value_or("")); return true;
  });
  if(models!=std::multiset<std::string>{"ground_plane","arena_walls","obstacle_0","mecanum_b2"} ||
     e.EntitiesByComponents(cp::World()).size()!=1 ||
     e.EntitiesByComponents(cp::GpuLidar()).size()!=1) return false;
  return world && model && link && sensor && lidar && gpu && gpu->Data().Topic()=="/b2/scan" &&
   sim::World(world).Valid(e) && name(world)=="b2_training_arena" &&
   sim::Model(model).Valid(e) && parent(model)==world && name(model)=="mecanum_b2" &&
   sim::Link(link).Valid(e) && parent(link)==model && name(link)=="base_link" &&
   parent(sensor)==lidar && name(sensor)=="B2_GENERIC_2D_V1" && e.Component<cp::Sensor>(sensor)
   && e.Component<cp::Pose>(link) && e.Component<cp::Pose>(model);
 }
 public:
 void Configure(const sim::Entity &id,const std::shared_ptr<const sdf::Element>&,
                sim::EntityComponentManager &e,sim::EventManager&) override {
  model=id;
  world=sim::worldEntity(id,e);
  link=sim::Model(id).LinkByName(e,"base_link");
  sensor=e.EntityByComponents(cp::ParentEntity(sim::Model(id).LinkByName(e,"lidar_frame")),
                              cp::Name("B2_GENERIC_2D_V1"),cp::Sensor());
  if(!sink||!valid(e)) throw std::runtime_error("probe/identity");
  if(configured.load())throw std::runtime_error("probe/duplicate");
  for(auto entity:{world,model,link,sensor})actual+=e.Component<cp::Name>(entity)->Data()+"\n";
  sim::Link(link).EnableVelocityChecks(e);
  configured.store(true);
 }
 void PostUpdate(const sim::UpdateInfo &i,const sim::EntityComponentManager &e) override {
  auto ns=std::chrono::duration_cast<std::chrono::nanoseconds>(i.simTime).count();
  if(!sink) throw std::runtime_error("probe/sink");
  if(i.paused||!valid(e)||i.dt!=std::chrono::milliseconds(10))
   return sink(world,link,i.iterations,ns,nullptr);
  const auto p=sim::worldPose(link,e);
  auto v=sim::Link(link).WorldLinearVelocity(e),w=sim::Link(link).WorldAngularVelocity(e);
  if(!v||!w) return sink(world,link,i.iterations,ns,nullptr);
  const double row[]={p.X(),p.Y(),p.Z(),p.Roll(),p.Pitch(),p.Yaw(),
     v->X(),v->Y(),v->Z(),w->X(),w->Y(),w->Z(),
     p.Rot().W(),p.Rot().X(),p.Rot().Y(),p.Rot().Z()};
  sink(world,link,i.iterations,ns,row);
 }
};
GZ_ADD_PLUGIN(Probe,sim::System,sim::ISystemConfigure,sim::ISystemPostUpdate)
