#pragma once
#include <functional>
#include <memory>
#include <vector>
#include <string>
#include <array>
#include <condition_variable>
#include <mutex>
#include <atomic>
#include <stdexcept>
#include <cstring>
#include <chrono>
using S=std::string;
inline S test_partition;
inline int fault=0;
inline std::atomic<int> live=0,unsubs=0;
inline std::mutex mu;
inline std::condition_variable cv;
inline bool waiting[256],released[256];
inline void pause_at(int k){
 std::unique_lock l(mu);
 waiting[k]=true;cv.notify_all();
 if(!cv.wait_for(l,std::chrono::seconds(4),[&]{return released[k];})) std::abort();
}
namespace gz::transport{
 struct MessageInfo{
  S Topic()const{pause_at('G');return "/b2/scan";}
  S Type()const{return "gz.msgs.LaserScan";}
  S Partition()const{return "/"+test_partition;}
 };
 struct MessagePublisher{
  S a,b,c,d;
  S PUuid(){return a;} S NUuid(){return b;} S MsgTypeName(){return c;} S Addr(){return d;}
 };
 struct Node{
  std::function<void(const char*,size_t,const MessageInfo&)> cb,saved;
  std::vector<S> SubscribedTopics(){
   return cb||fault==18?std::vector<S>{"/b2/scan"}:std::vector<S>{};
  }
  bool SubscribeRaw(S,decltype(cb) fn,S){
   if(fault==1)return false;
   if(fault==2)throw std::runtime_error("G");
   cb=saved=fn;
   if(fault==16)throw std::runtime_error("G");
   return fault!=17;
  }
  bool Unsubscribe(S){
   ++unsubs;
   if(fault==7||fault==9)return false;
   if(fault==8)throw std::runtime_error("U");
   if(fault==19)return true;
   if(fault==20)pause_at('U');
   cb={};return true;
  }
  bool TopicInfo(S topic,std::vector<MessagePublisher>&p,std::vector<MessagePublisher>&s){
   bool a=topic=="/b2/scan";
   if(a)pause_at('O');
   S ch=a?"scan":"clock",type=a?"gz.msgs.LaserScan":"gz.msgs.Clock";
   p.push_back({"sv","server"+ch,type,"ipc-server"});
   s.push_back({"br","bridge"+ch,type,"ipc-bridge"});
   if(a)s.push_back({"co","collector"+ch,type,"ipc-collector"});
   return true;
  }
 };
}
namespace sensor_msgs::msg{struct LaserScan{};}
namespace rosgraph_msgs::msg{struct Clock{struct{int sec,nanosec;}clock;};}
namespace rclcpp{
 struct SubscriptionBase{
  using SharedPtr=std::shared_ptr<SubscriptionBase>;
  SubscriptionBase(){++live;} ~SubscriptionBase(){--live;}
 };
 struct MessageInfo{
  struct{uint8_t data[16];}publisher_gid;
  uint64_t publication_sequence_number,reception_sequence_number;
  int64_t source_timestamp,received_timestamp;
  const auto& get_rmw_message_info()const{return *this;}
 };
 struct SerializedMessage{
  const uint8_t*buffer;size_t buffer_length;
  const auto& get_rcl_serialized_message()const{pause_at('R');return *this;}
 };
 struct Endpoint{
  bool a;
  S node_namespace(){return "/";} S node_name(){return "dp17_bridge";}
  S topic_type(){return a?"sensor_msgs/msg/LaserScan":"rosgraph_msgs/msg/Clock";}
  auto endpoint_gid(){std::array<uint8_t,16>x;x.fill(a?0x31:0x42);return x;}
 };
 struct SensorDataQoS{};struct ClockQoS{};
 struct Node{
  std::function<void(const SerializedMessage&,const MessageInfo&)> scan;
  std::function<void(const rosgraph_msgs::msg::Clock&,const MessageInfo&)> clock;
  template<class T,class Q,class F>
  SubscriptionBase::SharedPtr create_subscription(S,Q,F f){
   constexpr bool a=std::is_same_v<T,sensor_msgs::msg::LaserScan>;
   if(fault==(a?3:4)||fault==9)throw std::runtime_error("ROS");
   if(fault==(a?5:6))return {};
   if constexpr(a)scan=f;else clock=f;
   return std::make_shared<SubscriptionBase>();
  }
  std::vector<Endpoint> get_publishers_info_by_topic(S s){return {{s=="/scan"}};}
 };
}
