#include <vtkNew.h>
#include <vtkPoints.h>
#include <vtkTriangle.h>
#include <OgreSceneManager.h>
#include <OgreItem.h>
#include <OgreMesh2.h>
#include <OgreSubMesh2.h>
#include <Vao/OgreVertexArrayObject.h>
#include <Vao/OgreVertexBufferPacked.h>
#include <Vao/OgreIndexBufferPacked.h>
#include <Vao/OgreAsyncTicket.h>
#include <gz/rendering/ogre2/Ogre2Scene.hh>
namespace b23 {
using V=gz::math::Vector3d;
struct Face { V a,b,c,n; unsigned id,part,index; };
struct Trace {
 std::ofstream log,raw;
 std::map<std::string,std::string> recorded;
 Trace():log(std::string(getenv("HOME"))+"/scene.tsv"),raw(std::string(getenv("HOME"))+"/vao.bin",std::ios::binary){
  log<<std::setprecision(17);
 }
};
struct WorldQuery {
 V source,axis;
 double nearPlane;
 vtkNew<vtkTriangle> triangle;
 std::vector<Face> faces;
 Trace &trace;
 int beam=-1;
 WorldQuery(const gz::rendering::ScenePtr &s,const V &p,double near,Trace &tr,long long t,long long ep,double dz):
   source(p),nearPlane(near),trace(tr){
  triangle->GetPoints()->SetDataTypeToDouble();triangle->GetPoints()->SetNumberOfPoints(3);
  auto mgr=std::dynamic_pointer_cast<gz::rendering::Ogre2Scene>(s)->OgreSceneManager();
  auto it=mgr->getMovableObjectIterator("Item");
  auto &log=trace.log;
  log<<"F "<<t<<" "<<ep<<'\n';
  while(it.hasMoreElements()){
   auto item=static_cast<Ogre::Item*>(it.getNext());
   if(!item)throw std::runtime_error("Thiếu Item");
   auto mesh=item->getMesh();
   log<<"I "<<item->getId()<<' '<<item->getVisible()<<' '<<item->getVisibilityFlags()<<' '<<mesh->getName()<<'\n';
   if(!item->getVisible())continue;
   auto key=item->getUserObjectBindings().getUserAny();
   if(key.isEmpty() || key.getType()!=typeid(unsigned int))throw std::runtime_error("Thiếu ID");
   unsigned id=Ogre::any_cast<unsigned int>(key);
   const auto mat=item->_getParentNodeFullTransform();
   log<<"M "<<id;
   for(int i=0;i<3;i++)for(int j=0;j<4;j++)log<<' '<<mat[i][j];
   log<<'\n';
   unsigned part=0;
   for(auto sub:mesh->getSubMeshes()){
    if(sub->mVao[0].size()!=1)throw std::runtime_error("LOD không xác định");
    auto vao=sub->mVao[0][0];
    auto ib=vao->getIndexBuffer();
    const auto count=vao->getPrimitiveCount();
    if(!count || count%3 || vao->getOperationType()!=Ogre::OT_TRIANGLE_LIST)
     throw std::runtime_error("Sai lưới");
    using VA=Ogre::VertexArrayObject;
    VA::ReadRequestsArray req;
    req.push_back(VA::ReadRequests(Ogre::VES_POSITION));
    vao->readRequests(req);
    vao->mapAsyncTickets(req);
    auto &r=req[0];
    size_t nv=r.vertexBuffer->getNumElements();
    if(r.type!=Ogre::VET_FLOAT3 && r.type!=Ogre::VET_FLOAT4){
     vao->unmapAsyncTickets(req);throw std::runtime_error("Sai kiểu đỉnh");
    }
    std::vector<V> pts;pts.reserve(nv);
    std::string buf;buf.reserve(nv*12+4*count);
    for(size_t i=0;i<nv;i++){
     float v[3];auto d=r.data+i*r.vertexBuffer->getBytesPerElement();
     memcpy(v,d,12);buf.append(d,12);
     auto a=mat*Ogre::Vector3(v[0],v[1],v[2]);
     pts.emplace_back(a.x,a.y,a.z);
    }
    vao->unmapAsyncTickets(req);
    std::vector<unsigned> ids(count);
    if(ib){
     auto ticket=ib->readRequest(vao->getPrimitiveStart(),count);
     auto data=ticket->map();
     for(unsigned i=0;i<count;i++)
      ids[i]=ib->getIndexType()==Ogre::IT_16BIT?static_cast<const uint16_t*>(data)[i]:static_cast<const uint32_t*>(data)[i];
     ticket->unmap();
    }else for(unsigned i=0;i<count;i++)ids[i]=i+vao->getPrimitiveStart();
    buf.append(reinterpret_cast<const char*>(ids.data()),count*4);
    auto name=mesh->getName()+"#"+std::to_string(part);
    auto &old=trace.recorded[name];
    log<<"V "<<part<<" "<<nv<<" "<<count<<" "<<trace.raw.tellp()<<" "<<(buf!=old)<<'\n';
    if(buf!=old){trace.raw.write(buf.data(),buf.size());old=std::move(buf);}
    for(unsigned k=0;k<count;k+=3){
     const V &a=pts.at(ids[k]),&b=pts.at(ids[k+1]),&c=pts.at(ids[k+2]);
     if(!a.IsFinite()||!b.IsFinite()||!c.IsFinite())throw std::runtime_error("Đỉnh không hợp lệ");
     if(std::min({a.Z(),b.Z(),c.Z()})>p.Z()+dz || std::max({a.Z(),b.Z(),c.Z()})<p.Z()-dz)continue;
     // Mặt nằm trọn trong cầu cắt gần không thể tạo giao trong miền đo.
     if((a-p).Length()<near && (b-p).Length()<near && (c-p).Length()<near)continue;
     faces.push_back({a,b,c,(b-a).Cross(c-a),id,part,k/3});
    }
    ++part;
   }
  }
  log<<"T "<<faces.size()<<std::endl;trace.raw.flush();
  if(!trace.raw||!log||faces.empty())throw std::runtime_error("Thiếu dữ liệu lưới");
 }
 V Direction()const{return axis;}
 void SetDirection(const V &d){axis=d;++beam;}
 gz::rendering::RayQueryResult ClosestPoint(bool){
  gz::rendering::RayQueryResult best;
  constexpr double length=16;
  auto to=source+axis*length;
  double begin[]={source.X(),source.Y(),source.Z()},end[]={to.X(),to.Y(),to.Z()};
  const double lo=std::min(source.Z(),to.Z()),hi=std::max(source.Z(),to.Z());
  for(auto &f:faces){
   auto &a=f.a,&b=f.b,&c=f.c;
   if((a.Z()<lo&&b.Z()<lo&&c.Z()<lo)||(a.Z()>hi&&b.Z()>hi&&c.Z()>hi)||f.n.Dot(axis)>=0)continue;
   auto pts=triangle->GetPoints();
   pts->SetPoint(0,a.X(),a.Y(),a.Z());pts->SetPoint(1,b.X(),b.Y(),b.Z());pts->SetPoint(2,c.X(),c.Y(),c.Z());
   double t,point[3],uv[3];int partId;
   if(!triangle->IntersectWithLine(begin,end,0.,t,point,uv,partId))continue;
   double range=t*length;
   if(!std::isfinite(range))throw std::runtime_error("Giao không hợp lệ");
   trace.log<<"H "<<beam<<' '<<f.id<<' '<<f.part<<' '<<f.index<<' '<<range<<'\n';
   if(range<nearPlane || (best.distance>=0 && range>=best.distance))continue;
   best.distance=range;best.objectId=f.id;best.point.Set(point[0],point[1],point[2]);
  }
  return best;
 }
};
}
