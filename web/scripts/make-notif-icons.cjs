// 휴대폰 알림 색 아이콘 만들기 (web/public/notif/*.png, 192×192)
// 둥근 색 바탕 + 앱 표시(icon-192.png 의 소 모양을 짙은 색으로). 서버 push.icon_path 와 이름이 맞아야 한다.
//   NODE_PATH=<playwright 가 있는 node_modules> node scripts/make-notif-icons.cjs
// 색: lime·lav·honey·red·gray (종류 색, globals.css 다크 토큰) + 전략 색(autotrade.COLORS, push.ICON_HEX)
/* eslint-disable @typescript-eslint/no-require-imports -- node 로 바로 돌리는 스크립트 (NODE_PATH 의 playwright) */
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const NAMED = { lime: "#B5E655", lav: "#C4B8FF", honey: "#F0A63A", red: "#F26D6D", gray: "#8B949E" };
const HEX = ["A99CF5", "3CC4B4", "F08A5D", "7EC8F2", "E3B341", "FF7AB8"]; // B5E655 은 lime 과 같아 따로 만들지 않음
const pub = path.join(__dirname, "..", "public");
const out = path.join(pub, "notif");

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const src = "data:image/png;base64," + fs.readFileSync(path.join(pub, "icon-192.png")).toString("base64");
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME, args: ["--no-sandbox"] } : {});
  const pg = await b.newPage();
  const jobs = [...Object.entries(NAMED), ...HEX.map((h) => [h, "#" + h])];
  for (const [name, color] of jobs) {
    const data = await pg.evaluate(
      async ({ src, color }) => {
        const img = new Image();
        img.src = src;
        await img.decode();
        const N = 192;
        // 소 모양 마스크: 원래 아이콘의 밝기 (검은 바탕은 투명, 주황 선은 진하게)
        const m = document.createElement("canvas");
        m.width = m.height = N;
        const mc = m.getContext("2d");
        mc.drawImage(img, 0, 0, N, N);
        const px = mc.getImageData(0, 0, N, N);
        for (let i = 0; i < px.data.length; i += 4) {
          const [r, g, bb] = [px.data[i], px.data[i + 1], px.data[i + 2]];
          const lum = Math.max(r, g, bb);
          const a = Math.max(0, Math.min(255, (lum - 70) * 1.6));
          px.data[i] = 16;
          px.data[i + 1] = 19;
          px.data[i + 2] = 26; // #10131A
          px.data[i + 3] = a;
        }
        mc.putImageData(px, 0, 0);
        const c = document.createElement("canvas");
        c.width = c.height = N;
        const ctx = c.getContext("2d");
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(N / 2, N / 2, N / 2, 0, Math.PI * 2);
        ctx.fill();
        ctx.drawImage(m, N * 0.12, N * 0.12, N * 0.76, N * 0.76);
        return c.toDataURL("image/png").split(",")[1];
      },
      { src, color },
    );
    fs.writeFileSync(path.join(out, `${name}.png`), Buffer.from(data, "base64"));
    console.log("notif/" + name + ".png");
  }
  await b.close();
})();
