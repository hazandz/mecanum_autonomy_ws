// Biên thật, mỗi tiến trình chỉ giữ một vai trò. Chủ gọi từ entry đã khóa.
#include <gz/sim/Server.hh>
#include <gz/sim/ServerConfig.hh>
#include <gz/transport/Node.hh>
#include <gz/transport/NodeShared.hh>
#include <gz/msgs/laserscan.pb.h>
#include <gz/msgs/clock.pb.h>
#include <ros_gz_bridge/bridge_config.hpp>
#include <ros_gz_bridge/convert_decl.hpp>
#include <sensor_msgs/msg/laser_scan.hpp>
#include <rosgraph_msgs/msg/clock.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sstream>
#include <iomanip>
#include <thread>
#include <algorithm>
#include <atomic>
namespace gt=gz::transport;
namespace rb=ros_gz_bridge;
using Scan=sensor_msgs::msg::LaserScan;
using Clock=rosgraph_msgs::msg::Clock;
using Node=rclcpp::Node;
using Executor=rclcpp::executors::SingleThreadedExecutor;
struct Owner {
 std::unique_ptr<gz::sim::Server> server;
 std::shared_ptr<rclcpp::Context> ctx;
 std::shared_ptr<Node> ros;
 std::unique_ptr<Executor> exec;
 std::thread thread;
 std::unique_ptr<gt::Node> gz;
 std::vector<rclcpp::PublisherBase::SharedPtr> pubs;
 std::string data;
 void init(const char *role, unsigned domain){
  ctx=std::make_shared<rclcpp::Context>();
  rclcpp::InitOptions opts;
  opts.set_domain_id(domain);
  ctx->init(0,nullptr,opts);
  if(ctx->get_domain_id()!=domain)throw std::runtime_error("domain");
  ros=std::make_shared<Node>(role,rclcpp::NodeOptions().context(ctx).use_global_arguments(false)
       .enable_rosout(false).start_parameter_services(false).start_parameter_event_publisher(false));
  rclcpp::ExecutorOptions opt;
  opt.context=ctx;
  exec=std::make_unique<Executor>(opt);
  exec->add_node(ros);
 }
 template<class R,class G> void route(const rb::BridgeConfig &c,const char *from,const char *to){
  if(c.direction!=rb::BridgeDirection::GZ_TO_ROS||c.gz_topic_name!=from||
     c.ros_topic_name!=to||!c.qos_profile||c.is_lazy||!c.frame_id.empty())
    throw std::runtime_error("route");
  auto p=ros->create_publisher<R>(to,c.PublisherQoS());
  pubs.push_back(p);
  std::function<void(const G&)> cb=[p](const G &value){
   R out;
   rb::convert_gz_to_ros(value,out);
   p->publish(out);
  };
  if(!gz->Subscribe<G>(from,cb))throw std::runtime_error("bridge");
 }
 void spin(){
  thread=std::thread([this]{exec->spin();});
 }
};
extern "C" gz::sim::ServerConfig *new_config(){
 try{return new gz::sim::ServerConfig;}catch(...){return nullptr;}
}
static const std::atomic<bool> approved{false};
extern "C" Owner *start_owner(gz::sim::ServerConfig *cfg,const char *yaml,unsigned domain){

 if(!approved.load())return nullptr;
 try{
  std::unique_ptr<gz::sim::ServerConfig> config(cfg);
  auto a=std::make_unique<Owner>();
  a->gz=std::make_unique<gt::Node>();
  if(cfg){
   a->server=std::make_unique<gz::sim::Server>(*cfg);
   if(!a->server->Run(false,0,false))return nullptr;
  }else{
   a->init(yaml?"dp17_bridge":"dp17_collector",domain);
   if(yaml){
    auto routes=rb::readFromYamlFile(yaml);
    if(routes.size()!=2)return nullptr;
    a->route<Clock,gz::msgs::Clock>(routes.at(0),"/clock","/clock");
    a->route<Scan,gz::msgs::LaserScan>(routes.at(1),"/b2/scan","/scan");
   }
   a->spin();
  }
  return a.release();
 }catch(...){return nullptr;}
}
extern "C" gt::Node *gz_node(Owner *a){return a->gz.get();}
extern "C" Node *ros_node(Owner *a){return a->ros.get();}
// Chỉ lấy các endpoint cùng UUID tiến trình, đối chiếu riêng với observer.
extern "C" const char *local_info(Owner *a){
 try{
  std::ostringstream s;
  auto uid=gt::NodeShared::Instance()->pUuid;
  s<<uid<<"\t"<<a->gz->Options().Partition()<<"\t";
  if(a->ctx){
   if(!a->ctx->is_valid()||!a->exec->is_spinning())return "";
   s<<a->ctx->get_domain_id();
  }else if(!a->server->Running())return "";
  s<<"\n";
  for(auto topic:{"/b2/scan","/clock"}){
   std::vector<gt::MessagePublisher> pubs,subs;
   if(!a->gz->TopicInfo(topic,pubs,subs))return "";
   for(auto *v:{&pubs,&subs})for(auto &p:*v)if(p.PUuid()==uid)
    s<<(v==&pubs?"P":"S")<<"\t"<<topic<<"\t"<<uid<<"\t"<<p.NUuid()<<"\t"<<p.MsgTypeName()<<"\t"<<p.Addr()<<"\n";
  }
  for(auto &p:a->pubs){
   s<<"R\t"<<p->get_topic_name()<<"\t"<<a->ros->get_namespace()<<"\t"<<a->ros->get_name()<<"\t";
   auto g=p->get_gid();
   for(auto b:g.data)s<<std::hex<<std::setfill('0')<<std::setw(2)<<unsigned(b);
   s<<"\n";
  }
  if(a->ros && a->pubs.empty()){
   for(auto topic:{"/scan","/clock"}){
    auto subs=a->ros->get_subscriptions_info_by_topic(topic);
    if(subs.empty())return "";
    if(subs.size()!=1)throw std::runtime_error("subscriber");
    const auto &p=subs.front();
    s<<"D\t"<<topic<<"\t"<<p.node_namespace()<<"\t"<<p.node_name()<<"\t"<<p.topic_type()<<"\t";
    for(auto b:p.endpoint_gid())s<<std::hex<<std::setfill('0')<<std::setw(2)<<unsigned(b);
    s<<"\n";
   }
  }
  a->data=s.str();
  return a->data.c_str();
 }catch(...){return nullptr;}
}
extern "C" bool end_owner(Owner *a){
 try{
  if(a->server){
   if(!a->server->Running())return false;
   a->server->Stop();
   a->server.reset();
  }
  if(a->exec){
   for(auto &t:a->gz->SubscribedTopics())if(!a->gz->Unsubscribe(t))return false;
   a->exec->cancel();
   a->thread.join();
   a->exec->remove_node(a->ros);
   a->pubs.clear();
   a->gz.reset();
   a->exec.reset();
   a->ros.reset();
   if(!a->ctx->shutdown("DP17"))return false;
  }
  delete a;
  return true;
 }catch(...){return false;}
}

// Tiến trình riêng, chỉ truy vấn graph. Không đăng ký nhận scan hay clock.
extern "C" Owner *start_observer(unsigned domain){
 if(!approved.load())return nullptr;
 try{
  auto a=std::make_unique<Owner>();
  a->gz=std::make_unique<gt::Node>();
  a->init("dp23_observer",domain);
  std::vector<std::string> topics;
  a->gz->TopicList(topics);
  a->spin();
  return a.release();
 }catch(...){return nullptr;}
}
extern "C" const char *passive_info(Owner *a){
 try{
  if(!a || !a->ctx->is_valid() || !a->exec->is_spinning())return nullptr;
  std::ostringstream s;
  s<<a->gz->Options().Partition()<<"\t"<<a->ctx->get_domain_id()<<"\n";
  // Không tự bỏ qua nguồn G ngoài tập đo. Cần provenance riêng nếu có thêm topic.
  std::vector<std::string> discovered;
  a->gz->TopicList(discovered);
  for(const auto &t:discovered)
   if(t!="/clock" && t!="/b2/scan")return nullptr;
  // Mọi topic ngoài cặp được duyệt cần căn cứ riêng. Không bỏ qua namespace lạ.
  for(const auto &entry:a->ros->get_topic_names_and_types())
   if(entry.first!="/scan" && entry.first!="/clock")return nullptr;
  for(auto &n:a->ros->get_node_names())s<<"N\t"<<n<<"\n";
  for(auto topic:{"/b2/scan","/clock"}){
   std::vector<gt::MessagePublisher> pubs,subs;
   if(!a->gz->TopicInfo(topic,pubs,subs))return nullptr;
   for(auto *v:{&pubs,&subs})for(auto &p:*v)
    s<<(v==&pubs?"P":"S")<<"\t"<<topic<<"\t"<<p.PUuid()<<"\t"<<p.NUuid()<<"\t"<<p.MsgTypeName()<<"\t"<<p.Addr()<<"\n";
  }
  for(auto topic:{"/scan","/clock"}){
   auto pubs=a->ros->get_publishers_info_by_topic(topic);
   auto subs=a->ros->get_subscriptions_info_by_topic(topic);
   for(auto *v:{&pubs,&subs})for(auto &p:*v){
    s<<(v==&pubs?"R":"D")<<"\t"<<topic<<"\t"<<p.node_namespace()<<"\t"<<p.node_name()<<"\t"<<p.topic_type()<<"\t";
    for(auto b:p.endpoint_gid())s<<std::hex<<std::setfill('0')<<std::setw(2)<<unsigned(b);
    s<<"\n";
   }
  }
  a->data=s.str();
  return a->data.c_str();
 }catch(...){return nullptr;}
}
