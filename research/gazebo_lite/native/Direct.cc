#include <gz/sim/System.hh>
#include <gz/sim/EventManager.hh>
#include <gz/sim/rendering/Events.hh>
#include <gz/sim/components/Collision.hh>
#include <gz/sim/components/GpuLidar.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/Pose.hh>
#include <gz/plugin/Register.hh>
#include <gz/rendering/RenderingIface.hh>
#include <gz/rendering/Scene.hh>
#include <gz/rendering/GpuRays.hh>
#include <gz/rendering/RayQuery.hh>
#include <gz/msgs/laserscan.pb.h>
#include <gz/msgs/Utility.hh>
#include <gz/transport/Node.hh>
#include <fstream>
#include <map>
#include <mutex>
#include <iomanip>
#include <cmath>
#include "scene.hh"
namespace b23 {
namespace gr=gz::rendering;
namespace cp=gz::sim::components;
using namespace gz::sim;
using namespace std::chrono;
using Pose=gz::math::Pose3d;
using Scan=gz::msgs::LaserScan;
long long now(){return duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();}
void vec(std::ostream &o,const gz::math::Vector3d &v){o<<v.X()<<' '<<v.Y()<<' '<<v.Z();}
void pose(std::ostream &o,const Pose &v){
 vec(o,v.Pos());auto q=v.Rot();o<<' '<<q.W()<<' '<<q.X()<<' '<<q.Y()<<' '<<q.Z();
}
struct Direct final: System,ISystemConfigure,ISystemPreUpdate,ISystemUpdate {
 gz::transport::Node node;
 gz::transport::Node::Publisher pub;
 Entity sensor=0,body=0;
 std::mutex lock;
 std::map<long long,std::pair<Pose,long long>> snapshots;
 long long last=0,epoch=0;
 Trace trace;
 std::ofstream poses,beams;
 std::weak_ptr<gr::GpuRays> bound;
 gz::common::ConnectionPtr frame,pre,stop;
 void PreUpdate(const UpdateInfo &,EntityComponentManager &e) override{
  if(!sensor) sensor=e.EntityByComponents(cp::Name("rplidar"));
  if(sensor && !e.Component<cp::GpuLidar>(sensor)) throw std::runtime_error("Sai sensor");
  if(!body) body=e.EntityByComponents(cp::Collision(),cp::Name("base_link_fixed_joint_lump__s3_d3_base_contact_collision_collision"));
  for(auto i:{body,sensor}) if(i && !e.Component<cp::WorldPose>(i))e.CreateComponent(i,cp::WorldPose());
 }
 void Update(const UpdateInfo &u,EntityComponentManager &e) override{
  if(u.paused || !sensor || !body)return;
  auto t=duration_cast<nanoseconds>(u.simTime).count();
  const auto p=e.Component<cp::WorldPose>(sensor)->Data();
  const auto b=e.Component<cp::WorldPose>(body)->Data();
  poses<<t<<'\t'<<u.iterations<<'\t'<<now()<<'\t'<<sensor<<'\t'<<body<<'\t';
  pose(poses,p);poses<<'\t';pose(poses,b);poses<<std::endl;
  std::lock_guard<std::mutex> g(lock);
  long long ep,after;
  std::ifstream in(std::string(getenv("HOME"))+"/epoch");
  if(!(in>>ep>>after)||ep<=0||t<=after||t<=last||(epoch&&ep!=epoch&&(ep!=epoch+1||after!=last)))
    throw std::runtime_error("Sai epoch hoặc stamp");
  last=t;epoch=ep;
  snapshots.emplace(t,std::make_pair(p,ep));
  if(snapshots.size()>100)snapshots.erase(snapshots.begin());
 }
 void measure(gr::ScenePtr sc, std::shared_ptr<gr::GpuRays> r){
  const auto t=duration_cast<nanoseconds>(sc->Time()).count();
  if(!t)return;
  Pose p;long long ep;
  {std::lock_guard<std::mutex> g(lock);
   if(!snapshots.count(t)){beams<<"MISSING\t"<<t<<std::endl;return;}
   std::tie(p,ep)=snapshots.at(t);snapshots.erase(t);}
  if(r->NearClipPlane()!=.1 || r->FarClipPlane()!=8.)throw std::runtime_error("Sai miền đo");
  std::array<V,360> directions;
  double dz=0;
  for(int i=0;i<360;i++){
   double a=(i-180)*(M_PI/180);
   directions[i]=p.Rot().RotateVector({std::cos(a),std::sin(a),0});
   dz=std::max(dz,16*std::abs(directions[i].Z()));
  }
  auto q=std::make_unique<WorldQuery>(sc,p.Pos(),r->NearClipPlane(),trace,t,ep,dz);
  Scan m;
  auto stamp=m.mutable_header()->mutable_stamp();
  stamp->set_sec(t/1000000000);stamp->set_nsec(t%1000000000);
  auto key=m.mutable_header()->add_data();key->set_key("frame_id");key->add_value("lidar_frame");
  m.set_frame("lidar_frame");gz::msgs::Set(m.mutable_world_pose(),p);
  m.set_angle_min(-M_PI);m.set_angle_max(179*(M_PI/180));m.set_angle_step(M_PI/180);
  m.set_range_min(.1);m.set_range_max(8);m.set_count(360);m.set_vertical_count(1);
  beams<<"F\t"<<t<<'\t'<<now()<<'\t'<<r->Id()<<'\t';pose(beams,p);beams<<'\t';pose(beams,r->WorldPose());beams<<'\n';
  for(int i=0;i<360;i++){
   const auto d=directions[i];
   q->SetDirection(d);
   const auto hit=q->ClosestPoint(false);
   const auto x=hit.distance;
   float v=x;
   if(!std::isfinite(x)||x<=0)v=NAN;
   else if(x>8)v=INFINITY;
   else if(x<.1)v=-INFINITY;
   m.add_ranges(v);m.add_intensities(0.0);
   beams<<i<<'\t';vec(beams,q->Direction());beams<<'\t'<<hit.objectId<<'\t'<<x<<'\t';
   vec(beams,hit.point);beams<<'\t'<<v<<'\n';
  }
  trace.log<<"E "<<t<<std::endl;
  if(!trace.log)throw std::runtime_error("Lỗi vết");
  auto begin=now();bool ok=pub.Publish(m);
  beams<<"P\t"<<t<<'\t'<<begin<<'\t'<<now()<<'\t'<<ok<<std::endl;
  if(!ok||!beams)throw std::runtime_error("Lỗi vết đo");
 }
 void Configure(const Entity &,const std::shared_ptr<const sdf::Element> &,
                 EntityComponentManager &,EventManager &events) override {
  std::string dir=std::getenv("HOME");
  poses.open(dir+"/physical.tsv");beams.open(dir+"/beams.tsv");
  poses<<std::setprecision(17);beams<<std::setprecision(17);
  pub=node.Advertise<Scan>("/scan");
  pre=events.Connect<events::PreRender>([this](){
   auto sc=gr::sceneFromFirstRenderEngine();
   if(!sc)return;
   for(unsigned i=0;i<sc->SensorCount();++i){
    auto r=std::dynamic_pointer_cast<gr::GpuRays>(sc->SensorByIndex(i));
    if(!r || (bound.lock()==r && frame))continue;
    frame.reset();bound=r;
    frame=r->ConnectNewGpuRaysFrame([this,s=std::weak_ptr<gr::Scene>(sc)](
      const float *,unsigned,unsigned,unsigned,const std::string &){measure(s.lock(),bound.lock());});
   }
  });
  stop=events.Connect<events::RenderTeardown>([this](){frame.reset();bound.reset();trace.log<<"D "<<now()<<std::endl;});
 }
};
}
GZ_ADD_PLUGIN(b23::Direct,gz::sim::System,gz::sim::ISystemConfigure,gz::sim::ISystemPreUpdate,gz::sim::ISystemUpdate)
