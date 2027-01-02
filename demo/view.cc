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
#include <QJsonDocument>
#include <QJsonObject>
#include <unistd.h>
#include <iostream>

class Camera final : public QObject {
  bool lit = false;
  unsigned int visible = 0;

 public:
  bool eventFilter(QObject *obj, QEvent *event) override {
    if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease ||
        event->type() == QEvent::Shortcut || event->type() == QEvent::Drop)
      return true;
    if (event->type() == gz::gui::events::Render::kType) {
      auto scene = gz::rendering::sceneFromFirstRenderEngine();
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
  if (argc != 1 || qgetenv("GZ_PARTITION") != PF_PART ||
      !group.open(QIODevice::ReadOnly) || !group.readAll().contains("/" PF_PART ".scope\n") ||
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
  if (!app.LoadConfig(PF_CONFIG)) return 4;
  window->SetShowDrawer(false);
  window->SetShowPluginMenu(false);
  window->SetShowDialogOnExit(false);
  window->SetDefaultExitAction(gz::gui::ExitAction::CLOSE_GUI);
  window->QuickWindow()->setTitle("Mecanum  /  DEMO_NEW  /  Gazebo LITE  /  fk00");
  window->QuickWindow()->setPosition(900, 80);
  return app.exec();
}
