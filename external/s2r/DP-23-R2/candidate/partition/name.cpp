#include <gz/transport/MessageInfo.hh>
#include <gz/transport/TopicUtils.hh>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>
int main(){
 using namespace gz::transport;
 const auto env=std::getenv("GZ_PARTITION");
 if(!env) return 2;
 std::string fq,p,t;
 if(!TopicUtils::FullyQualifiedName(env,"","/b2/scan",fq))return 3;
 if(!TopicUtils::DecomposeFullyQualifiedTopic(fq,p,t))return 4;
 MessageInfo i;
 if(!i.SetTopicAndPartition(fq))return 5;
 i.SetType("gz.msgs.LaserScan");
 auto meta=i.Topic()+"\t"+i.Type()+"\t"+i.Partition();
 std::cout<<env<<"\n"<<fq<<"\n"<<p<<"\n"<<t<<"\n"<<i.Topic()<<"\n"<<i.Type()<<"\n"<<i.Partition()<<"\n"<<meta<<"\n";
 std::ifstream maps("/proc/self/maps");
 std::string row;
 while(std::getline(maps,row))
   if(row.find("libgz-transport13.so")!=std::string::npos)std::cout<<row<<"\n";
 return i.Partition()==p && i.Topic()==t ? 0:6;
}
