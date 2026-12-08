// Service worker minimal : requis par Chrome pour proposer « Installer l'application ».
// Il ne met rien en cache : l'appli a besoin du PC en direct.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
