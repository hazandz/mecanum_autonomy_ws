#include "adapters.hpp"
#include "isolation.hpp"
#include <numbers>
#include <latch>
struct Sample{S g,r;};
Sample sample(int k){
  G g;R r;long long t=1000000000LL+100000000LL*k;
  auto *s=g.mutable_header()->mutable_stamp();
  s->set_sec(r.header.stamp.sec=t/1000000000);s->set_nsec(r.header.stamp.nanosec=t%1000000000);
  g.set_frame(r.header.frame_id="lidar_frame");g.set_count(500);g.set_vertical_count(1);
  double pi=std::numbers::pi,step=2*pi/(k%3?500:499),first=-pi+(k%3==2?step/2:0);
  g.set_angle_min(first);g.set_angle_max(pi);g.set_angle_step(step);g.set_range_min(.1);g.set_range_max(8);
  r.angle_min=first;r.angle_max=pi;r.angle_increment=step;r.range_min=.1;r.range_max=8;
  r.time_increment=0;r.scan_time=.1;
  for(int i=0;i<500;i++){
   double x=.25+((i*137+k*179)%7500)/1000.;
   double special[]={0.,-0.,NAN,-INFINITY,INFINITY,.05,.1,8.,8.01,-1.,.099999999,8.0000001,.2};
   if((i+17*k)%500<13)x=special[(i+17*k)%500];
   if(k==1)x=INFINITY;
   if(k==2&&i<9)x=0;
   g.add_ranges(x);r.ranges.push_back(float(x));
   if(k){double y=(k*503+i)/13.;g.add_intensities(y);r.intensities.push_back(float(y));}
  }
 return {g.SerializeAsString(),encode(r)};
}
template<class F>void reject(S name,F f,S expected=""){
 try{f();}
 catch(const std::exception &e){
  require(S(e.what()).find(expected)!=S::npos,name+" sai lý do "+e.what());
  std::cout<<"PASS "<<name<<" -> "<<e.what()<<"\n";
  return;
 }
 throw std::runtime_error("Không bác "+name);
}
[[noreturn]] void stuck(){
 for(;;)std::this_thread::sleep_for(10ms);
}
void deliver(CaptureState &sink,bool ros,int k,S &raw,const S &mode){
 if(ros){
  Route route{"/scan","sensor_msgs/msg/LaserScan",S(32,'a')};
  if(mode=="rtype")route.type="other";
  if(mode=="rtopic")route.topic="/other";
  if(mode=="rframe"){auto msg=decode(raw);msg.header.frame_id="other";raw=encode(msg);}
  if(mode=="cdr")raw.resize(25);
  rclcpp::SerializedMessage msg(raw.size());
  auto &b=msg.get_rcl_serialized_message();
  memcpy(b.buffer,raw.data(),raw.size());b.buffer_length=raw.size();
  if(mode=="capacity")b.buffer_length=b.buffer_capacity+1;
  rmw_message_info_t meta{};
  std::fill_n(meta.publisher_gid.data,sizeof(meta.publisher_gid.data),
               mode=="zero"?0:mode=="gid"?0xbb:0xaa);
  meta.publication_sequence_number=k+1;
  meta.source_timestamp=1000000000LL+100000000LL*k;
  meta.received_timestamp=meta.source_timestamp+(mode=="time"?-1:321);
  rclcpp::MessageInfo info(meta);
  ros_callback(sink,msg,info,route);
  memset(b.buffer,0,b.buffer_capacity);
  info.get_rmw_message_info()={};
 }else{
  if(mode=="protobuf")raw.resize(25);
  if(mode=="gframe"){G g;check(g.ParseFromString(raw));g.set_frame("other");raw=g.SerializeAsString();}
  gz::transport::MessageInfo info;
  info.SetTopic(mode=="gtopic"?"/other":"/b2/scan");
  info.SetType(mode=="gtype"?"other":"gz.msgs.LaserScan");
  info.SetPartition(mode=="partition"?S("other"):sink.context.at("partition").get<S>());
  gz_callback(sink,mode=="copy"?nullptr:raw.data(),mode=="oversize"?32769:raw.size(),info);
  info.SetType("changed");
 }
 raw.assign(raw.size(),'x');
}
// Mỗi ca chạy trong tiến trình con của isolated, với cùng hạn tuyệt đối.
void check_stop(const S &name,Budget work){
 using Stop=Owned::Stop;
 std::atomic<int> calls{0};
 std::binary_semaphore entered{0},resume{0};
 Budget b=work;
 if(name=="expired"||name=="destructor")b.deadline=Clock::now();
 if(name=="expiring")b.deadline=std::min(work.deadline,Clock::now()+50ms);
 std::cout<<"STOP_LIMIT "<<name<<" "<<std::chrono::duration_cast<std::chrono::nanoseconds>(
    b.deadline.time_since_epoch()).count()<<std::endl;
 {
  Owned owned{"local",b,[&]{
   ++calls;
   std::cout<<"STOP_IO "<<name<<" "<<steady()<<std::endl;
   if(name=="expiring")std::this_thread::sleep_until(b.deadline);
   if(name=="throwstop")throw std::runtime_error("stop_io");
   if(name=="concurrent"){
    entered.release();
    require(resume.try_acquire_until(work.deadline),"resume");
   }
   std::cout<<"STOP_RETURN "<<name<<" "<<steady()<<std::endl;
  }};
  auto stop=[&]{owned.shutdown("local");};
  reject(name+" foreign",[&]{owned.shutdown("other");},"ownership");
  require(!calls && owned.state==Stop::idle,"foreign");
  if(name=="destructor"){
   std::cout<<"DESTROY "<<name<<" "<<steady()<<std::endl;
  }else{
   if(name=="expired"||name=="expiring"){
    reject(name,stop,name=="expired"?"timeout stop":"timeout shutdown");
    require(owned.state==Stop::returned,"late");
   }else if(name=="throwstop"){
    reject(name,stop,"stop_io");
    require(owned.state==Stop::failed,"throw");
   }else if(name=="concurrent"){
    std::exception_ptr error;
    std::jthread first([&]{try{stop();}catch(...){error=std::current_exception();}});
    require(entered.try_acquire_until(work.deadline),"entered");
    require(owned.state==Stop::requested,"pending");
    reject(name+" busy",stop,"ownership");
    resume.release();
    first.join();
    if(error)std::rethrow_exception(error);
    require(owned.state==Stop::completed,"completion");
   }else{
    stop();
    require(owned.state==Stop::completed,"completion");
   }
   reject(name+" repeat",stop,"ownership");
  }
 }
 require(calls==1,"once");
 std::cout<<"ONCE "<<name<<" "<<steady()<<" "<<calls<<std::endl;
}
int main(int argc,char **argv) try {
 check(argc==2);
 fs::path root=argv[1];
 require(root==EVIDENCE_ROOT,"root");
 const J pin={{"session","b8e805b9-b910-4f28-9016-cd87a613a976"},{"source","SYNTHETIC"},
   {"partition","mecanum_b2_b8e805b9b9104f289016cd87a613a976"},{"epoch",0},{"generation",1}};
 const J input={{"ctx",pin},{"startup",steady()},{"request",{{"request_id","SYNTHETIC"}}}};
 J oracle={{"stamps",J::array()},{"graph",nullptr}};
 for(int i=0;i<110;++i)oracle["stamps"].push_back(1000000000LL+i*100000000LL);
 auto admit=[&](const J &x){require(x==input,"SYNTHETIC");};
 auto run=[&](S mode,Budget b,const J &actual){
  b.test("startup");
  if(mode=="startup")b.deadline=Clock::now();
  admit(actual);
  fs::path folder=root;
  if(mode=="relative")folder="relative";
  if(mode=="escape")folder/="../positive";
  Target target(folder,pin,b,mode=="quota"?0:Target::bytes,mode=="iquota"?0:2000,mode);
  if(mode=="flush"||mode=="dirclose"){target.flush();return;}
  if(mode=="dualfault")target.fault="write";
  std::atomic<bool> current=true;
  Owned owned{pin.at("session").get<S>(),b, [&]{
   std::cout<<"STOP_IO "<<mode<<" "<<steady()<<std::endl;
   if(mode=="hungstop"||mode=="hungexplicit"){std::cout<<(mode=="hungstop"?"BLOCK shutdown ":"BLOCK explicit ")<<steady()<<std::endl;stuck();}
   if(mode=="dualfault")throw std::runtime_error("stop_io");
   current=false;
   std::cout<<"STOP_RETURN "<<mode<<" "<<steady()<<std::endl;
  }};
  const auto expected=actual.dump();
  J observed=actual;
  auto fresh=[&]() noexcept {
   try {
    return current && observed.dump()==expected;
   } catch(...){return false;}
  };
  std::latch entered(1),resume(1);
  auto ready=steady();
  long long end=0,drain=0;
  std::thread pending;
  {
   Capture holder(pin,target,fresh,mode=="overflow"?1:220);
   auto &sink=*holder.state;
   auto emit=[&](bool ros,int k){
    auto x=sample(k);
    deliver(sink,ros,k,ros?x.r:x.g,mode);
   };
   if(mode=="early")emit(false,0);
   if(mode=="before")observed["ctx"]["epoch"]=3;
   if(mode=="dest")require(target.dir.finish()==0,"close");
   if(mode=="revoked")sink.invalidate();
   std::vector<Sample> batch;
   J schedule=J::array();
   if(mode=="positive"||mode=="midway"){
    for(int i=0;i<110;++i){
     auto x=sample(i);
     schedule.push_back({{"publication",i+1},{"stamp_ns",oracle.at("stamps")[i]},
                          {"G",hash256(x.g)},{"R",hash256(x.r)}});
     batch.push_back(std::move(x));
    }
    target.save("schedule.json",schedule.dump());
   }
   admit(actual);
   try {sink.open();}
   catch(...){
    check(!sink.opened && !sink.accepted && sink.begin==0);
    std::cout<<"CLOSED "<<mode<<" 0 0"<<std::endl;
    throw;
   }
   if(mode=="pending"){
    pending=std::thread([state=holder.state,&entered]{
     state->submit([&]()->Event{
      std::cout<<"BLOCK callback "<<steady()<<std::endl;
      entered.count_down();stuck();
     });
    });
    entered.wait();
    owned.shutdown(actual.at("ctx").at("session").get<S>());
    return;
   }
   if(mode=="hungexplicit"){
    owned.shutdown(actual.at("ctx").at("session").get<S>());
    throw std::runtime_error("stop unexpectedly returned");
   }
   if(mode=="writer"){
    emit(false,0);
    // Chỉ bắt đầu phục hồi khi luồng ghi đã mở tệp và báo kẹt.
    if(!target.writer_blocked.try_acquire_until(b.deadline-50ms)){
     std::cerr<<"Thiếu tín hiệu writer "<<steady()<<std::endl;
     std::_Exit(96);
    }
    std::cout<<"OBSERVED writer "<<steady()<<std::endl;
    owned.shutdown(actual.at("ctx").at("session").get<S>());
    sink.finish(true);
    throw std::runtime_error("writer unexpectedly returned");
   }
   if(mode=="hungstop"){
    sink.invalidate();
   }
   if(mode=="race"){
    std::thread t([&]{sink.submit([&]{entered.count_down();resume.wait();return Event{};});});
    entered.wait();current=false;sink.invalidate();resume.count_down();t.join();
    check(!sink.accepted);sink.finish(true);return;
   }
   if(mode=="stop"){sink.finish(false);return;}
   if(mode=="cancel"){sink.invalidate();sink.finish(true);return;}
   if(mode=="earlyrace"){
    sink.submit([]{return Event{};},sink.begin-1);
    sink.finish(true);return;
   }
   if(mode=="late"){
    {std::lock_guard guard(sink.mu);sink.closed=true;}
    emit(false,0);sink.finish(true);return;
   }
   if(mode=="hungstop"){check(!sink.accepted);}
   else if(mode=="positive"||mode=="midway"){
    target.save("open.json",J{{"begin",sink.begin},{"ready",ready},{"startup",input.at("startup")},
      {"request",input.at("request").at("request_id")},{"schedule_hash",hash256(schedule.dump())},
      {"oracle_hash",hash256(oracle.dump())}}.dump());
    std::latch go(2);
    std::atomic<int> exited{0};
    auto produce=[&](bool ros){
     go.arrive_and_wait();
     for(int i=0;i<110;++i)deliver(sink,ros,i,ros?batch[i].r:batch[i].g,mode);
     ++exited;
    };

    std::jthread r(produce,true),g(produce,false);

    r.join();g.join();
    end=steady();
    sink.finish(!r.joinable()&&!g.joinable()&&exited==2);
    drain=steady();
   }else{
    if(mode=="overflow"){
     sink.writer_hook=[&]{entered.count_down();resume.wait();};
     emit(false,0);entered.wait();emit(false,1);emit(false,2);resume.count_down();
    }else if(mode=="identity"){
     emit(true,0);
     observed["ctx"]["generation"]=8;
     emit(true,1);
     check(sink.accepted==1);
    }else if(mode=="changed"){
     emit(true,0);observed["status"]["backend_instance_id"]=20;emit(false,0);
    }else if(mode=="capture"){
     // Hết thời gian nhận, còn dự phòng cho drain.
     std::this_thread::sleep_until(b.deadline-40ms);
     emit(false,0);
    }else{
     bool ros=mode=="cdr"||mode=="rframe"||mode=="rtype"||mode=="rtopic"||mode=="gid"||
              mode=="zero"||mode=="time"||mode=="capacity";
     emit(ros,mode=="shift"?1:0);
    }
    sink.finish(true);
   }
  }
  b.test("destructor");
  // Lệnh dừng đối tượng giả chỉ có hiệu lực với đúng phiên sở hữu.
  require(fresh() && actual.at("ctx")==pin,"stop");
  owned.shutdown(actual.at("ctx").at("session").get<S>());
  require(!current && owned.state==Owned::Stop::completed,"shutdown");
  b.test("shutdown");
  std::cout<<"DRAINED "<<end<<" "<<drain<<" "<<steady()<<std::endl;
 };
 long long start=input.at("startup");
 isolated("positive",start,start+20000000000LL,0,[&](Budget b){run("positive",b,input);});
 for(auto [name,why]:std::map<S,S>{{"midway","midway"},{"duplicate","exclusive"},{"escape","path"},{"relative","path"},
     {"permission","permission"},{"quota","quota"},{"iquota","quota"},{"space","space"},{"inode","inode"},
     {"write","write"},{"dualfault","write"},{"short","short"},{"slow","slow"},{"fsync","fsync"},{"close","close"},
     {"flush","flush"},{"dirclose","dirclose"},{"earlyrace","early callback"},{"late","late callback"},{"early","preflight"},{"before","preflight"},{"dest","destination"},{"revoked","preflight"},
     {"stop","unconfirmed stop"},{"overflow","overflow"},{"oversize","copy"},{"copy","copy"},{"startup","timeout startup"},
     {"capture","timeout"},{"missing","coverage"},{"cdr","buffer"},{"protobuf","Dữ liệu"},
     {"gframe","frame/count"},{"rframe","frame/count"},{"gtopic","copy"},{"rtopic","copy"},{"rtype","copy"},
     {"gtype","copy"},{"gid","copy"},{"zero","copy"},{"time","copy"},{"partition","copy"},{"capacity","copy"},
     {"changed","identity changed"},{"identity","identity changed"},{"race","identity changed"},{"cancel","identity changed"},{"shift","stamp"}}){
  long long t=steady();
  isolated(name,t,t+(name=="capture"?250000000LL:3000000000LL),0,[&](Budget b){
   reject(name,[&]{run(name,b,input);},why);
  });
 }
 for(S name:{"expired","expiring","repeat","destructor","throwstop","concurrent"}){
  long long t=steady();
  isolated(name,t,t+800000000LL,0,[&](Budget b){check_stop(name,b);});
 }
 for(auto [name,code]:std::map<S,int>{{"pending",81},{"writer",82},{"hungstop",-SIGKILL},{"hungexplicit",-SIGKILL}}){
  long long t=steady();
  isolated(name,t,t+800000000LL,code,[&](Budget b){run(name,b,input);});
 }
}
catch(const std::exception &e){std::cerr<<e.what()<<std::endl;return 91;}
