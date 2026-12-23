const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('desktop', { pickFolder: current => ipcRenderer.invoke('pick-folder', current) });
