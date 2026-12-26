#include "../src/ingress.cpp"
static gt::Node g;
static rclcpp::Node r;
extern "C" gt::Node* mock_g(){return &g;}
extern "C" rclcpp::Node* mock_r(){return &r;}
extern "C" void reset_mock(int n){
 g={};r={};fault=n;unsubs=0;
 std::memset(waiting,0,sizeof waiting);std::memset(released,0,sizeof released);
}
extern "C" int stats(){return bool(g.cb)*100+live*10+unsubs;}
extern "C" void fire(int k,const char*raw,size_t n){
 rclcpp::MessageInfo i;
 std::memset(&i,0x31,sizeof i);
 if(k=='G')g.saved(raw,n,{});
 if(k=='R')r.scan({(const uint8_t*)raw,n},i);
 if(k=='C')r.clock({{1,0}},i);
}
extern "C" bool arrived(int k){
 std::unique_lock l(mu);
 return cv.wait_for(l,std::chrono::seconds(2),[&]{return waiting[k];});
}
extern "C" void resume_mock(int k){
 std::lock_guard l(mu);released[k]=true;cv.notify_all();
}
extern "C" int unsub_count(){return unsubs.load();}
