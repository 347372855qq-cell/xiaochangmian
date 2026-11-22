using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class Program
{
    private const string Url = "http://127.0.0.1:8765";
    private const string MutexName = @"Local\XiaoChangMian.Launcher";
    private const int SW_RESTORE = 9;

    [STAThread]
    private static void Main()
    {
        using (var mutex = new Mutex(false, MutexName))
        {
            bool acquired = false;
            try
            {
                acquired = mutex.WaitOne(TimeSpan.FromSeconds(20));
            }
            catch (AbandonedMutexException)
            {
                acquired = true;
            }
            if (!acquired) return;
            try
            {
                Run();
            }
            finally
            {
                try { mutex.ReleaseMutex(); } catch { }
            }
        }
    }

    private static void Run()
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

        IntPtr existing = FindAppWindow();
        if (existing != IntPtr.Zero)
        {
            ShowWindow(existing, SW_RESTORE);
            SetForegroundWindow(existing);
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

    private static IntPtr FindAppWindow()
    {
        IntPtr found = IntPtr.Zero;
        EnumWindows((hWnd, lParam) =>
        {
            if (!IsWindowVisible(hWnd)) return true;
            int length = GetWindowTextLength(hWnd);
            if (length <= 0) return true;
            var sb = new StringBuilder(length + 1);
            GetWindowText(hWnd, sb, sb.Capacity);
            string title = sb.ToString();
            if (title.IndexOf("AI 语音面试", StringComparison.Ordinal) >= 0 || title.StartsWith("反馈 · 小场面", StringComparison.Ordinal))
            {
                found = hWnd;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll")]
    private static extern int GetWindowTextLength(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);
}
