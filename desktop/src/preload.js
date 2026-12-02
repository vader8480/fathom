'use strict';

// Bridge for the local connect screen only. It is attached to the connect window, which never
// loads anything but connect.html; server pages get no preload at all, and the main process
// checks the sender of every call.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('fathomDesktop', {
  state: () => ipcRenderer.invoke('fathom:state'),
  connect: (address) => ipcRenderer.invoke('fathom:connect', String(address)),
  open: (url) => ipcRenderer.invoke('fathom:open', String(url)),
  forget: (url) => ipcRenderer.invoke('fathom:forget', String(url)),
});
