// Chỉ chiếu sáng trong bộ dựng hình của client. Không thêm thực thể vào world.
#include <gz/gui/Application.hh>
#include <gz/gui/MainWindow.hh>
#include <gz/gui/GuiEvents.hh>
#include <gz/rendering/RenderingIface.hh>
#include <gz/rendering/Scene.hh>
#include <gz/rendering/Visual.hh>
#include <gz/rendering/Light.hh>
#include <gz/rendering/Geometry.hh>
#include <gz/rendering/Material.hh>
#include <QQuickWindow>
#include <QCryptographicHash>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <unistd.h>
#include <iostream>

#ifdef PRESENTATION
#include "marks.hh"
#include <QSaveFile>
#endif
class Camera final : public QObject {
#ifdef PRESENTATION
  Marks marks;
#endif
  bool lit = false;
  unsigned int visible = 0;

 public:
  bool eventFilter(QObject *obj, QEvent *event) override {
    if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease ||
        event->type() == QEvent::Shortcut || event->type() == QEvent::Drop)
      return true;
    if (event->type() == gz::gui::events::Render::kType) {
      auto scene = gz::rendering::sceneFromFirstRenderEngine();
#ifdef PRESENTATION
      marks.update(scene);
#endif
      if (scene && visible != scene->VisualCount()) {
        visible = scene->VisualCount();
        // Tái áp dụng ánh sáng sau scene/info. Chỉ hiển thị vật liệu của client.
        scene->SetAmbientLight(0.75, 0.78, 0.82, 1.);
        scene->SetBackgroundColor(0.78, 0.84, 0.88, 1.);
        for (unsigned i = 0; i < visible; ++i) {
          auto visual = scene->VisualByIndex(i);
          if (!visual) continue;
          for (unsigned j = 0; j < visual->GeometryCount(); ++j) {
            auto material = visual->GeometryByIndex(j)->Material();
            if (!material) continue;
            std::cout << visual->Name() << " RGB " << material->Diffuse() << std::endl;
            // Sàn 0,55 theo SDF, thân xám 0,32 theo URDF khi bản tin thiếu màu.
            bool floor = visual->Name().find("ground_plane") != std::string::npos;
            const double g = floor ? 0.55 : 0.32;
            if (material->Diffuse().R() < 0.05) {
              material->SetAmbient(g, g, g);
              material->SetDiffuse(g, g, g);
            }
          }
        }
      }
      if (!lit && scene && scene->RootVisual()) {
        scene->SetAmbientLight(0.75, 0.78, 0.82, 1.);
        auto sun = scene->CreateDirectionalLight();
        sun->SetDirection(0.45, 0.35, -0.82);
        sun->SetDiffuseColor(0.94, 0.91, 0.88, 1.);
        sun->SetSpecularColor(0.24, 0.24, 0.24, 1.);
        sun->SetIntensity(2.0);
        sun->SetCastShadows(true);
        scene->RootVisual()->AddChild(sun);
        lit = true;
        std::cout << "Ánh sáng cục bộ của GUI" << std::endl;
      }
    }
    return QObject::eventFilter(obj, event);
  }
};

int main(int argc, char **argv) {
  QFile receipt("../observer.json"), config(PF_CONFIG), group("/proc/self/cgroup");
#ifdef PRESENTATION
  auto part = qgetenv("GZ_PARTITION");
  if (argc != 1 || !part.startsWith("pf03-") || part.size()!=37 ||
      !group.open(QIODevice::ReadOnly) || !group.readAll().contains("/"+part+".scope\n") ||
#else
  if (argc != 1 || qgetenv("GZ_PARTITION") != PF_PART ||
      !group.open(QIODevice::ReadOnly) || !group.readAll().contains("/" PF_PART ".scope\n") ||
#endif
      !receipt.open(QIODevice::ReadOnly) ||
      QJsonDocument::fromJson(receipt.readAll()).object()["pid"].toInt() != getppid() ||
      !config.open(QIODevice::ReadOnly) ||
      QCryptographicHash::hash(config.readAll(), QCryptographicHash::Sha256).toHex() != PF_SHA)
    return 2;
  Camera camera;
  gz::gui::Application app(argc, argv);
  auto window = app.findChild<gz::gui::MainWindow *>();
  if (!window) return 3;
  window->installEventFilter(&camera);
  app.installEventFilter(&camera);
  if (!app.LoadConfig(QFileInfo(config).absoluteFilePath().toStdString())) return 4;
  window->SetShowDrawer(false);
  window->SetShowPluginMenu(false);
  window->SetShowDialogOnExit(false);
  window->SetDefaultExitAction(gz::gui::ExitAction::CLOSE_GUI);
#ifdef PRESENTATION
  auto w = window->QuickWindow();
  w->setTitle("Trực tiếp PPO  /  Gazebo Harmonic  /  LITE · vận tốc thân  /  DEMO_NEW");
  auto screen = w->screen()->availableGeometry();
  int size = std::min(screen.width()-32,screen.height()-96);
  w->setGeometry(screen.left()+12,screen.top()+32,size,size);
  w->setMinimumSize(QSize(size,size));
  w->setMaximumSize(QSize(size,size));
  QTimer timer;
  QObject::connect(&timer,&QTimer::timeout,[&]() {
    if (QFile::exists("../closing")) { app.quit(); return; }
    // Chỉ xuất điểm ảnh RGBA kích thước cố định. Không nhận sự kiện desktop.
    auto pixels = w->grabWindow().scaled(720,720).convertToFormat(QImage::Format_RGBA8888);
    QSaveFile out("../viewer.rgba");
    if (pixels.sizeInBytes()!=720*720*4 || !out.open(QIODevice::WriteOnly)
        || out.write(reinterpret_cast<const char *>(pixels.constBits()),720*720*4)!=720*720*4
        || !out.commit()) { app.exit(5); return; }
    QFile pulse("../gui.pulse");
    if (pulse.open(QIODevice::WriteOnly)) pulse.write("1");
    if (QFile::exists("../capture")) {
      QFile::remove("../capture");
      w->grabWindow().save("../gazebo-"+QString::number(QDateTime::currentMSecsSinceEpoch())+".png");
    }
  });
  timer.start(200);
#else
  window->QuickWindow()->setTitle("Mecanum  /  DEMO_NEW  /  Gazebo LITE  /  fk00");
  window->QuickWindow()->setPosition(900, 80);
#endif
  return app.exec();
}
