import sys
import os
import time
import socket
import subprocess
import ctypes
from PySide6.QtCore import Qt, QUrl, QThread, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView

PORT = 8501
URL = f"http://localhost:{PORT}"

def is_port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('127.0.0.1', port)) == 0

class ServerThread(QThread):
    ready = Signal()
    failed = Signal(str)

    def __init__(self, project_dir):
        super().__init__()
        self.project_dir = project_dir
        self.process = None

    def run(self):
        venv_py = os.path.join(self.project_dir, ".venv", "Scripts", "python.exe")
        app_script = os.path.join(self.project_dir, "dashboard", "app.py")

        if not os.path.exists(venv_py) or not os.path.exists(app_script):
            self.failed.emit("Python virtual environment or dashboard/app.py not found.")
            return

        if is_port_in_use(PORT):
            self.ready.emit()
            return

        cmd = [
            venv_py, "-m", "streamlit", "run", app_script,
            "--server.port", str(PORT),
            "--server.headless", "true",
            "--browser.gatherUsageStats", "false"
        ]

        try:
            creationflags = 0x08000000 if os.name == 'nt' else 0
            self.process = subprocess.Popen(
                cmd,
                cwd=self.project_dir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags
            )

            start_time = time.time()
            while time.time() - start_time < 30:
                if is_port_in_use(PORT):
                    self.ready.emit()
                    return
                time.sleep(0.5)

            self.failed.emit("Server startup timed out.")
        except Exception as e:
            self.failed.emit(str(e))

    def stop(self):
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=3)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass

class MainWindow(QMainWindow):
    def __init__(self, icon_path):
        super().__init__()
        self.setWindowTitle("NOVA Job Hunter AI")
        
        if icon_path and os.path.exists(icon_path):
            app_icon = QIcon(icon_path)
            self.setWindowIcon(app_icon)
            QApplication.setWindowIcon(app_icon)

        self.web_view = QWebEngineView()
        self.setCentralWidget(self.web_view)
        self.web_view.load(QUrl(URL))

        # Open automatically in maximized mode with standard Windows title bar and controls
        self.showMaximized()

    def closeEvent(self, event):
        event.accept()

def main():
    # Set Windows AppUserModelID so taskbar correctly displays the custom icon
    if os.name == 'nt':
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NovaJobHunterAI.Dashboard.Desktop.1.0")
        except Exception:
            pass

    app = QApplication(sys.argv)
    project_dir = os.path.dirname(os.path.abspath(__file__))
    icon_path = os.path.join(project_dir, "assets", "nova.ico")

    if os.path.exists(icon_path):
        app_icon = QIcon(icon_path)
        app.setWindowIcon(app_icon)

    server_thread = ServerThread(project_dir)
    main_window = [None]

    def on_server_ready():
        mw = MainWindow(icon_path)
        main_window[0] = mw

    def on_server_failed(err_msg):
        QMessageBox.critical(None, "NOVA Job Hunter AI - Startup Error", f"Failed to start dashboard server:\n{err_msg}")
        sys.exit(1)

    server_thread.ready.connect(on_server_ready)
    server_thread.failed.connect(on_server_failed)
    server_thread.start()

    exit_code = app.exec()

    server_thread.stop()
    sys.exit(exit_code)

if __name__ == "__main__":
    main()

