#include <fstream>
#include <cstddef>
void save(S path,const S &data){
 std::ofstream f;
 f.exceptions(std::ios::failbit|std::ios::badbit);
 f.open(path,std::ios::binary);
 f.write(data.data(),data.size());
 f.close();
}
int main(int argc,char**argv){
 check(argc==2);
 S root=argv[1];
 regression();
 // Các offset giúp đối chiếu phép ghi vào LaserScan ở bản cài.
 std::cout<<"R "<<offsetof(R,angle_min)<<" "<<offsetof(R,angle_max)<<" "
 <<offsetof(R,angle_increment)<<" "<<offsetof(R,time_increment)<<" "
 <<offsetof(R,scan_time)<<" "<<offsetof(R,range_min)<<" "<<offsetof(R,range_max)
 <<" "<<offsetof(R,ranges)<<" "<<offsetof(R,intensities)<<"\n";
 for(int k=0;k<=110;++k){
  auto [g0,r0]=sample(k);
  G g;check(g.ParseFromString(g0));
  R r=decode(r0);
  check(encode(r)==r0 && g.SerializeAsString()==g0);
  check(r.ranges.size()==500 && g.ranges_size()==500);
  for(int i=0;i<500;++i)check(bits(float(g.ranges(i)))==bits(r.ranges[i]));
  // Trường hợp gốc thiếu intensity không được dùng làm cặp đạt.
  if(!k){
   save(root+"/empty.G",g0);save(root+"/empty.R",r0);
   for(int i=0;i<500;i++){g.add_intensities(i);r.intensities.push_back(i);}
  }
  r.scan_time=0;
  g.mutable_world_pose()->mutable_orientation()->set_w(1);
  auto *m=g.mutable_header()->add_data();m->set_key("frame_id");m->add_value("lidar_frame");
  if(k==3){
   double a[]={std::bit_cast<double>(0xfff8123456780000ULL),1.+0x1p-24,1.+3*0x1p-24,
      std::nextafter(.1,0.),std::nextafter(8.,9.),0x1p-150,0x1.8p-149};
   int j=30;
   for(double x:a){g.set_ranges(j,x);r.ranges[j++]=float(x);}
  }
  S stem=root+"/"+std::to_string(k);
  save(stem+".G",g.SerializeAsString());save(stem+".R",encode(r));
  if(k==3){
   FastBuffer b; Cdr c(b,Cdr::BIG_ENDIANNESS,CdrVersion::XCDRv1);
   c.serialize_encapsulation();check(serializer::cdr_serialize(r,c));
   save(root+"/big.R",S(b.getBuffer(),c.get_serialized_data_length()));
  }
 }
 std::cout<<"PASS SYNTHETIC 111 vòng mã hóa gốc, đối chiếu 55500 phần tử nội bộ của fixture\n";
}
