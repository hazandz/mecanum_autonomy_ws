// Chỉ thay đổi scene của gz-gui. Không tạo entity hoặc publisher.
#include <gz/rendering/Marker.hh>
#include <QJsonArray>
#include <QTimer>
#include <QScreen>
#include <cmath>
class Marks {
  gz::rendering::MarkerPtr lines;
  double last = -1;
 public:
  void update(const gz::rendering::ScenePtr &s) {
    if (!s || !s->RootVisual()) return;
    QFile file("../marks.json");
    if (!file.open(QIODevice::ReadOnly)) return;
    auto data = QJsonDocument::fromJson(file.readAll()).object();
    double stamp = data["ns"].toDouble(-1);
    if (stamp <= last) return;
    last = stamp;
    if (!lines) {
      auto visual = s->CreateVisual();
      lines = s->CreateMarker();
      lines->SetType(gz::rendering::MT_LINE_LIST);
      auto mat = s->CreateMaterial();
      mat->SetLightingEnabled(false);
      lines->SetMaterial(mat);
      visual->AddGeometry(lines);
      s->RootVisual()->AddChild(visual);
    }
    lines->ClearPoints();
    using Color = gz::math::Color;
    auto point = [&](QJsonArray p, Color color) {
      lines->AddPoint(p.at(0).toDouble(), p.at(1).toDouble(), .025, color);
    };
    const Color blue(.16,.67,1), green(0,1,.42);
    for (auto ray : data["rays"].toArray()) {
      point(data["origin"].toArray(), blue);
      point(ray.toArray(), blue);
    }
    auto path = data["path"].toArray();
    for (int i=1; i<path.size(); ++i) {
      point(path.at(i-1).toArray(), green);
      point(path.at(i).toArray(), green);
    }
    for (auto key : {"start", "goal"}) {
      auto p = data[key].toArray();
      Color c = QString(key)=="goal" ? Color(1,.1,.2) : Color(.6,.2,1);
      for (int i=0; i<48; ++i)
        for (int j : {i,i+1}) {
          double a = j*2*M_PI/48;
          lines->AddPoint(p.at(0).toDouble()+.12*cos(a),p.at(1).toDouble()+.12*sin(a),.03,c);
        }
    }
  }
};
