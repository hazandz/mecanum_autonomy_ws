#include <sdf/Box.hh>
#include <sdf/Cylinder.hh>
#include <gz/sim/System.hh>
#include <gz/plugin/Register.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/Collision.hh>
#include <gz/sim/components/ContactSensorData.hh>
#include <gz/sim/components/Geometry.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/Link.hh>
#include <fstream>
#include <iomanip>
#include <set>
using namespace gz::sim;
namespace c = gz::sim::components;
// Chỉ quan sát ECM. Mốc PreUpdate là nhãn bước sắp thực thi.
struct Monitor: System, ISystemPreUpdate, ISystemUpdate, ISystemPostUpdate {
 std::ofstream f{std::string(getenv("HOME"))+"/ecm.tsv"};
 std::set<Entity> seen;
 void dump(const char *phase,const UpdateInfo &i,const EntityComponentManager &ecm){
  if(i.paused)return;
  auto t=std::chrono::duration_cast<std::chrono::nanoseconds>(i.simTime).count();
  auto m=std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
  f<<std::setprecision(17);
  auto head=[&](const char*k,Entity e){f<<phase<<"\t"<<i.iterations<<"\t"<<t<<"\t"<<m<<"\t"<<k<<"\t"<<e<<"\t";};
  auto pose=[&](Entity e){auto p=worldPose(e,ecm);auto r=p.Rot();
    f<<p.X()<<" "<<p.Y()<<" "<<p.Z()<<" "<<r.W()<<" "<<r.X()<<" "<<r.Y()<<" "<<r.Z();};
  ecm.Each<c::Link,c::Name>([&](Entity e,const c::Link*,const c::Name*n){
    if(n->Data()=="base_link"){head("base",e);pose(e);f<<"\n";}return true;});
  ecm.Each<c::Collision,c::Name>([&](Entity e,const c::Collision*,const c::Name*n){
    if(seen.insert(e).second){
      head("shape",e);f<<scopedName(e,ecm,"::",false)<<"\t";pose(e);
      auto g=ecm.Component<c::Geometry>(e);
      if(g){auto &a=g->Data();
        if(a.BoxShape())f<<"\tbox "<<a.BoxShape()->Size();
        else if(a.CylinderShape())f<<"\tcylinder "<<a.CylinderShape()->Radius()<<" "<<a.CylinderShape()->Length();
        else f<<"\ttype "<<int(a.Type());}
      f<<"\n";
    }
    {
      head("pose",e);pose(e);f<<"\n";
    }
    auto d=ecm.Component<c::ContactSensorData>(e);
    if(d){
      auto &v=d->Data();
      head("state",e);f<<v.contact_size()<<"\t"<<v.header().has_stamp()<<"\t"<<v.header().stamp().sec()*1000000000LL+v.header().stamp().nsec()<<"\n";
      for(auto &a:v.contact()){
        head("pair",e);f<<a.collision1().id()<<"\t"<<a.collision2().id()<<"\t"<<a.header().has_stamp()<<"\t"<<a.header().stamp().sec()*1000000000LL+a.header().stamp().nsec()<<"\t"<<a.ShortDebugString()<<"\n";
      }
    }
    return true;});
  f.flush();
 }
 void PreUpdate(const UpdateInfo&i, EntityComponentManager&e) override{dump("pre",i,e);}
 void Update(const UpdateInfo&i, EntityComponentManager&e) override{dump("update",i,e);}
 void PostUpdate(const UpdateInfo&i,const EntityComponentManager&e) override{dump("post",i,e);}
};
GZ_ADD_PLUGIN(Monitor,System,ISystemPreUpdate,ISystemUpdate,ISystemPostUpdate)
