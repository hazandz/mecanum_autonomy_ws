#pragma once
#include <gz/msgs/laserscan.pb.h>
#include <sensor_msgs/msg/laser_scan.hpp>
#include <sensor_msgs/msg/detail/laser_scan__rosidl_typesupport_fastrtps_cpp.hpp>
#include <fastcdr/Cdr.h>
#include <nlohmann/json.hpp>
#include <openssl/sha.h>
#include <mutex>
#include <semaphore>
#include <memory>
#include <chrono>
#include <atomic>
#include <bit>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <iostream>
using J=nlohmann::json;
using S=std::string;
using G=gz::msgs::LaserScan;
using R=sensor_msgs::msg::LaserScan;
namespace serializer=sensor_msgs::msg::typesupport_fastrtps_cpp;
using namespace eprosima::fastcdr;
inline void check(bool ok){if(!ok) throw std::runtime_error("Dữ liệu hoặc thao tác ghi không hợp lệ");}
inline S hexstr(const unsigned char *p,size_t n){
 S s; for(size_t i=0;i<n;i++){s+="0123456789abcdef"[p[i]>>4];s+="0123456789abcdef"[p[i]&15];}return s;
}
inline S hash256(const S &s){
 unsigned char h[32]; SHA256((const unsigned char*)s.data(),s.size(),h);return hexstr(h,32);
}
template<class T> S bits(T x){
 unsigned char b[sizeof(T)];std::memcpy(b,&x,sizeof x);
 if constexpr(std::endian::native==std::endian::little) std::reverse(b,b+sizeof x);
 return hexstr(b,sizeof x);
}
inline S encode(const R &r){
 FastBuffer b; Cdr c(b,Cdr::LITTLE_ENDIANNESS,CdrVersion::XCDRv1);
 c.serialize_encapsulation();check(serializer::cdr_serialize(r,c));
 return S(b.getBuffer(),c.get_serialized_data_length());
}
inline R decode(S raw){
 FastBuffer b(raw.data(),raw.size()); Cdr c(b,Cdr::DEFAULT_ENDIAN,CdrVersion::XCDRv1);
 c.read_encapsulation();R r;check(serializer::cdr_deserialize(c,r));
 check(c.get_serialized_data_length()==raw.size());return r;
}
inline long long steady(){return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}
template<class A> void arraybits(J &j,const S &key,const A &a){
 auto &v=j[key];v=J::array();for(auto x:a)v.push_back(bits(x));
}
#include <condition_variable>
#include <thread>
#include <deque>
#include <regex>
#include <sys/statvfs.h>
#include <filesystem>
#include <fstream>
#include <functional>
namespace fs=std::filesystem;
using Clock=std::chrono::steady_clock;
using namespace std::chrono_literals;
inline void require(bool ok,const S &why){if(!ok)throw std::runtime_error(why);}
inline void binding(const J &ctx,const J &env,bool live=false){
 S sid=ctx.at("session"),domain=ctx.at("domain");
 require(std::regex_match(sid,std::regex("[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}")),"session");
 require(std::regex_match(domain,std::regex("[1-9][0-9]{0,2}"))&&std::stoi(domain)<=232,"domain");
 S part="mecanum_b2_"+std::regex_replace(sid,std::regex("-"),"");
 require(ctx.at("partition")==part&&env.at("ROS_DOMAIN_ID")==domain&&env.at("GZ_PARTITION")==part
         &&env.at("S2R_SESSION")==sid&&env.at("S2R_DOMAIN")==domain,"env");
 require(ctx.at("source")== (live?"LIVE":"SYNTHETIC")&&ctx.at("scenario")=="B2_GOAL_SETTLE_V1"
         &&ctx.at("world")=="b2_training_arena"&&ctx.at("model")=="mecanum_b2","scene");
 require(ctx.at("generation").is_number_integer()&&ctx.at("generation")>0
         &&ctx.at("epoch").is_number_integer()&&ctx.at("epoch")>=0,"lifecycle");
 for(auto k:{"config","manifest","world_hash","model_hash","bridge_hash","bound_hash","scenario_hash"})
  require(std::regex_match(ctx.at(k).get<S>(),std::regex("[a-f0-9]{64}")),"hash");
}
struct Budget{
 Clock::time_point deadline;
 void test(const S &phase)const{require(Clock::now()<deadline,"timeout "+phase);}
};
struct Handle{
 int fd=-1;
 Handle()=default;
 Handle(const Handle&)=delete;
 ~Handle(){if(fd>=0)::close(fd);}
 int finish(){int n=fd;fd=-1;return ::close(n);}
};
inline constexpr auto EVIDENCE_ROOT="/__S2R_A__/DP-10-R1/evidence/" VERSION;
struct Target{
 Handle dir;
 std::binary_semaphore writer_blocked{0};
 Budget budget;
 S fault;
 static constexpr uint64_t bytes=32*1024*1024,inodes=1200;
 uint64_t left=bytes,nodes=inodes;
 Target(fs::path root,const J &ctx,Budget b,uint64_t quota,uint64_t iq,S inject):
        budget(b),fault(inject){
  budget.test("startup");
  require(root.is_absolute()&&root==root.lexically_normal()&&
          (fault=="scans" ? root==fs::path("/__S2R_SCRATCH__")/ctx.at("session").get<S>() : root==EVIDENCE_ROOT),"path");
  dir.fd=open("/",O_DIRECTORY|O_NOFOLLOW|O_RDONLY);
  int depth=0;
  for(const auto &component:root.relative_path()){
   require(component!=".."&&component!="."&&!component.empty(),"component");
   Handle child;
   child.fd=openat(dir.fd,component.c_str(),O_DIRECTORY|O_NOFOLLOW|O_RDONLY);
   struct stat st{};
   ++depth;
   require(fault!="permission"&&child.fd>=0&&!fstat(child.fd,&st)&&st.st_uid==(depth==1?0:getuid())&&
           !(st.st_mode&0022)&&(depth<3||(st.st_mode&07777)==0700),"permission");
   require(dir.finish()==0,"close parent");
   dir.fd=child.fd;child.fd=-1;
  }
  S label=fault=="duplicate"?"positive":fault;
  require(std::regex_match(label,std::regex("[a-z]+")),"case");
  if(fault!="duplicate")require(!mkdirat(dir.fd,label.c_str(),0700),"case exclusive");
  Handle scenario;
  scenario.fd=openat(dir.fd,label.c_str(),O_DIRECTORY|O_NOFOLLOW|O_RDONLY);
  struct stat mode{};
  require(scenario.fd>=0&&!fstat(scenario.fd,&mode)&&mode.st_uid==getuid()&&
          (mode.st_mode&07777)==0700,"case permission");
  require(!fsync(dir.fd)&&!dir.finish(),"case parent");
  dir.fd=scenario.fd;scenario.fd=-1;
  struct statvfs space{};
  require(!fstatvfs(dir.fd,&space)&&space.f_frsize>0,"statvfs");
  require(quota>=bytes&&iq>=inodes+1,"quota");
  require(space.f_bavail>=bytes/space.f_frsize+inodes+2&&fault!="space","space");
  require(space.f_favail>inodes&&fault!="inode","inode");
  S id=ctx.at("session");
  require(std::regex_match(id,std::regex("[a-f0-9-]{36}")),"path session");
  require(!mkdirat(dir.fd,id.c_str(),0700),"exclusive");
  Handle child;
  child.fd=openat(dir.fd,id.c_str(),O_DIRECTORY|O_NOFOLLOW|O_RDONLY);
  struct stat st{};
  require(child.fd>=0&&!fstat(child.fd,&st)&&st.st_uid==getuid()&&(st.st_mode&07777)==0700,"session dir");
  require(!fsync(dir.fd)&&!dir.finish(),"parent");
  dir.fd=child.fd;child.fd=-1;
 }
 void verify_dir()const{
  struct stat st{};
  require(dir.fd>=0 && !fstat(dir.fd,&st) && st.st_uid==getuid() &&
          st.st_nlink>=2 && (st.st_mode&07777)==0700,"destination");
 }
 void save(const S &name,const S &data){
  verify_dir();
  budget.test("write");
  auto begin=Clock::now();
  require(nodes&&left>=data.size()&&name.find('/')==S::npos,"quota");
  --nodes;left-=data.size();
  Handle out;
  out.fd=openat(dir.fd,name.c_str(),O_CREAT|O_EXCL|O_NOFOLLOW|O_WRONLY,0600);
  require(out.fd>=0,"open");
  if(fault=="writer"){
   std::cout<<"BLOCK writer "<<steady()<<std::endl;
   writer_blocked.release();
   for(;;)std::this_thread::sleep_for(10ms);
  }
  auto n=fault=="write"?-1:write(out.fd,data.data(),data.size()-(fault=="short"));
  int sync_rc=fsync(out.fd);
  int close_rc=out.finish();
  require(n>=0,"write");
  require(size_t(n)==data.size(),"short");
  require(sync_rc==0&&fault!="fsync","fsync");
  require(close_rc==0&&fault!="close","close");
  if(fault=="slow")begin-=3s;
  require(Clock::now()-begin<2s,"slow");
  budget.test("write");
 }
 void flush(){
  int rc=fsync(dir.fd);
  int cr=dir.finish();
  require(!rc&&fault!="flush","flush");
  require(!cr&&fault!="dirclose","dirclose");
  budget.test("flush");
 }
};
struct Event{
 bool ros;
 S raw,topic,type,publisher,partition;
 long long receive;
 uint64_t publication;
 long long rmw_received=0,rmw_source=0;
 uint64_t reception=0;
};
// Chỉ được sử dụng trong tiến trình thử cô lập. Không hủy vùng nhớ còn người dùng.
struct CaptureState{
 std::function<bool()> healthy;
 bool opened=false;
 size_t accepted=0;
 long long begin=0;
 std::function<void()> writer_hook;
 void open(){
  std::lock_guard lock(mu);
  budget.test("readiness");
  target.verify_dir();
  require(!opened&&!closed&&error.empty()&&healthy(),"preflight");
  budget.test("open");
  begin=steady();
  opened=true;
 }
 void invalidate(){
  std::lock_guard lock(mu);
  fail("identity changed");
 }
 J context;
 Target &target;
 Budget budget;
 size_t limit;
 std::mutex mu;
 std::condition_variable wake;
 std::deque<Event> queue;
 bool closed=false,drained=false;
 size_t active=0;
 S error;
 int order=0,seq[2]={};
 std::thread writer;
 CaptureState(J j,Target &t,std::function<bool()> valid,size_t capacity=220):healthy(valid),context(j),target(t),budget(t.budget),limit(capacity){
  require(limit>0&&limit<=220,"capacity");
  writer=std::thread([this]{run();});
 }
 void stop() noexcept {
  {
   std::unique_lock lock(mu);
   closed=true;wake.notify_all();
   // Không giải phóng đối tượng khi hàm sao chép đang giữ tham chiếu.
   if(!wake.wait_until(lock,budget.deadline,[&]{return active==0 && drained;})){
    // Hủy toàn bộ tiến trình thử, không detach, không công bố kết quả thành công.
    std::cout<<"FORCE "<<target.fault<<" "<<steady()<<" "<<active<<" "<<drained<<std::endl;
    std::_Exit(active?81:82);
   }
  }
  wake.notify_all();
  if(writer.joinable())writer.join();
 }
 void fail(const S &why){
  if(error.empty())error=why;
  closed=true;wake.notify_all();
 }
 // Bộ đệm mượn chỉ tồn tại bên trong hàm tạo Event.
 template<class Copy> void submit(Copy copy,long long arrival=steady())noexcept{
  std::unique_lock lock(mu);
  if(!opened||arrival<begin){fail("early callback");return;}
  if(closed){fail("late callback");return;}
  if(!healthy()){fail("identity changed");return;}
  if(active>=limit){fail("callback capacity");return;}
  ++active;
  lock.unlock();
  try{
   Event item=copy();
   require(item.raw.size()<=32768&&item.publisher.size()<=64&&
           item.topic.size()<=128&&item.type.size()<=128&&item.partition.size()<=128,"size");
   lock.lock();
   if(Clock::now()>=budget.deadline-50ms)fail("timeout capture");
   else if(!healthy())fail("identity changed");
   else if(queue.size()>=limit)fail("overflow");
   else if(error.empty()){queue.push_back(std::move(item));++accepted;}
  }catch(...){
   if(!lock.owns_lock())lock.lock();
   fail("copy");
  }
  --active;wake.notify_all();
 }
 void run(){
  std::unique_lock lock(mu);
  try{
   for(;;){
    if(!wake.wait_until(lock,budget.deadline,[&]{return !queue.empty()||(closed&&!active)||!error.empty();}))
     fail(active?"callback pending":"timeout drain");
    if(!error.empty()||queue.empty())break;
    Event item=std::move(queue.front());queue.pop_front();
    lock.unlock();
    if(writer_hook)writer_hook();
    persist(item);
    lock.lock();
   }
  }catch(const std::exception &e){
   if(!lock.owns_lock())lock.lock();
   fail(e.what());
  }catch(...){
   if(!lock.owns_lock())lock.lock();
   fail("writer");
  }
  drained=true;wake.notify_all();
 }
 std::vector<long long> stamps[2];
 long long last_rx[2]={};
 long long anchor=0;
 uint64_t last_pub=0;
 J inventory=J::object();
 void match(int side,long long stamp,long long rx,uint64_t pub){
  auto &a=stamps[side],&other=stamps[1-side];
  require(rx>=begin&&rx>=last_rx[side]&&stamp>0,"thứ tự nhận");
  if(a.empty()&&anchor)require(stamp-anchor==100000000,"mất mẫu sau mở");
  if(!a.empty())require(stamp-a.back()==100000000,"sai nhịp danh định hoặc mất mẫu");
  if(other.size()>a.size())require(other[a.size()]==stamp,"lệch stamp");
  if(side&&last_pub&&pub&&pub!=UINT64_MAX&&last_pub!=UINT64_MAX)require(pub==last_pub+1,"mất sequence ROS");
  if(side)last_pub=pub;
  last_rx[side]=rx;
  a.push_back(stamp);
 }
 // Chỉ gọi sau khi nguồn đã ngừng cấp callback mới.
 void finish(bool quiescent,J trace=J()){
  std::unique_lock lock(mu);
  closed=true;wake.notify_all();
  if(!quiescent)fail("unconfirmed stop");
  if(!wake.wait_until(lock,budget.deadline,[&]{return !active&&drained;}))
   fail(active?"callback pending":"timeout drain");
  require(error.empty(),error);
  require(healthy(),"identity changed");
  require(queue.empty()&&seq[0]==110&&seq[1]==110,"coverage");
  lock.unlock();
  writer.join();
  budget.test("drain");
  if(target.fault=="scans"){
   require(stamps[0]==stamps[1]&&stamps[0].size()==110,"ghép cặp");
   trace.update(J{{"files",inventory},{"stamps",stamps[0]},{"session_binding",context},
     {"warmup",10},{"main",100},{"window_open_ns",begin},{"anchor_stamp_ns",anchor},{"classification","DIAGNOSTIC_ONLY"},
     {"publisher_G","UNVERIFIED"},{"emission_schedule_G",nullptr},{"complete",false}});
   target.save("manifest.json",trace.dump());
   target.save("manifest.sha256",hash256(trace.dump()));
  }else if(!trace.is_null())target.save("trace.json",trace.dump());
  target.flush();
  lock.lock();
  require(error.empty()&&active==0&&healthy(),"late callback");
 }
 void persist(const Event &e){
  const auto &[ros,raw,topic,type,publisher,partition,receive,publication,received,source,reception]=e;
  if(target.fault=="midway"&&order==8)throw std::runtime_error("midway");
  int k=seq[ros]++;require(k<110,"extra");
  S key=(ros?"R":"G")+std::to_string(k);
  J j=context;
   if(target.fault=="scans"){
    j["rmw_reception_sequence"]=reception;
    j["phase"]=k<10?"warmup":"main";
    j["sequence_origin"]="writer_index";
    if(!ros)j["emission_sequence_verified"]=false;
    else{
     j["publication_available"]=publication!=UINT64_MAX;
     j["reception_available"]=reception!=UINT64_MAX;
    }
   }
  j.update(J{{"publication",publication},{"rmw_received",received},{"rmw_source",source}});
  auto save=[&](const S &name,const S &data){target.save(name,data);if(target.fault=="scans")inventory[name]=hash256(data);};
   j.update(J{{"key",key},{"order",order++},{"sequence",k},{"receive_ns",receive},{"payload_sha256",hash256(raw)},{"length",raw.size()},
    {"topic",topic},{"type",type},{"publisher",publisher},{"partition_seen",partition},{"format",ros?"CDR":"protobuf"},{"raw",true}});
   save(key+".raw",raw);
   save(key+".receipt",j.dump());
   S rep;long long sec,ns;
   if(ros){
    R r=decode(raw);sec=r.header.stamp.sec;ns=r.header.stamp.nanosec;j["frame"]=r.header.frame_id;
    j["angles"]=J::array({bits(r.angle_min),bits(r.angle_max),bits(r.angle_increment)});
    j["bounds"]=J::array({bits(r.range_min),bits(r.range_max)});
    j["times"]=J::array({bits(r.time_increment),bits(r.scan_time)});
    arraybits(j,"ranges",r.ranges);arraybits(j,"intensities",r.intensities);rep=encode(r);
   }else{
    G g;check(g.ParseFromString(raw)&&g.has_header()&&g.header().has_stamp());
    sec=g.header().stamp().sec();ns=g.header().stamp().nsec();j["frame"]=g.frame();
    j["header_data"]=J::array();
    for(auto &m:g.header().data())for(auto &v:m.value())j["header_data"].push_back({m.key(),v});
    j["angles"]=J::array({bits(g.angle_min()),bits(g.angle_max()),bits(g.angle_step())});
    j["bounds"]=J::array({bits(g.range_min()),bits(g.range_max())});
    j["vertical"]=J::array({bits(g.vertical_angle_min()),bits(g.vertical_angle_max()),bits(g.vertical_angle_step())});
    j["count"]=g.count();j["vertical_count"]=g.vertical_count();
    arraybits(j,"ranges",g.ranges());arraybits(j,"intensities",g.intensities());check(g.SerializeToString(&rep));
   }
   check(sec>=0&&sec<=INT32_MAX&&ns>=0&&ns<1000000000);
   if(!ros)require(j.at("count")==500&&j.at("vertical_count")==1,"frame/count");
   require(j.at("frame")=="lidar_frame" && j.at("ranges").size()==500,"frame/count");
   if(target.fault=="scans")match(ros,sec*1000000000LL+ns,receive,publication);
   else require(sec*1000000000LL+ns==1000000000LL+k*100000000LL,"stamp");
   j["stamp_ns"]=sec*1000000000LL+ns;j["N"]=j["ranges"].size();
   j["reserialized_sha256"]=hash256(rep);j["byte_equal"]=(rep==raw);
   save(key+".reserialized",rep);S row=j.dump();save(key+".json",row);save(key+".sha256",hash256(row));
 }
};
struct Capture {
 std::shared_ptr<CaptureState> state;
 Capture(J ctx,Target &target,std::function<bool()> valid,size_t limit):
   state(std::make_shared<CaptureState>(ctx,target,valid,limit)){}
 Capture(const Capture&)=delete;
 ~Capture(){state->stop();}
};
inline S own(const void *data,size_t size){
 require(data&&size&&size<=32768,"buffer");
 return S(static_cast<const char*>(data),size);
}

// Hai biên dùng chung với mock. Chỉ sao chép dữ liệu trong lifetime callback.
inline Event from_ros(const void *p,size_t n,size_t capacity,const unsigned char *gid,
                      size_t gid_size,long long time,uint64_t seq,long long received,long long source){
 require(n<=capacity&&gid&&gid_size==16,"CDR/GID");
 return {true,own(p,n),"/scan","sensor_msgs/msg/LaserScan",hexstr(gid,gid_size),"",time,
         seq,received,source};
}
inline Event from_gz(const char *p,size_t n,const S &topic,const S &type,const S &partition,
                     long long time){
 require(topic.size()<=128&&type.size()<=128&&partition.size()<=128,"size");
 return {false,own(p,n),topic,type,"UNVERIFIED",partition,time,0};
}
