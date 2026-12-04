const API_PATH = /^\/api(?:\/|$)/;
const UI_PATH = /^\/api\/inventory\/ui(?:\/|$)/;

function isPage(request) {
    const {pathname} = new URL(request.url);

    return ["GET", "HEAD"].includes(request.method)
        && (!API_PATH.test(pathname) || UI_PATH.test(pathname))
        && (request.headers.get("Accept") || "").includes("text/html");
}

function page(request) {
    const html = `<!doctype html>
<html lang="bg">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="theme-color" content="#091522">
  <title>Временна пауза · StockVision</title>
  <style>
    :root{font-family:Inter,system-ui,-apple-system,"Segoe UI",sans-serif;color:#f1f7fc;background:#091522;color-scheme:dark}
    *{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
      background:radial-gradient(ellipse at 75% 30%,#153857 0,transparent 36rem),#091522}
    .wrap{width:min(100%,1040px)}header,footer{display:flex;align-items:center;justify-content:space-between;gap:16px}
    header{margin-bottom:clamp(48px,10vh,100px);color:#9cb1c4;font-size:.75rem;letter-spacing:.13em;text-transform:uppercase}
    .brand{display:flex;align-items:center;gap:10px;color:#f1f7fc;text-decoration:none;font-size:1rem;
      font-weight:700;letter-spacing:0;text-transform:none}.logo{display:grid;place-items:center;width:34px;height:34px;
      border:1px solid #477394;border-radius:11px;color:#8bc9ff;background:#112b40}
    .state{display:flex;align-items:center;gap:9px}.dot{width:7px;height:7px;border-radius:50%;background:#ffcb69;
      box-shadow:0 0 0 5px #ffcb691c}
    main{display:grid;grid-template-columns:1.1fr .9fr;align-items:center;gap:48px}
    .tag{color:#d8f27d;font-size:.73rem;letter-spacing:.18em;text-transform:uppercase}
    h1{max-width:620px;margin:18px 0;font-size:clamp(2.8rem,7vw,5.6rem);line-height:.98;letter-spacing:-.065em;font-weight:650}
    p{max-width:470px;color:#a6bacb;font-size:1.05rem;line-height:1.75}
    .actions{display:flex;flex-wrap:wrap;gap:12px;margin-top:30px}
    button,a.action{min-height:48px;display:inline-flex;align-items:center;justify-content:center;gap:9px;padding:0 18px;
      border:1px solid #477394;border-radius:12px;color:#f1f7fc;background:#122a3e;font:inherit;font-weight:650;
      text-decoration:none;cursor:pointer;transition:transform .18s,background .18s}
    button{color:#091522;background:#86c9ff;border-color:#86c9ff}
    button:hover,a.action:hover{transform:translateY(-2px);background:#a6d8ff}
    :focus-visible{outline:3px solid #d8f27d;outline-offset:4px}
    .art{position:relative;display:grid;place-items:center;min-height:300px;isolation:isolate}
    .ring{position:absolute;width:min(70vw,290px);aspect-ratio:1;border:1px solid #8bc9ff36;border-radius:50%;
      background:radial-gradient(circle at 35% 30%,#4a91c630,transparent 67%);animation:pulse 5s ease-in-out infinite}
    .orbit{position:absolute;width:min(82vw,360px);aspect-ratio:1;border:1px solid #9cb1c41c;border-radius:50%;
      transform:rotateX(68deg) rotate(-25deg)}.orbit:after{content:"";position:absolute;left:19%;top:12%;width:8px;
      height:8px;border-radius:50%;background:#d8f27d;box-shadow:0 0 18px #d8f27d}
    .tile{position:relative;display:grid;place-items:center;width:138px;height:138px;border:1px solid #8bc9ff55;
      border-radius:34px;background:linear-gradient(145deg,#244b68,#102438);box-shadow:0 28px 80px #0007;
      color:#a9d8ff;transform:rotate(-8deg)}
    .tile svg{width:78px;height:78px}.beam{position:absolute;top:17px;left:10px;right:10px;height:1px;
      background:linear-gradient(90deg,transparent,#d8f27d,transparent);animation:scan 3s ease-in-out infinite}
    footer{margin-top:clamp(48px,9vh,88px);padding-top:17px;border-top:1px solid #ffffff1b;color:#71899e;font-size:.75rem}
    @keyframes pulse{50%{transform:scale(1.05);opacity:.72}}@keyframes scan{50%{transform:translateY(100px)}}
    @media(max-width:680px){header{margin-bottom:38px;font-size:.62rem}.state{letter-spacing:.04em}
      main{grid-template-columns:1fr;gap:6px}.art{grid-row:1;min-height:230px}.ring{width:205px}.orbit{width:260px}
      .tile{width:108px;height:108px;border-radius:27px}.tile svg{width:62px;height:62px}
      footer{margin-top:42px;font-size:.68rem}}
    @media(prefers-reduced-motion:reduce){*,*:before,*:after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}}
  </style>
</head>
<body><div class="wrap">
  <header>
    <a class="brand" href="/" aria-label="StockVision — начало"><span class="logo" aria-hidden="true">
      <svg width="26" height="26" viewBox="0 0 64 64" fill="none">
        <rect width="64" height="64" rx="14" fill="#152D45"/>
        <g stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M16 24v-5a3 3 0 0 1 3-3h5m16 0h5a3 3 0 0 1 3 3v5m0 16v5a3 3 0 0 1-3 3h-5m-16 0h-5a3 3 0 0 1-3-3v-5"/>
          <path d="M19 32s4.7-8 13-8 13 8 13 8-4.7 8-13 8-13-8-13-8Z"/>
          <circle cx="32" cy="32" r="3.5"/>
        </g>
      </svg>   
    </span>StockVision</a>
    <span class="state"><i class="dot" aria-hidden="true"></i>Временна недостъпност</span>
  </header>
  <main>
    <section aria-labelledby="title">
      <span class="tag">Кратка техническа пауза</span>
      <h1 id="title">Връщаме се след малко.</h1>
      <p>В момента не можем да обслужим заявката. Данните ви не са засегнати — опитайте отново след кратко изчакване.</p>
      <div class="actions">
        <button type="button" onclick="location.reload()">Опитай отново
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 7v5h-5M5 9a7 7 0 0 1 13-2l2 5M4 17v-5h5m10 3a7 7 0 0 1-13 2l-2-5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
        <a class="action" href="/">Към началото</a>
      </div>
    </section>
    <div class="art" aria-hidden="true"><div class="ring"></div><div class="orbit"></div>
      <div class="tile"><i class="beam"></i><svg viewBox="0 0 88 88" fill="none">
        <path d="M18 31V21a3 3 0 0 1 3-3h10m26 0h10a3 3 0 0 1 3 3v10m0 26v10a3 3 0 0 1-3 3H57m-26 0H21a3 3 0 0 1-3-3V57" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/>
        <path d="M28 52V42a16 16 0 0 1 32 0v10m-25 2v-9m9 9V38m9 16v-9" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/>
      </svg></div>
    </div>
  </main>
  <footer><span>StockVision · Интелигентно управление на наличности</span><span>HTTP 503</span></footer>
</div></body></html>`;
    return new Response(request.method === "HEAD" ? null : html, {
        status: 503,
        headers: {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
            "Retry-After": "60",
            "X-Content-Type-Options": "nosniff",
        },
    });
}

export default {
    async fetch(request) {
        const url = new URL(request.url);

        // Preview the maintenance page on workers.dev.
        if (url.hostname.endsWith(".workers.dev")) {
            return page(request);
        }

        try {
            const response = await fetch(request);

            const unavailableStatuses = [502, 503, 504, 521, 522, 523, 524, 530];

            if (
                unavailableStatuses.includes(response.status)
                && isPage(request)
            ) {
                return page(request);
            }

            return response;

        } catch {
            if (isPage(request)) {
                return page(request);
            }

            return Response.json(
                {detail: "Service Unavailable"},
                {
                    status: 503,
                    headers: {
                        "Cache-Control": "no-store",
                        "Retry-After": "60",
                    },
                }
            );
        }
    },
};

