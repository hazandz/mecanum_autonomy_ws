// Chỉ thay biên node, phát dữ liệu SYNTHETIC qua callback của ingress thật.
#include "../src/ingress.cpp"
static gt::Node g;
static rclcpp::Node r;
extern "C" gt::Node* fake_g(const char* partition){
 test_partition=partition;
 for(auto k:{'G','O','R'})released[int(k)]=true;
 return &g;
}
extern "C" rclcpp::Node* fake_r(){return &r;}
extern "C" void tick(int n){
 rclcpp::MessageInfo i;
 std::memset(&i,0x42,sizeof i);
 i.publication_sequence_number=i.reception_sequence_number=n;
 i.source_timestamp=i.received_timestamp=0;
 r.clock({{n/100,(n%100)*10000000}},i);
}
extern "C" void scan(const char *a,size_t n,const char *b,size_t m){
 rclcpp::MessageInfo i;
 std::memset(&i,0x31,sizeof i);
 static uint64_t nscan=0;
 i.publication_sequence_number=i.reception_sequence_number=++nscan;
 i.source_timestamp=i.received_timestamp=0;
 g.saved(a,n,{});
 r.scan({(const uint8_t*)b,m},i);
}
