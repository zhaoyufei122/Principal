const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("principal", {
  coreInfo: () => ipcRenderer.invoke("core-info"),
  onCoreExit: (cb) => ipcRenderer.on("core-exit", (_e, code) => cb(code)),
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  relaunch: () => ipcRenderer.invoke("relaunch"),
});
