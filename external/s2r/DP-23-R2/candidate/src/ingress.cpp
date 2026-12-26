#include <gz/transport/Node.hh>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/laser_scan.hpp>
#include <rosgraph_msgs/msg/clock.hpp>
#include <sstream>
#include <iomanip>
#include <chrono>
#include <condition_variable>
#include <memory>
#include <algorithm>
#include <mutex>
namespace gt=gz::transport;
using Rx=void(*)(char,int64_t,const void*,size_t,const char*);
static auto now_ns(){
 return std::chrono::duration_cast<std::chrono::nanoseconds>(
   std::chrono::steady_clock::now().time_since_epoch()).count();
}
static std::string hex(const uint8_t *p,size_t n){
 std::ostringstream o;
 for(size_t i=0;i<n;i++) o<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(p[i]);
 return o.str();
}
static auto gid(const rclcpp::MessageInfo &info){
 const auto &m=info.get_rmw_message_info();
 const auto &g=m.publisher_gid;
 return hex(g.data,sizeof g.data)+"\t"+std::to_string(m.publication_sequence_number)+
   "\t"+std::to_string(m.reception_sequence_number)+"\t"+std::to_string(m.source_timestamp)+
   "\t"+std::to_string(m.received_timestamp);
}
// Lấy số thứ tự và mốc nhận trong cùng đoạn khóa ngắn, trước sao chép
// hoặc đọc graph. Chỉ tuần tự hóa giao vào Capture, không giữ khóa khi gọi Python.
struct Gate {
 std::mutex lock;
 std::condition_variable changed;
 uint64_t issued=0,next=0;
 bool closed=false,failed=false;
 void stop(bool error=false){
  std::lock_guard l(lock);
  closed=true;
  failed|=error;
  changed.notify_all();
 }
};
struct Turn {
 std::shared_ptr<Gate> gate;
 uint64_t id=0;
 int64_t t=0,end;
 bool admitted=false;
 explicit Turn(std::shared_ptr<Gate> g,int64_t limit=0):gate(std::move(g)),end(limit){
  std::lock_guard l(gate->lock);
  if(gate->closed)return;
  id=gate->issued++;
  t=now_ns();
  admitted=true;
 }
 Turn(const Turn&)=delete;
 bool wait(){
  std::unique_lock l(gate->lock);
  auto ready=[&]{return gate->failed || id==gate->next;};
  if(end>0){
   auto deadline=std::chrono::steady_clock::time_point(std::chrono::nanoseconds(end));
   if(!gate->changed.wait_until(l,deadline,ready) || now_ns()>=end){
    // Mọi lượt còn lại chỉ trả quyền giữ callback, không được giao vượt lượt.
    gate->failed=gate->closed=true;
    gate->changed.notify_all();
   }
  }else gate->changed.wait(l,ready);
  return !gate->failed;
 }
 ~Turn(){
  if(!admitted)return;
  wait();
  std::lock_guard l(gate->lock);
  ++gate->next;
  gate->changed.notify_all();
 }
};
struct Ingress {
 gt::Node &g;
 rclcpp::Node &r;
 rclcpp::SubscriptionBase::SharedPtr scan,clock;
 Rx rx;
 std::shared_ptr<Gate> gate=std::make_shared<Gate>();
 bool attempted=false,subscribed=false,closing=false;
 bool listed(){
  auto topics=g.SubscribedTopics();
  return std::find(topics.begin(),topics.end(),"/b2/scan")!=topics.end();
 }
 void start(){
  if(listed())throw std::runtime_error("occupied");
  attempted=true;
  if(!g.SubscribeRaw("/b2/scan",[send=rx,q=gate](const char *data,size_t n,const gt::MessageInfo &i){
   Turn turn(q);
   if(!turn.admitted)return;
   try{
    std::string bytes(data,n);
    auto meta=i.Topic()+"\t"+i.Type()+"\t"+i.Partition();
    if(turn.wait())send('G',turn.t,bytes.data(),bytes.size(),meta.c_str());
   }catch(...){q->stop(true);}
  },"gz.msgs.LaserScan")) throw std::runtime_error("subscribe");
  subscribed=true;
  scan=r.create_subscription<sensor_msgs::msg::LaserScan>("/scan",rclcpp::SensorDataQoS(),
   [send=rx,q=gate](const rclcpp::SerializedMessage &msg,const rclcpp::MessageInfo &info){
    Turn turn(q);
    if(!turn.admitted)return;
    try{
     auto &m=msg.get_rcl_serialized_message();
     std::string bytes(reinterpret_cast<const char*>(m.buffer),m.buffer_length);
     if(turn.wait())send('R',turn.t,bytes.data(),bytes.size(),gid(info).c_str());
    }catch(...){q->stop(true);}
   });
  if(!scan)throw std::runtime_error("scan");
  clock=r.create_subscription<rosgraph_msgs::msg::Clock>("/clock",rclcpp::ClockQoS(),
   [send=rx,q=gate](const rosgraph_msgs::msg::Clock &c,const rclcpp::MessageInfo &info){
    Turn turn(q);
    if(!turn.admitted)return;
    try{
     auto stamp=std::to_string(c.clock.sec)+"\t"+std::to_string(c.clock.nanosec);
     if(turn.wait())send('C',turn.t,stamp.data(),stamp.size(),gid(info).c_str());
    }catch(...){q->stop(true);}
   });
  if(!clock)throw std::runtime_error("clock");
 }
 void observe(int64_t end){
  Turn turn(gate,end);
  if(!turn.admitted)throw std::runtime_error("closed");
  std::ostringstream o;
  for(auto topic:{"/b2/scan","/clock"}){
   std::vector<gt::MessagePublisher> pubs,subs;
   if(!g.TopicInfo(topic,pubs,subs)) throw std::runtime_error("topic");
   for(auto *v:{&pubs,&subs})for(auto &p:*v)
    o<<(v==&pubs?"P":"S")<<"\t"<<topic<<"\t"<<p.PUuid()<<"\t"<<p.NUuid()<<"\t"<<p.MsgTypeName()<<"\t"<<p.Addr()<<"\n";
  }
  for(auto topic:{"/scan","/clock"}){
   for(auto &p:r.get_publishers_info_by_topic(topic)){
    auto id=p.endpoint_gid();
    o<<"R\t"<<topic<<"\t"<<p.node_namespace()<<"\t"<<p.node_name()<<"\t"<<p.topic_type()<<"\t"<<hex(id.data(),id.size())<<"\n";
   }
  }
  auto data=o.str();
  if(!turn.wait())throw std::runtime_error("graph");
  rx('O',turn.t,data.data(),data.size(),"");
 }
};
// Ngữ cảnh, executor và quyền khởi tạo thuộc biên bên ngoài chưa cấp phép.
// Chủ sở hữu duy nhất luôn nhận slot trước bước có thể đăng ký.
// Khi lỗi, chặn nhận ngay. Chủ gọi detach cả trên nhánh false để thu hồi
// có giới hạn chờ ngoài luồng middleware, kể cả khi Unsubscribe bị treo.
extern "C" bool attach(gt::Node *g,rclcpp::Node *r,Rx rx,Ingress **slot){
 if(!slot||*slot||!g||!r||!rx)return false;
 try{
  *slot=new Ingress{*g,*r,{},{},rx};
  (*slot)->start();
  return true;
 }catch(...){
  if(*slot)(*slot)->gate->stop();
  return false;
 }
}
extern "C" bool inspect_graph(Ingress *a,int64_t end){
 if(!a)return false;
 try{a->observe(end);return true;}catch(...){return false;}
}
// P và poll cũng đi qua cùng thứ tự. Chủ giữ slot khi cấp lượt.
extern "C" Turn *reserve_turn(Ingress *a,int64_t end){
 try{
  if(!a)return nullptr;
  auto turn=std::make_unique<Turn>(a->gate,end);
  return turn->admitted?turn.release():nullptr;
 }catch(...){return nullptr;}
}
extern "C" int64_t wait_turn(Turn *turn){
 return turn->wait()?turn->t:-1;
}
extern "C" void end_turn(Turn *turn){delete turn;}
// Chỉ đọc bộ đếm khi chủ còn giữ slot, trước delete.
extern "C" bool gate_counts(Ingress *a,uint64_t *out){
 if(!a || !out)return false;
 std::lock_guard l(a->gate->lock);
 out[0]=a->gate->issued;
 out[1]=a->gate->next;
 return true;
}
extern "C" bool detach_until(Ingress **slot,int64_t end,uint64_t *held){
 if(!slot)return false;
 auto a=*slot;
 if(!a)return true;
 if(a->closing)return false;
 a->closing=true;
 auto q=a->gate;
 q->stop();
 a->clock.reset();
 a->scan.reset();
 bool ok=true;
 try{
  if(a->attempted && (a->subscribed||a->listed()))
   ok=a->g.Unsubscribe("/b2/scan") && !a->listed();
 }catch(...){ok=false;}
 std::unique_lock l(q->lock);
 auto drained=[&]{return q->next==q->issued;};
 if(end>0){
  auto deadline=std::chrono::steady_clock::time_point(std::chrono::nanoseconds(end));
  if(!q->changed.wait_until(l,deadline,drained)){
   if(held)*held=q->issued-q->next;
   return false;
  }
 }else q->changed.wait(l,drained);
 if(!ok||q->failed)return false;
 delete a;
 *slot=nullptr;
 return true;
}
extern "C" bool detach(Ingress **slot){return detach_until(slot,0,nullptr);}
