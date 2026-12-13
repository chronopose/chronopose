using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

class Launcher {
    [STAThread]
    static void Main() {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        try {
            var start = new ProcessStartInfo(Path.Combine(dir, @"runtime\pythonw.exe"), "-I screen_recorder.py");
            start.WorkingDirectory = Path.Combine(dir, "app");
            start.UseShellExecute = false;
            using (var app = Process.Start(start)) {
                app.WaitForExit();
                if (app.ExitCode != 0) throw new Exception("Не удалось запустить компоненты приложения.");
            }
        } catch (Exception e) {
            MessageBox.Show("Распакуйте архив целиком и запустите ChronoPose.exe.\n\n" + e.Message, "ChronoPose");
        }
    }
}
