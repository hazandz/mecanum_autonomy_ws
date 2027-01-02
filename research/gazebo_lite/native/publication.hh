#ifndef B23_RESEARCH_PUBLICATION_HH
#define B23_RESEARCH_PUBLICATION_HH
#include <gz/msgs/contacts.pb.h>
#include <gz/transport/Node.hh>
#include <chrono>
#include <fstream>
#include <mutex>
#include <cstdlib>
#include <string>
#include <stdexcept>
namespace b23_trace {
// Giữ đúng một lần gọi trên publisher gốc. Không sao chép, sửa hay phát lại gói.
inline void measure(gz::transport::Node::Publisher &publisher,
    const gz::msgs::Contacts &msg, const std::string &topic)
{
  using Clock = std::chrono::steady_clock;
  auto now = [] {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        Clock::now().time_since_epoch()).count();
  };
  const auto begin = now();
  const bool ok = publisher.Publish(msg);
  const auto end = now();
  static std::mutex lock;
  std::lock_guard<std::mutex> guard(lock);
  const char *home = std::getenv("HOME");
  if (!home) throw std::runtime_error("Thiếu thư mục riêng");
  static std::ofstream out(std::string(home)+"/publication.tsv",std::ios::app);
  static unsigned long long serial=0;
  ++serial;
  if (!msg.header().has_stamp() || !msg.contact_size())
    throw std::runtime_error("Bản tin thiếu thông tin");
  const auto &t = msg.header().stamp();
  for(int j=0;j<msg.contact_size();++j){
    const auto &c=msg.contact(j);
    out << serial << '\t' << topic << '\t' << t.sec()*1000000000LL+t.nsec()
        << '\t' << j << '\t' << msg.contact_size() << '\t' << c.collision1().id()
        << '\t' << c.collision2().id() << '\t' << begin << '\t' << end
        << '\t' << ok << '\n';
  }
  out.flush();
  if (!out || !ok) throw std::runtime_error("Không xác nhận được lần phát");
}
}
#endif
