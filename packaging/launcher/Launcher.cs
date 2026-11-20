using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;

internal static class Program
{
    private const string Url = "http://127.0.0.1:8765";

    [STAThread]
    private static void Main()
    {
        string dir = Path.GetDirectoryName(Application.ExecutablePath);
        string data = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Youpu", "data");
        Directory.CreateDirectory(data);

        if (!Healthy())
        {
            string server = null;
            string[] matches = Directory.GetFiles(dir, "*-server.exe");
            if (matches.Length > 0) server = matches[0];
            if (server == null)
            {
                MessageBox.Show("Cannot find the local server next to this launcher.", "XiaoChangMian", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            try
            {
                var psi = new ProcessStartInfo(server)
                {
                    WorkingDirectory = dir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                psi.EnvironmentVariables["MIRROR_DATA_DIR"] = data;
                Process.Start(psi);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Local server failed to start: " + ex.Message, "XiaoChangMian", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
        }

        bool ready = false;
        for (int i = 0; i < 80; i++)
        {
            if (Healthy()) { ready = true; break; }
            Thread.Sleep(250);
        }
        if (!ready)
        {
            string log = Path.Combine(data, "logs", "server.log");
            MessageBox.Show("The local service did not become ready.\nLog: " + log, "XiaoChangMian", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        string[] edges =
        {
            @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            @"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
        };
        foreach (string edge in edges)
        {
            if (!File.Exists(edge)) continue;
            try
            {
                Process.Start(edge, "--app=" + Url + " --start-maximized --window-position=0,0 --disable-features=Translate");
                return;
            }
            catch { }
        }
        try { Process.Start(Url); }
        catch (Exception ex)
        {
            MessageBox.Show("Cannot open the app window: " + ex.Message, "XiaoChangMian", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private static bool Healthy()
    {
        try
        {
            var req = (HttpWebRequest)WebRequest.Create(Url + "/api/health");
            req.Timeout = 800;
            req.Proxy = null;
            using (var resp = (HttpWebResponse)req.GetResponse())
            {
                return resp.StatusCode == HttpStatusCode.OK;
            }
        }
        catch { return false; }
    }
}
