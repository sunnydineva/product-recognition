const API_PATH = /^\/api(?:\/|$)/;

function isBrowserPage(request) {
  const url = new URL(request.url);
  return (
    (request.method === "GET" || request.method === "HEAD") &&
    !API_PATH.test(url.pathname) &&
    (request.headers.get("Accept") || "").includes("text/html")
  );
}

function unavailablePage(request) {
  const html = `<!doctype html>
<html lang="bg">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#071522">
  <title>Временна пауза · StockVision</title>
  <style>
    :root {
      color-scheme: dark;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #071522;
      color: #eef6ff;
      font-synthesis: none;
      text-rendering: optimizeLegibility;
      -webkit-font-smoothing: antialiased;
      --muted: #9bb0c4;
      --line: rgba(165, 194, 219, .15);
      --blue: #70b8ff;
      --lime: #d7f36a;
    }
    * { box-sizing: border-box; }
    body {
      min-height: 100vh;
      margin: 0;
      display: grid;
      place-items: center;
      padding: 28px;
      overflow-x: hidden;
      background:
        radial-gradient(ellipse at 75% 22%, rgba(32, 99, 145, .24), transparent 36rem),
        radial-gradient(ellipse at 12% 100%, rgba(72, 117, 68, .12), transparent 34rem),
        #071522;
    }
    .shell { width: min(100%, 1080px); }
    .topline {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 20px;
      margin-bottom: clamp(52px, 11vh, 112px);
      color: var(--muted);
      font-size: .75rem;
      letter-spacing: .14em;
      text-transform: uppercase;
    }
    .brand { display: inline-flex; align-items: center; gap: 11px; color: #eef6ff; font-weight: 720; letter-spacing: .02em; text-transform: none; font-size: .95rem; }
    .brand-mark {
      display: grid;
      width: 34px;
      height: 34px;
      place-items: center;
      border: 1px solid rgba(112, 184, 255, .36);
      border-radius: 11px;
      color: var(--blue);
      background: rgba(112, 184, 255, .08);
    }
    .status { display: inline-flex; align-items: center; gap: 9px; }
    .status-dot { width: 7px; height: 7px; border-radius: 50%; background: #f2bf63; box-shadow: 0 0 0 5px rgba(242, 191, 99, .1); }
    main { display: grid; grid-template-columns: minmax(0, 1fr) minmax(250px, .82fr); align-items: center; gap: clamp(36px, 8vw, 112px); }
    .eyebrow { margin: 0 0 22px; color: var(--lime); font-size: .75rem; letter-spacing: .18em; text-transform: uppercase; }
    h1 { max-width: 650px; margin: 0; font-size: clamp(2.6rem, 7vw, 5.7rem); line-height: .98; letter-spacing: -.065em; font-weight: 620; }
    .copy { max-width: 470px; margin: 25px 0 0; color: var(--muted); font-size: clamp(1rem, 1.7vw, 1.12rem); line-height: 1.75; }
    .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin-top: 34px; }
    .button {
      min-height: 48px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 10px;
      padding: 0 19px;
      border: 1px solid rgba(112, 184, 255, .35);
      border-radius: 12px;
      color: #071522;
      background: var(--blue);
      font: inherit;
      font-size: .92rem;
      font-weight: 700;
      text-decoration: none;
      cursor: pointer;
      transition: transform .18s ease, background-color .18s ease;
    }
    .button:hover { transform: translateY(-2px); background: #91c8ff; }
    .button.secondary { color: #dceaf7; background: rgba(255,255,255,.035); border-color: var(--line); }
    .button.secondary:hover { background: rgba(255,255,255,.08); }
    :focus-visible { outline: 3px solid var(--lime); outline-offset: 4px; }
    .visual { position: relative; display: grid; min-height: 320px; place-items: center; isolation: isolate; }
    .orb {
      position: absolute;
      width: min(70vw, 310px);
      aspect-ratio: 1;
      border: 1px solid rgba(112, 184, 255, .19);
      border-radius: 50%;
      background: radial-gradient(circle at 38% 34%, rgba(84, 157, 212, .2), rgba(15, 44, 66, .16) 52%, transparent 70%);
      box-shadow: inset 0 0 50px rgba(112, 184, 255, .05), 0 0 90px rgba(35, 101, 148, .1);
      animation: breathe 5s ease-in-out infinite;
    }
    .orbit { position: absolute; width: min(84vw, 370px); aspect-ratio: 1; border: 1px solid rgba(155, 176, 196, .12); border-radius: 50%; transform: rotateX(68deg) rotate(-22deg); }
    .orbit::after { content: ""; position: absolute; top: 14%; left: 18%; width: 8px; height: 8px; border-radius: 50%; background: var(--lime); box-shadow: 0 0 20px rgba(215, 243, 106, .8); }
    .scan {
      position: relative;
      width: 146px;
      height: 146px;
      display: grid;
      place-items: center;
      border: 1px solid rgba(112, 184, 255, .3);
      border-radius: 36px;
      color: #a9d8ff;
      background: linear-gradient(145deg, rgba(112,184,255,.12), rgba(12,31,48,.75));
      box-shadow: 0 28px 80px rgba(0,0,0,.26), inset 0 1px rgba(255,255,255,.08);
      transform: rotate(-8deg);
    }
    .scan svg { width: 82px; height: 82px; }
    .scan-line { position: absolute; inset: 20px 11px auto; height: 1px; background: linear-gradient(90deg, transparent, var(--lime), transparent); box-shadow: 0 0 14px rgba(215,243,106,.7); animation: scan 3.4s ease-in-out infinite; }
    .foot { display: flex; justify-content: space-between; gap: 20px; margin-top: clamp(54px, 10vh, 96px); padding-top: 18px; border-top: 1px solid var(--line); color: #71899e; font-size: .78rem; }
    @keyframes breathe { 50% { transform: scale(1.045); opacity: .78; } }
    @keyframes scan { 0%, 100% { transform: translateY(0); opacity: .4; } 50% { transform: translateY(104px); opacity: 1; } }
    @media (max-width: 700px) {
      body { padding: 22px; }
      .topline { margin-bottom: 48px; }
      .topline .status { font-size: .64rem; letter-spacing: .08em; }
      main { grid-template-columns: 1fr; gap: 14px; }
      .visual { min-height: 245px; grid-row: 1; }
      .orb { width: 215px; }
      .orbit { width: 260px; }
      .scan { width: 112px; height: 112px; border-radius: 28px; }
      .scan svg { width: 65px; height: 65px; }
      .scan-line { inset: 15px 9px auto; }
      .foot { margin-top: 48px; font-size: .7rem; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { scroll-behavior: auto !important; animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="topline">
      <a class="brand" href="/" aria-label="StockVision — начало">
        <span class="brand-mark" aria-hidden="true">
          <svg width="24" height="24" viewBox="0 0 64 64" fill="none">
            <rect width="64" height="64" rx="14" fill="#152D45"/>
            <g stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M16 24v-5a3 3 0 0 1 3-3h5m16 0h5a3 3 0 0 1 3 3v5m0 16v5a3 3 0 0 1-3 3h-5m-16 0h-5a3 3 0 0 1-3-3v-5"/>
              <path d="M19 32s4.7-8 13-8 13 8 13 8-4.7 8-13 8-13-8-13-8Z"/>
              <circle cx="32" cy="32" r="3.5"/>
            </g>
          </svg>
        </span>
        StockVision
      </a>
      <span class="status"><span class="status-dot" aria-hidden="true"></span>Временна недостъпност</span>
    </header>
    <main>
      <section aria-labelledby="title">
        <p class="eyebrow">Системата си поема въздух</p>
        <h1 id="title">Ще се върнем след малко.</h1>
        <p class="copy">В момента StockVision не може да обслужи заявката. Данните ви не са засегнати — опитайте отново след кратко изчакване.</p>
        <div class="actions">
          <button class="button" type="button" onclick="location.reload()">
            Опитай отново
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 7v5h-5M4.9 9a7.5 7.5 0 0 1 12.6-2L20 12M4 17v-5h5m10.1 3a7.5 7.5 0 0 1-12.6 2L4 12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
          <a class="button secondary" href="/">Към началото</a>
        </div>
      </section>
      <div class="visual" aria-hidden="true">
        <div class="orb"></div><div class="orbit"></div>
        <div class="scan">
          <span class="scan-line"></span>
          <svg viewBox="0 0 88 88" fill="none">
            <path d="M18 31V21a3 3 0 0 1 3-3h10M57 18h10a3 3 0 0 1 3 3v10M70 57v10a3 3 0 0 1-3 3H57M31 70H21a3 3 0 0 1-3-3V57" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/>
            <path d="M28 52V42a16 16 0 0 1 32 0v10M35 54v-9M44 54V38M53 54V44" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/>
          </svg>
        </div>
      </div>
    </main>
    <footer class="foot"><span>StockVision · Интелигентно управление на наличности</span><span>HTTP 503</span></footer>
  </div>
</body>
</html>`;

  const body = request.method === "HEAD" ? null : html;
  return new Response(body, {
    status: 503,
    statusText: "Service Unavailable",
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store, no-cache, must-revalidate",
      "Retry-After": "60",
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer",
    },
  });
}

export default {
  async fetch(request) {
    try {
      const response = await fetch(request);
      if (response.status === 503 && isBrowserPage(request)) {
        return unavailablePage(request);
      }
      return response;
    } catch {
      if (isBrowserPage(request)) {
        return unavailablePage(request);
      }
      return Response.json(
        { detail: "Service Unavailable" },
        {
          status: 503,
          headers: {
            "Cache-Control": "no-store",
            "Retry-After": "60",
          },
        },
      );
    }
  },
};
