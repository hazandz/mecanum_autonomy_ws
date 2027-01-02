// Chỉ bật báo cáo vận tốc tại gốc base_link. Không ghi lệnh hoặc trạng thái cơ học.
#include <gz/sim/Link.hh>
#include <gz/sim/System.hh>
#include <gz/sim/Util.hh>
#include <gz/sim/components/Link.hh>
#include <gz/sim/components/Name.hh>
#include <gz/sim/components/Joint.hh>
#include <gz/sim/components/JointPosition.hh>
#include <gz/sim/components/JointVelocity.hh>
#include <gz/sim/components/JointVelocityCmd.hh>
#include <gz/plugin/Register.hh>
#include <fstream>
#include <gz/sim/components/LinearVelocity.hh>
#include <gz/sim/components/AngularVelocity.hh>
#include <gz/sim/components/Collision.hh>
#include <gz/sim/components/ParentEntity.hh>
#include <gz/sim/components/Pose.hh>
#include <array>
#include <unistd.h>
using namespace gz::sim;
namespace c=gz::sim::components;
struct Phase final: System, ISystemPreUpdate, ISystemUpdate, ISystemPostUpdate {
 std::ofstream local{std::string(getenv("HOME"))+"/local.tsv"};
 Entity base=kNullEntity;
 Entity witness=kNullEntity;
 std::ofstream fresh{std::string(getenv("HOME"))+"/fresh.tsv"};
 // Đọc cùng gốc thân qua nhánh ECM cho thực thể con. Không đổi Pose hoặc va chạm.
 void capture(const UpdateInfo &i,const EntityComponentManager &e) {
   auto p=e.Component<c::Pose>(witness);
   auto parent=e.Component<c::ParentEntity>(witness);
   auto v=e.Component<c::WorldLinearVelocity>(witness);
   auto w=e.Component<c::WorldAngularVelocity>(witness);
   auto q=e.Component<c::WorldPose>(witness);
   fresh<<i.iterations<<' '<<std::chrono::duration_cast<std::chrono::nanoseconds>(i.simTime).count()
        <<' '<<base<<' '<<witness<<' '<<now();
   if(!p||!parent||parent->Data()!=base||!e.Component<c::Collision>(witness)||!v||!w||!q){
     fresh<<" UNKNOWN"<<std::endl;
     return;
   }
   for(auto a:{p->Data(),q->Data()}){
     auto r=a.Rot();
     fresh<<std::hexfloat<<' '<<a.X()<<' '<<a.Y()<<' '<<a.Z()<<' '<<r.W()<<' '<<r.X()<<' '<<r.Y()<<' '<<r.Z();
   }
   for(auto a:{v->Data(),w->Data()})
     for(int k=0;k<3;++k)fresh<<' '<<a[k];
   fresh<<std::endl;
 }
 std::array<Entity,4> joints{};
 std::ofstream log{std::string(getenv("HOME"))+"/phase.tsv"};
 static long long now(){return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}
 template<class T> void scalar(const EntityComponentManager &e, Entity j) {
   auto v=e.Component<T>(j);
   log<<' '<<(v && v->Data().size()==1?v->Data()[0]:NAN);
 }
 void read(const UpdateInfo &i,const EntityComponentManager &e,const char *tag) {
   if(i.paused||!base)return;
   log<<tag<<' '<<i.iterations<<' '<<std::chrono::duration_cast<std::chrono::nanoseconds>(i.simTime).count()<<' '<<std::chrono::duration_cast<std::chrono::nanoseconds>(i.dt).count()<<' '<<gettid()<<' '<<now()<<' '<<base<<std::hexfloat;
   for(auto j:joints){
     log<<' '<<j;
     scalar<c::JointPosition>(e,j);
     scalar<c::JointVelocity>(e,j);
     scalar<c::JointVelocityCmd>(e,j);
   }
   auto p=worldPose(base,e);
   auto r=p.Rot();
   log<<' '<<p.X()<<' '<<p.Y()<<' '<<p.Z()<<' '<<r.W()<<' '<<r.X()<<' '<<r.Y()<<' '<<r.Z();
   for(auto v:{Link(base).WorldLinearVelocity(e),Link(base).WorldAngularVelocity(e)})
     for(int k=0;k<3;k++)log<<' '<<(v?(*v)[k]:NAN);
   log<<' '<<now()<<'\n';
   if(std::string(tag)=="post"){
     auto a=e.Component<c::LinearVelocity>(base);
     auto b=e.Component<c::AngularVelocity>(base);
     local<<i.iterations<<' '<<base<<std::hexfloat;
     for(auto v:{Link(base).WorldLinearVelocity(e),Link(base).WorldAngularVelocity(e)})
       for(int k=0;k<3;k++)local<<' '<<(v?r.RotateVectorReverse(*v)[k]:NAN);
     for(int k=0;k<3;k++)local<<' '<<(a?a->Data()[k]:NAN);
     for(int k=0;k<3;k++)local<<' '<<(b?b->Data()[k]:NAN);
     local<<std::endl;
   }
   log.flush();
 }
 void PreUpdate(const UpdateInfo&i,EntityComponentManager&e) override {
   if(!base){
     base=e.EntityByComponents(c::Link(),c::Name("base_link"));
     if(!base)return;
     int k=0;
     for(std::string w:{"LF","RF","LB","RB"})
       joints[k++]=e.EntityByComponents(c::Joint(),c::Name("Wheel_"+w+"_Joint"));
     Link(base).EnableVelocityChecks(e);
     witness=e.EntityByComponents(c::ParentEntity(base),c::Collision(),
       c::Name("base_link_fixed_joint_lump__s3_d3_base_contact_collision_collision"));
     if(witness){
       if(!e.Component<c::WorldLinearVelocity>(witness))e.CreateComponent(witness,c::WorldLinearVelocity());
       if(!e.Component<c::WorldAngularVelocity>(witness))e.CreateComponent(witness,c::WorldAngularVelocity());
       if(!e.Component<c::WorldPose>(witness))e.CreateComponent(witness,c::WorldPose());
     }
   }
   read(i,e,"pre");
 }
 void Update(const UpdateInfo&i,EntityComponentManager&e) override {read(i,e,"update");}
 void PostUpdate(const UpdateInfo&i,const EntityComponentManager&e) override {read(i,e,"post");if(!i.paused&&base)capture(i,e);}
};
GZ_ADD_PLUGIN(Phase,System,ISystemPreUpdate,ISystemUpdate,ISystemPostUpdate)
