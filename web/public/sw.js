// 휴대폰 알림(웹 푸시) 받기. 화면 캐시는 하지 않는다.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

// 서버가 보낸 종류 색 아이콘(/notif/*.png)을 쓴다. 예전 서버는 icon 이 없어 앱 아이콘으로
self.addEventListener("push", (e) => {
  let d = {};
  try {
    d = e.data ? e.data.json() : {};
  } catch {
    d = { body: e.data ? e.data.text() : "" };
  }
  const icon = typeof d.icon === "string" && d.icon.startsWith("/notif/") ? d.icon : "/icon-192.png";
  e.waitUntil(
    self.registration.showNotification(d.title || "Autobull", {
      body: d.body || "",
      icon,
      tag: d.tag || undefined,
      renotify: !!d.tag,
      data: { tab: d.tab || "", link: d.link || (d.tab ? "#" + d.tab : ""), id: d.id || null },
    }),
  );
});

// 알림을 누르면 그 알림만 닫고 (다른 알림은 그대로) 해당 화면으로.
// 앱이 열려 있으면 그 창에 알려 이동 + 읽음 처리, 없으면 '/?n=<id>#<link>' 로 열어 앱이 처리한다.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const data = e.notification.data || {};
  const link = data.link || (data.tab ? "#" + data.tab : "");
  const id = data.id || null;
  e.waitUntil(
    (async () => {
      const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const w of wins) {
        w.postMessage({ type: "open-link", link, id, tab: data.tab || "" });
        return w.focus();
      }
      return self.clients.openWindow("/" + (id ? "?n=" + id : "") + (link.startsWith("#") ? link : ""));
    })(),
  );
});
