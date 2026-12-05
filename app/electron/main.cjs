// Electron main process. The APP owns the core: it starts core on launch and stops it on quit,
// so the Telegram bot only answers while the APP is running. Closing the window only hides it to the
// tray (like WeChat); "退出" in the tray menu really quits.

const { app, BrowserWindow, dialog, ipcMain, Menu, nativeImage, nativeTheme, Notification, shell, Tray } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const PYTHON = path.join(ROOT, ".venv/bin/python");
const CORE_INFO = path.join(process.env.LAB_SUPERVISOR_DATA || path.join(ROOT, "data"), "core.json"); // same rule as core
const DEV_URL = process.env.PRINCIPAL_DEV_URL;
const SCREENSHOT = process.env.PRINCIPAL_SCREENSHOT; // dev aid: save a PNG of the window and quit

let core = null;      // child process we own
let coreInfo = null;  // { port, token, attached }
let coreReady = null; // promise of coreInfo: the window opens at once and plays the startup animation meanwhile
let win = null;
let tray = null;
let quitting = false; // true once a real quit started; until then the window close button just hides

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

    const args = ["-m", "core.main", "--exit-with-parent"];
    if (process.env.PRINCIPAL_NO_TELEGRAM) args.push("--no-telegram"); // dev aid: a second instance must not poll the bot
    core = spawn(PYTHON, args, { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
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
    width: 1440, height: 900, minWidth: 1000, minHeight: 640,
    title: "Principal",
    icon: path.join(__dirname, "..", "build", "icon.png"),
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0D0F12" : "#F6F5F2",
    autoHideMenuBar: true,
    frame: false, // no system title bar: the APP draws its own window buttons (WindowControls.tsx)
    show: false, // shown on ready-to-show, so there is no blank flash before the startup animation
    webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, nodeIntegration: false,
                      backgroundThrottling: !SCREENSHOT }, // screenshots of a hidden window still need real-time animation
  });
  if (!SCREENSHOT) win.once("ready-to-show", () => win.show());
  win.on("close", (e) => {
    if (!quitting && tray) { e.preventDefault(); win.hide(); }
  });
  const state = () => win.webContents.send("win-state", win.isMaximized());
  win.on("maximize", state);
  win.on("unmaximize", state);
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  if (DEV_URL) win.loadURL(DEV_URL);
  // PRINCIPAL_PAGE=avatar.html opens the secretary's preview page instead of the APP (needs no core)
  else win.loadFile(path.join(__dirname, "..", "dist", process.env.PRINCIPAL_PAGE || "index.html"));

  if (SCREENSHOT) {
    win.webContents.once("did-finish-load", () => {
      setTimeout(async () => {
        // dev aid: PRINCIPAL_SCREENSHOT_DRAG="272:352,1019:919@300" drags x1 -> x2 at y (default 400); x:x clicks;
        // "w:x:y:dy" turns the mouse wheel at x,y; "j:<base64>" runs a script in the page
        const drags = (process.env.PRINCIPAL_SCREENSHOT_DRAG || "").split(",").filter(Boolean);
        if (drags.length) { // a hidden window swallows its first click; spend it on an empty spot (the margin around the columns)
          win.webContents.sendInputEvent({ type: "mouseDown", x: 4, y: 4, button: "left", clickCount: 1 });
          win.webContents.sendInputEvent({ type: "mouseUp", x: 4, y: 4, button: "left", clickCount: 1 });
          await new Promise((r) => setTimeout(r, 200));
        }
        for (const pair of drags) {
          if (pair.startsWith("j:")) { // "j:<base64>" runs that script in the page, in between clicks
            await win.webContents.executeJavaScript(Buffer.from(pair.slice(2), "base64").toString());
            await new Promise((r) => setTimeout(r, 300));
            continue;
          }
          if (pair.startsWith("w:")) { // "w:x:y:dy" scrolls the wheel there, in between clicks
            const [wx, wy, dy] = pair.slice(2).split(":").map(Number);
            win.webContents.sendInputEvent({ type: "mouseMove", x: wx, y: wy });
            await new Promise((r) => setTimeout(r, 100));
            for (let i = 0; i < 10; i++) {
              win.webContents.sendInputEvent({ type: "mouseWheel", x: wx, y: wy, deltaX: 0, deltaY: dy / 10 });
              await new Promise((r) => setTimeout(r, 30));
            }
            await new Promise((r) => setTimeout(r, 300));
            continue;
          }
          const [xs, ys] = pair.split("@");
          const [x1, x2] = xs.split(":").map(Number);
          const y = Number(ys || 400);
          const ev = (type, x) => win.webContents.sendInputEvent({
            type, x, y, button: "left", clickCount: 1, modifiers: type === "mouseMove" ? ["leftButtonDown"] : [],
          });
          ev("mouseDown", x1);
          for (let i = 1; i <= 10; i++) { ev("mouseMove", x1 + ((x2 - x1) * i) / 10); await new Promise((r) => setTimeout(r, 20)); }
          ev("mouseUp", x2);
          await new Promise((r) => setTimeout(r, 200));
        }
        // dev aid: PRINCIPAL_SCREENSHOT_HOVER="x,y" rests the mouse there (hover hints) before capturing
        if (process.env.PRINCIPAL_SCREENSHOT_HOVER) {
          const [hx, hy] = process.env.PRINCIPAL_SCREENSHOT_HOVER.split(",").map(Number);
          win.webContents.sendInputEvent({ type: "mouseMove", x: hx - 3, y: hy });
          win.webContents.sendInputEvent({ type: "mouseMove", x: hx, y: hy });
          await new Promise((r) => setTimeout(r, 1000));
        }
        // dev aid: PRINCIPAL_SCREENSHOT_TYPE="/us" types these characters into whatever has focus
        for (const ch of process.env.PRINCIPAL_SCREENSHOT_TYPE || "") {
          win.webContents.sendInputEvent({ type: "char", keyCode: ch });
          await new Promise((r) => setTimeout(r, 60));
        }
        if (process.env.PRINCIPAL_SCREENSHOT_TYPE) await new Promise((r) => setTimeout(r, 500));
        // dev aid: PRINCIPAL_SCREENSHOT_SCROLL="1200,400,-1500" scrolls at x,y by deltaY before capturing
        if (process.env.PRINCIPAL_SCREENSHOT_SCROLL) {
          const [x, y, dy] = process.env.PRINCIPAL_SCREENSHOT_SCROLL.split(",").map(Number);
          for (let i = 0; i < 10; i++) {
            win.webContents.sendInputEvent({ type: "mouseWheel", x, y, deltaX: 0, deltaY: dy / 10 });
            await new Promise((r) => setTimeout(r, 30));
          }
          await new Promise((r) => setTimeout(r, 300));
        }
        const img = await win.webContents.capturePage();
        fs.writeFileSync(SCREENSHOT, img.toPNG());
        app.quit();
      }, Number(process.env.PRINCIPAL_SCREENSHOT_DELAY || 4000));
    });
  }
}

function showWindow() {
  if (!win || win.isDestroyed()) return createWindow();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function createTray() {
  tray = new Tray(nativeImage.createFromPath(path.join(__dirname, "..", "build", "tray.png")));
  tray.setToolTip("Principal");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "显示 Principal", click: showWindow },
    { type: "separator" },
    { label: "退出", click: () => app.quit() },
  ]));
  // Left click toggles the window where the desktop reports clicks; right click always opens the menu.
  tray.on("click", () => (win && win.isVisible() && win.isFocused() ? win.hide() : showWindow()));
}

ipcMain.handle("core-info", () => coreReady);
ipcMain.on("win", (_e, action) => {
  if (!win) return;
  if (action === "minimize") win.minimize();
  else if (action === "toggle-maximize") win.isMaximized() ? win.unmaximize() : win.maximize();
  else if (action === "close") win.close(); // hides to the tray, like the old close button
});
// What waits for you (approvals, questions, failed turns): the tray icon gets a dot and says how many, the taskbar a
// count where the desktop shows one, and a new item is announced when the window is not in front.
const TRAY_ICON = path.join(__dirname, "..", "build", "tray.png");
let notice = null;
ipcMain.on("attention", (_e, a) => {
  const n = Math.max(0, Number(a && a.count) || 0);
  if (tray) {
    tray.setToolTip(n ? `Principal · ${n} 件事等你` : "Principal");
    const icon = n && a.icon ? nativeImage.createFromDataURL(a.icon) : nativeImage.createFromPath(TRAY_ICON);
    if (!icon.isEmpty()) tray.setImage(icon);
  }
  try { app.setBadgeCount(n); } catch { /* not every desktop has one */ }
  if (a && a.notice && !SCREENSHOT && Notification.isSupported() && !(win && win.isVisible() && win.isFocused())) {
    if (notice) notice.close();
    notice = new Notification({ title: a.notice.title, body: a.notice.body, icon: path.join(__dirname, "..", "build", "icon.png") });
    notice.on("click", () => { showWindow(); if (win) win.webContents.send("show", "need"); });
    notice.show();
  }
});
ipcMain.handle("relaunch", () => { app.relaunch(); app.quit(); }); // settings and updates take effect on a fresh start
ipcMain.handle("pick-folder", async () => {
  const r = await dialog.showOpenDialog(win, { title: "选择项目文件夹", defaultPath: path.join(app.getPath("home"), "Desktop"),
                                               properties: ["openDirectory"] });
  return r.canceled ? null : r.filePaths[0];
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", showWindow); // opening Principal again brings back the hidden window

  app.whenReady().then(async () => {
    if (process.env.PRINCIPAL_THEME) nativeTheme.themeSource = process.env.PRINCIPAL_THEME;
    coreReady = startCore()
      .then((info) => (coreInfo = info))
      .catch((e) => (coreInfo = { error: String(e.message || e) }));
    if (!SCREENSHOT) createTray();
    createWindow();
  });

  app.on("window-all-closed", () => app.quit());

  let stopping = false;
  app.on("before-quit", (e) => {
    quitting = true;
    if (stopping || !core) return;
    e.preventDefault();
    stopping = true;
    stopCore().finally(() => app.quit());
  });
}
