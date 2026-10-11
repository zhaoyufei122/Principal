// Electron main process. The APP owns the core: it starts core on launch and stops it on quit,
// so the Telegram bot only answers while the APP is open.

const { app, BrowserWindow, ipcMain, nativeTheme, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const PYTHON = path.join(ROOT, ".venv/bin/python");
const CORE_INFO = path.join(ROOT, "data/core.json");
const DEV_URL = process.env.PRINCIPAL_DEV_URL;
const SCREENSHOT = process.env.PRINCIPAL_SCREENSHOT; // dev aid: save a PNG of the window and quit

let core = null;      // child process we own
let coreInfo = null;  // { port, token, attached }
let win = null;

function readCoreInfo() {
  return JSON.parse(fs.readFileSync(CORE_INFO, "utf8"));
}

function healthy(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port, path: "/api/health", timeout: 2000 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

function startCore() {
  return new Promise((resolve, reject) => {
    let stderr = "";
    let settled = false;
    const done = (fn, v) => { if (!settled) { settled = true; fn(v); } };

    core = spawn(PYTHON, ["-m", "core.main", "--exit-with-parent"], { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
    core.stdout.on("data", (buf) => {
      if (/LAB_CORE_READY port=\d+/.test(buf.toString())) {
        const info = readCoreInfo();
        done(resolve, { port: info.port, token: info.token, attached: false });
      }
    });
    core.stderr.on("data", (buf) => { stderr = (stderr + buf.toString()).slice(-4000); });
    core.on("exit", async (code) => {
      core = null;
      if (settled) {
        if (win && !win.isDestroyed()) win.webContents.send("core-exit", code);
        return;
      }
      // Another core already runs (started by hand during development): attach to it instead.
      if (stderr.includes("已在运行")) {
        try {
          const info = readCoreInfo();
          if (await healthy(info.port)) return done(resolve, { port: info.port, token: info.token, attached: true });
        } catch (_) { /* fall through */ }
      }
      done(reject, new Error(`core exited (${code}):\n${stderr}`));
    });
    setTimeout(() => done(reject, new Error(`core did not start in 60s:\n${stderr}`)), 60000);
  });
}

function stopCore() {
  if (!core) return Promise.resolve();
  return new Promise((resolve) => {
    const proc = core;
    const kill = setTimeout(() => proc.kill("SIGKILL"), 5000);
    proc.once("exit", () => { clearTimeout(kill); resolve(); });
    proc.kill("SIGTERM");
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1440, height: 900, minWidth: 1180, minHeight: 720,
    title: "Principal",
    icon: path.join(__dirname, "..", "build", "icon.png"),
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0D0F12" : "#F6F5F2",
    autoHideMenuBar: true,
    show: !SCREENSHOT,
    webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false },
  });
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  if (DEV_URL) win.loadURL(DEV_URL);
  else win.loadFile(path.join(__dirname, "..", "dist", "index.html"));

  if (SCREENSHOT) {
    win.webContents.once("did-finish-load", () => {
      setTimeout(async () => {
        const img = await win.webContents.capturePage();
        fs.writeFileSync(SCREENSHOT, img.toPNG());
        app.quit();
      }, Number(process.env.PRINCIPAL_SCREENSHOT_DELAY || 4000));
    });
  }
}

ipcMain.handle("core-info", () => coreInfo);

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });

  app.whenReady().then(async () => {
    if (process.env.PRINCIPAL_THEME) nativeTheme.themeSource = process.env.PRINCIPAL_THEME;
    try {
      coreInfo = await startCore();
    } catch (e) {
      coreInfo = { error: String(e.message || e) };
    }
    createWindow();
  });

  app.on("window-all-closed", () => app.quit());

  let quitting = false;
  app.on("before-quit", (e) => {
    if (quitting || !core) return;
    e.preventDefault();
    quitting = true;
    stopCore().finally(() => app.quit());
  });
}
