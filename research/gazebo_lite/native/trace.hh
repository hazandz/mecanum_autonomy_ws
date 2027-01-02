#include <fstream>
#include <iomanip>
#include <atomic>
namespace {
using Info=gz::sim::UpdateInfo;
std::atomic<long long> lastTime{0},lastIter{0};
std::mutex traceLock;
long long currentSeq=0;
template<class... T>
void row(const char* tag,long long ns,long long it,long long seq,T... values){
 std::lock_guard<std::mutex> g(traceLock);
 static std::ofstream out(std::string(std::getenv("HOME"))+"/"+NAME+".csv",std::ios::app);
 out<<std::setprecision(17)<<tag<<','<<std::chrono::steady_clock::now().time_since_epoch().count()<<','<<ns<<','<<it<<','<<seq;
 ((out<<','<<values),...);
 out<<std::endl;
}
long long sequence(const gz::msgs::Twist& m){
 return m.header().data_size()?std::stoll(m.header().data(0).value(0)):0;
}
void received(const gz::msgs::Twist &m){
 row("rx",lastTime,lastIter,sequence(m),m.linear().x(),m.linear().y(),m.angular().z());
}
void snapshot(const Info& i,const gz::msgs::Twist& m){
 currentSeq=sequence(m);
 row("consume",i.simTime.count(),i.iterations,currentSeq,m.linear().x(),m.linear().y(),m.angular().z());
}
template<class... T>
void recordTick(const char* tag,const Info& i,T... values){
 lastTime=i.simTime.count();lastIter=i.iterations;
 row(tag,i.simTime.count(),i.iterations,currentSeq,values...);
}
}
