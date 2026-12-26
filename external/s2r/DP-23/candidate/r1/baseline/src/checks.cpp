#include "admission.hpp"
template<class Test> void refused(S name,Test test){
 try{test();}catch(const std::exception &e){std::cout<<"PASS "<<name<<" "<<e.what()<<"\n";return;}
 throw std::runtime_error("Không bác "+name);
}
int main(int argc,char **argv){
 require(argc==2,"đối số");
 J c=J::parse(std::ifstream(argv[1]));
 auto env=c.at("env");c.erase("env");
 admit_live(c,env,steady());
 for(auto k:{"generation","runtime_generation","epoch","backend","coordinator","session","gid","manifest","bound_hash","deadline","startup_end","capture_end","partition","source","upstream"}){
  auto x=c;x.erase(k);
  refused(k,[&]{admit_live(x,env,steady());});
 }
 for(auto k:{"generation","runtime_generation","backend","coordinator","deadline","startup_end","capture_end"}){
  auto x=c;x[k]=0u;
  refused(k,[&]{admit_live(x,env,steady());});
 }
 auto x=c;x["gid"]=S(32,'0');
 refused("GID",[&]{admit_live(x,env,steady());});
 x=c;x["source"]="SYNTHETIC";
 refused("source",[&]{admit_live(x,env,steady());});
 env["ROS_DOMAIN_ID"]="999";
 refused("domain",[&]{admit_live(c,env,steady());});
 check(common(11,11,12,1,2,4)&&!common(11,12,12,1,2,4)&&
       !common(11,11,10,1,2,4)&&!common(11,11,12,1,2,200000001));
 refused("stamp âm",[&]{probe_stamp(-1,0);});
 refused("nsec",[&]{probe_stamp(0,1000000000);});
 Witness w{c};
 J v={{"time",100},{"binding",hash256(c.dump())},{"clock",10},{"valid",true}};
 v["gid"]=c.at("gid");v["sequence"]=2u;
 v["graph"]=J{{"count",1},{"partition",c.at("partition")},{"upstream",c.at("upstream")}};
 w.observe(v,101);
 refused("lặp",[&]{w.observe(v,102);});
 v["time"]=105;
 refused("clock dừng",[&]{w.observe(v,106);});
 v["clock"]=11;
 refused("stale",[&]{w.observe(v,200000106);});
 refused("lặp backend",[&]{w.observe(v,106);});
 v["sequence"]=3u;v["time"]=200000100;
 refused("khoảng trống",[&]{w.observe(v,200000101);});
 v["time"]=105;v["graph"]["count"]=2;
 refused("hai nguồn G",[&]{w.observe(v,106);});
 v["graph"]["count"]=1;v["gid"]="other";
 refused("đổi GID",[&]{w.observe(v,106);});
 v["gid"]=c.at("gid");v["binding"]="x";
 refused("đổi phiên",[&]{w.observe(v,106);});
 J synthetic={{"session",c["session"]},{"source","SYNTHETIC"}};
 Target out(EVIDENCE_ROOT,synthetic,Budget{Clock::now()+2s},Target::bytes,2000,"pairs");
 Capture holder(synthetic,out,[]{return true;},5);
 auto &a=*holder.state;
 long long stamp=7523456789LL;
 a.anchor=stamp-100000000;
 refused("mất đầu",[&]{a.match(0,stamp+100000000,10,0);});
 a.match(0,stamp,10,0);
 refused("1 ns",[&]{a.match(1,stamp+1,12,52);});
 a.match(1,stamp,12,52);
 refused("trùng",[&]{a.match(1,stamp,13,53);});
 refused("đảo",[&]{a.match(0,stamp-1,11,0);});
 refused("mất chung",[&]{a.match(0,stamp+200000000,11,0);});
 refused("mất ROS",[&]{a.match(1,stamp+100000000,13,54);});
 for(int i=1;i<110;++i){
  stamp+=100000000;
  a.match(1,stamp,12+i,52+i);
  a.match(0,stamp,10+i,0);
 }
 check(a.stamps[0]==a.stamps[1]&&a.stamps[0].size()==110);
 std::cout<<"PASS ghép 110 cặp logic với gốc stamp động\n";
}
