const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("principal", {
  coreInfo: () => ipcRenderer.invoke("core-info"),
  onCoreExit: (cb) => ipcRenderer.on("core-exit", (_e, code) => cb(code)),
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  relaunch: () => ipcRenderer.invoke("relaunch"),
  attention: (a) => ipcRenderer.send("attention", a), // how many things wait for you; a notice for a new one
  onShow: (cb) => {                                   // you clicked that notice: go to what it is about
    const h = (_e, what) => cb(what);
    ipcRenderer.on("show", h);
    return () => ipcRenderer.removeListener("show", h);
  },
  win: { // the window buttons the APP draws itself (no system title bar)
    minimize: () => ipcRenderer.send("win", "minimize"),
    toggleMaximize: () => ipcRenderer.send("win", "toggle-maximize"),
    close: () => ipcRenderer.send("win", "close"),
    onState: (cb) => {
      const h = (_e, max) => cb(max);
      ipcRenderer.on("win-state", h);
      return () => ipcRenderer.removeListener("win-state", h);
    },
  },
});
