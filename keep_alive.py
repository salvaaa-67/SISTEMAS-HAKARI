from flask import Flask, render_template_string, jsonify, Response
from threading import Thread
import math
import os
import time


app = Flask(__name__)

start_time = time.time()
bot_instance = None
spotify_callback_handler = None


def format_uptime(seconds):
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    minutes = int((seconds % 3600) // 60)
    return f"{days}d {hours}h {minutes}min"


def get_ping():
    if bot_instance is not None:
        latency = bot_instance.latency
        if latency is not None and math.isfinite(latency):
            return round(latency * 1000)
    return None


def get_gateway_status(ping):
    if ping is None:
        return "INDISPONÍVEL", "gray"
    if ping < 150:
        return "RÁPIDA", "green"
    if ping < 300:
        return "ESTÁVEL", "yellow"
    return "LENTA", "red"


@app.route("/api/status")
def api_status():
    uptime = format_uptime(time.time() - start_time)
    ping = get_ping()
    status, css_class = get_gateway_status(ping)

    return jsonify({
        "uptime": uptime,
        "ping": ping if ping is not None else "---",
        "gateway_status": status,
        "gateway_class": css_class,
        "port": os.getenv("PORT", "5000")
    })


@app.route("/.well-known/discord")
def discord_verification():
    return Response(
        "dh=7e73004dbea1119bb0426fe2e063260b2b93c1f4",
        mimetype="text/plain"
    )


@app.route("/spotify/callback")
def spotify_callback():
    if spotify_callback_handler is None:
        return "A integração Spotify ainda não está disponível.", 503
    return spotify_callback_handler()


@app.route("/")
def home():
    html = r"""
<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#05060f">
<title>HAKARI · Painel</title>
<link rel="icon" href="data:image/jpeg;base64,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">
<style>
:root{--bg:#05060f;--line:rgba(150,135,255,.14);--tx:#f0f0ff;--mut:#8c8fb5;--pu:#8b6cf0;--pu2:#b6a4ff;--bl:#5b7cff;--cy:#62c3ee;--ok:#5fd8a0;--wn:#e8c46c;--er:#ff7b91}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{color:var(--tx);font:13px/1.45 "Segoe UI",Inter,system-ui,Arial,sans-serif;-webkit-font-smoothing:antialiased;background:radial-gradient(circle at 72% -8%,rgba(115,80,235,.26),transparent 42%),radial-gradient(circle at 0 100%,rgba(60,90,235,.18),transparent 40%),var(--bg)}
button,input{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--pu2);outline-offset:2px}
.shell{display:grid;grid-template-columns:68px 1fr;max-width:1340px;min-height:calc(100vh - 36px);margin:18px auto;border:1px solid var(--line);border-radius:24px;background:linear-gradient(160deg,rgba(20,19,48,.92),rgba(8,9,22,.96));box-shadow:0 30px 90px rgba(0,0,0,.55),inset 0 1px 0 rgba(255,255,255,.04)}
.side{display:flex;flex-direction:column;align-items:center;gap:8px;padding:18px 0;border-right:1px solid var(--line)}
.logo{width:36px;height:36px;margin-bottom:16px;border-radius:11px;display:grid;place-items:center;font-weight:800;color:#fff;background:linear-gradient(145deg,var(--pu),var(--bl));box-shadow:0 0 20px rgba(120,95,245,.5)}
.nav{display:grid;gap:8px}
.nav a{position:relative;width:42px;height:42px;display:grid;place-items:center;border-radius:12px;color:#7a7da8;transition:.2s}
.nav a svg{width:19px;height:19px}
.nav a:hover{color:#fff;background:rgba(139,108,240,.12)}
.nav a.on{color:#fff;background:linear-gradient(145deg,#7a62f0,#4f52c8);box-shadow:0 0 22px rgba(125,95,245,.55)}
.nav a::after{content:attr(data-l);position:absolute;left:54px;padding:5px 10px;border-radius:8px;border:1px solid var(--line);background:#14163a;color:var(--tx);font-size:12px;white-space:nowrap;opacity:0;pointer-events:none;transform:translateX(-4px);transition:.18s;z-index:9}
.nav a:hover::after,.nav a:focus-visible::after{opacity:1;transform:none}
.sb-end{margin-top:auto;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;color:var(--pu2);border:1px solid var(--line);background:rgba(139,108,240,.12)}
.main{padding:16px 22px 26px;min-width:0}
.top{display:flex;align-items:center;gap:16px;margin-bottom:16px}
.top h1{margin:0;font-size:16px;font-weight:650;white-space:nowrap}
.search{flex:1;max-width:430px;height:38px;display:flex;align-items:center;gap:9px;padding:0 13px;border:1px solid var(--line);border-radius:11px;background:rgba(12,13,34,.8);color:var(--mut);cursor:pointer;text-align:left}
.search:hover{border-color:rgba(165,145,255,.4)}
.search svg{width:15px;height:15px;flex:none}
.search kbd{margin-left:auto;padding:0 6px;border:1px solid var(--line);border-radius:5px;font-size:10px}
.tr{margin-left:auto;display:flex;align-items:center;gap:14px}
.pill{display:flex;align-items:center;gap:7px;padding:5px 11px;border:1px solid var(--line);border-radius:99px;font-size:12px;color:var(--mut);background:rgba(12,13,34,.8)}
.dot{width:8px;height:8px;border-radius:50%;background:var(--mut)}
.s-ok .dot{background:var(--ok);box-shadow:0 0 10px var(--ok)}.s-wn .dot{background:var(--wn)}.s-er .dot{background:var(--er);box-shadow:0 0 10px var(--er)}
.ico{width:18px;height:18px;color:var(--mut)}
.av{width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:12px;background:linear-gradient(145deg,#c9a56e,#7b5fe0);border:2px solid #2a2c5e}
.logo,.av{overflow:hidden;padding:0;background:#f4f4fb}.logo img,.av img{width:100%;height:100%;object-fit:cover;display:block}
.page{display:none}.page.on{display:block;animation:in .3s ease}
@keyframes in{from{opacity:0;transform:translateY(6px)}}
.grid{display:grid;gap:13px;margin-bottom:13px}
.r1{grid-template-columns:repeat(4,1fr)}.r2{grid-template-columns:3fr 1fr}.r3{grid-template-columns:1.3fr 1fr 1.3fr}.c2{grid-template-columns:1.6fr 1fr}.c3{grid-template-columns:repeat(3,1fr)}
.card{position:relative;min-width:0;overflow:hidden;padding:14px 15px;border:1px solid var(--line);border-radius:14px;background:linear-gradient(160deg,rgba(34,30,76,.62),rgba(14,16,38,.85));transition:border-color .25s,box-shadow .25s,transform .25s}
.card:hover{transform:translateY(-2px);border-color:rgba(170,150,255,.5);box-shadow:0 0 0 1px rgba(150,125,255,.15),0 0 30px rgba(120,90,255,.2)}
.ch{display:flex;justify-content:space-between;align-items:center;font-size:12px;color:#cfd0ee;font-weight:600}
.ch em{font-style:normal;color:var(--mut);font-weight:400;letter-spacing:2px}
.sub{color:var(--mut);font-size:11px;font-weight:400}
.m{height:122px}
.val{margin-top:8px;font-size:23px;font-weight:750;letter-spacing:-.5px;line-height:1.1;font-variant-numeric:tabular-nums}
.hint{margin-top:5px;color:var(--mut);font-size:11px}
.spark{position:absolute;left:0;right:0;bottom:0;width:100%;height:58px}
.m .spark{opacity:.95}
.dim{opacity:.35}
.bars{position:absolute;left:15px;right:15px;bottom:12px;height:50px;display:flex;align-items:flex-end;gap:5px}
.bars i,.tb i{flex:1;border-radius:3px 3px 0 0;background:linear-gradient(180deg,#a58bff,#4e62d8)}
.gauge{display:block;margin:2px auto 0;width:150px}
.gv{position:absolute;left:0;right:0;top:62px;text-align:center;font-size:21px;font-weight:750}
.gv small{display:block;font-size:10px;color:var(--mut);font-weight:400}
.big{height:268px}.big svg{width:100%;height:auto;display:block;margin-top:6px}
.big text,.chartbox text{fill:var(--mut);font-size:9px}
.lg{display:flex;gap:12px;font-size:11px;color:var(--mut)}
.lg i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}
.donut{height:268px}.donut svg{width:150px;display:block;margin:6px auto}
.dl{display:grid;gap:6px;font-size:11px;color:var(--mut)}
.dl div{display:flex;align-items:center;gap:7px}.dl i{width:8px;height:8px;border-radius:50%}.dl b{margin-left:auto;color:var(--tx)}
.s3{height:200px}
.pr{display:grid;grid-template-columns:78px 1fr 44px;align-items:center;gap:10px;margin-top:11px;font-size:11px;color:#b6b8d8}
.pr.h{color:var(--mut);margin-top:12px;font-size:10px}
.trk{height:5px;border-radius:9px;background:#232650;overflow:hidden}.trk i{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#6f58e8,#a891ff)}
.sd{display:flex;gap:3px;justify-content:flex-end}.sd i{width:6px;height:6px;border-radius:50%;background:#2b2e5c}.sd i.on{background:var(--pu2);box-shadow:0 0 6px var(--pu)}
.tb{position:absolute;left:15px;right:15px;bottom:14px;height:118px;display:flex;align-items:flex-end;gap:7px;border-bottom:1px solid var(--line)}
#map{position:absolute;inset:34px 12px 8px;display:flex;flex-direction:column}#map svg{flex:1;min-height:0;width:100%}
.mlg{display:flex;justify-content:center;gap:16px;padding-top:4px;font-size:10px;color:var(--mut)}.mlg i{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:5px}
.flow{animation:flow 2.4s linear infinite}@keyframes flow{to{stroke-dashoffset:-5.2}}
.pulse{animation:pl 2.4s ease-in-out infinite}@keyframes pl{50%{opacity:.35}}
.empty{display:grid;place-items:center;height:190px;color:var(--mut);text-align:center}
.sys{display:grid;gap:12px}.sys .h2{display:flex;justify-content:space-between;align-items:center}
.sys code{font:600 14px ui-monospace,Consolas,monospace}
.tag{padding:2px 9px;border-radius:99px;font-size:11px;background:rgba(95,216,160,.12);color:var(--ok)}
.q{width:100%;height:42px;padding:0 14px;border:1px solid var(--line);border-radius:11px;background:rgba(12,13,34,.8);outline:none}
.q:focus{border-color:var(--pu)}
table{width:100%;border-collapse:collapse;margin-top:8px}
th,td{padding:11px 8px;text-align:left;border-bottom:1px solid var(--line)}th{color:var(--mut);font-weight:600;font-size:11px}
td code{padding:2px 8px;border-radius:6px;background:rgba(139,108,240,.14);color:var(--pu2);font:12px ui-monospace,Consolas,monospace}
.kv{display:grid;grid-template-columns:140px 1fr;gap:10px 16px;margin-top:12px}.kv dt{color:var(--mut)}.kv dd{margin:0;font-variant-numeric:tabular-nums}
.log{list-style:none;margin:12px 0 0;padding:0;display:grid;gap:10px;max-height:240px;overflow:auto}.log li{display:flex;gap:10px}.log time{color:var(--mut)}.log i{flex:none;width:8px;height:8px;margin-top:6px;border-radius:50%}
.btn{height:34px;padding:0 14px;margin-top:14px;border:1px solid var(--line);border-radius:9px;background:rgba(139,108,240,.14);cursor:pointer}.btn:hover{background:rgba(139,108,240,.28)}
.pal{position:fixed;inset:0;z-index:50;display:none;place-items:start center;padding-top:14vh;background:rgba(3,4,12,.65);backdrop-filter:blur(5px)}.pal.on{display:grid}
.pal>div{width:min(500px,92vw);padding:10px;border:1px solid var(--line);border-radius:14px;background:#12142f}
.pal a{display:block;padding:10px 12px;border-radius:8px;color:var(--tx);text-decoration:none}.pal a.sel,.pal a:hover{background:rgba(139,108,240,.22)}
.toast{position:fixed;right:20px;bottom:20px;z-index:60;padding:12px 16px;border:1px solid var(--line);border-radius:11px;background:#1a1c42;box-shadow:0 12px 30px rgba(0,0,0,.4);transform:translateY(20px);opacity:0;pointer-events:none;transition:.25s}.toast.on{transform:none;opacity:1}
/* animações da dashboard principal */
#p-dashboard.on .card{animation:rise .7s cubic-bezier(.2,.7,.2,1) backwards;animation-delay:calc(var(--i,0)*70ms)}
@keyframes rise{from{opacity:0;transform:translateY(16px) scale(.985)}}
.s-ok .dot{animation:pd 2.2s ease-out infinite}
@keyframes pd{0%{box-shadow:0 0 0 0 rgba(95,216,160,.6)}70%,100%{box-shadow:0 0 0 9px rgba(95,216,160,0)}}
.draw .spark{animation:wipe 1.3s cubic-bezier(.3,.7,.2,1) both}
@keyframes wipe{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0)}}
.bars.draw i,.tb.draw i{transform-origin:bottom;animation:bar .8s cubic-bezier(.2,.8,.2,1) backwards;animation-delay:calc(var(--k,0)*45ms + .25s)}
@keyframes bar{from{transform:scaleY(0);opacity:.3}}
.draw .ln{stroke-dasharray:1;animation:dl 1.8s cubic-bezier(.4,.1,.2,1) both}
@keyframes dl{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
.draw .ar{animation:fd 1.2s .5s ease backwards}
@keyframes fd{from{opacity:0}}
.draw .pt{transform-box:fill-box;transform-origin:center;animation:pop .5s 1.5s cubic-bezier(.3,1.6,.5,1) backwards}
@keyframes pop{from{opacity:0;transform:scale(0)}}
.draw .gp{animation:gpd 1.4s cubic-bezier(.3,.7,.2,1) backwards}
@keyframes gpd{from{stroke-dasharray:0 100}}
.draw .sg{animation:sgd 1s ease backwards}
@keyframes sgd{from{opacity:0;stroke-width:3}}
.gs{grid-template-columns:repeat(auto-fill,minmax(210px,1fr))}
.sf{display:flex;align-items:center;gap:11px;padding:13px 14px}
.sf code,.pl{font:600 13px ui-monospace,Consolas,monospace;color:#d6d7f2}
.fi{flex:none;width:30px;height:30px;display:grid;place-items:center;border-radius:9px;background:rgba(139,108,240,.16);color:var(--pu2)}
.pl{display:flex;align-items:center;gap:10px;margin-top:10px;font-weight:500;font-size:12px}.pl .fi{width:24px;height:24px;border-radius:7px}.pl .fi svg{width:13px;height:13px}
.more{display:inline-block;margin-top:12px;color:var(--pu2);font-size:12px;text-decoration:none}.more:hover{text-decoration:underline}
td:first-child{white-space:nowrap}
@media(max-width:1050px){.r1{grid-template-columns:1fr 1fr}.r2,.r3,.c2,.c3{grid-template-columns:1fr}.donut{height:auto;padding-bottom:16px}.s3{height:210px}}
@media(max-width:680px){
body{background-attachment:fixed}
.shell{display:block;margin:0;border:0;border-radius:0;min-height:100vh}
.side{position:fixed;z-index:30;left:10px;right:10px;bottom:max(10px,env(safe-area-inset-bottom));flex-direction:row;justify-content:center;padding:7px;border:1px solid var(--line);border-radius:16px;background:rgba(10,11,28,.96)}
.logo,.sb-end{display:none}.nav{display:flex;gap:6px}.nav a::after{display:none}
.main{padding:14px 14px 96px}.search{display:none}.top h1{font-size:15px}.pill span:last-child{display:none}.ico{display:none}
.r1{gap:10px}.val{font-size:19px}.kv{grid-template-columns:110px 1fr}
}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
</head>
<body>
<div class="shell">
<aside class="side">
  <div class="logo" aria-label="HAKARI"><img src="data:image/jpeg;base64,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" alt="Hakari"></div>
  <nav class="nav" id="nav" aria-label="Navegação principal"></nav>
  <div class="sb-end" title="Sessão ativa"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3v8M6.5 6.5a8 8 0 1011 0"/></svg></div>
</aside>
<main class="main">
<header class="top">
  <h1 id="title">Dashboard principal</h1>
  <button class="search" id="open-pal" aria-label="Busca rápida"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="6"/><path d="M16 16l4 4"/></svg>Buscar seção…<kbd>Ctrl K</kbd></button>
  <div class="tr">
    <div class="pill s-wn" id="conn"><span class="dot"></span><span id="conn-t">Conectando…</span></div>
    <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/></svg>
    <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M18 16H6l2-2V9a4 4 0 018 0v5l2 2zM10 19h4"/></svg>
    <div class="av"><img src="data:image/jpeg;base64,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" alt="Perfil Hakari"></div>
  </div>
</header>

<section class="page on" id="p-dashboard">
  <div class="grid r1">
    <div class="card m"><div class="ch">Tempo de atividade<em>···</em></div><div class="val" id="uptime">--</div><div class="hint"><span class="dot" style="display:inline-block;margin-right:6px;background:var(--ok)"></span>Servidor ativo</div><div id="m1"></div></div>
    <div class="card m"><div class="ch">Status do gateway<em>···</em></div><div class="val" id="gateway">--</div><div class="hint" id="gw-d">Aguardando conexão</div><div id="m2"></div></div>
    <div class="card m"><div class="ch">Latência<em>···</em></div><div class="val" id="ping">--</div><div class="hint">Discord WebSocket · média <span id="ping-avg">--</span></div><div class="bars" id="m3"></div></div>
    <div class="card m"><div class="ch">Disponibilidade<em>···</em></div><div id="gauge"></div></div>
  </div>
  <div class="grid r2">
    <div class="card big"><div class="ch">Visão geral da atividade<span class="lg"><span><i style="background:#62c3ee"></i>Discord</span><span><i style="background:#a58bff"></i>API</span></span></div><div id="chart-main"></div></div>
    <div class="card donut"><div class="ch">Distribuição da latência<em>···</em></div><div id="donut1"></div></div>
  </div>
  <div class="grid r3">
    <div class="card s3"><div class="ch">Sistemas<span class="sub" id="sys-n"></span></div><div id="proj"></div></div>
    <div class="card s3"><div class="ch">Pulso das verificações<span class="sub">Últimas 12</span></div><div class="tb" id="tb"></div></div>
    <div class="card s3"><div class="ch">Localização dos usuários<span class="sub">Ilustração</span></div><div id="map"></div></div>
  </div>
</section>

<section class="page" id="p-sistemas">
  <input class="q" id="sys-q" placeholder="Buscar sistema" aria-label="Buscar sistema">
  <div class="hint" id="sys-count" style="margin:8px 2px 12px"></div>
  <div class="grid gs" id="sys-list"></div>
</section>

<section class="page" id="p-comandos">
  <input class="q" id="cmd-q" placeholder="Buscar comando ou descrição" aria-label="Buscar comando">
  <div class="hint" id="cmd-n" style="margin:8px 2px 0"></div>
  <div class="card" style="margin-top:13px;overflow:auto"><table><thead><tr><th>Comando</th><th>Descrição</th></tr></thead><tbody id="cmd-body"></tbody></table><div class="empty" id="cmd-empty" style="display:none;height:90px">Nenhum comando encontrado. Tente outro termo.</div></div>
</section>

<section class="page" id="p-analiticas">
  <div class="grid r1">
    <div class="card"><div class="ch">Latência mínima</div><div class="val" id="a-min">--</div></div>
    <div class="card"><div class="ch">Latência média</div><div class="val" id="a-avg">--</div></div>
    <div class="card"><div class="ch">Latência máxima</div><div class="val" id="a-max">--</div></div>
    <div class="card"><div class="ch">Percentil 95</div><div class="val" id="a-p95">--</div></div>
  </div>
  <div class="grid c2">
    <div class="card big"><div class="ch">Tempo de resposta da API<span class="sub">ms por verificação</span></div><div id="chart-rt"></div></div>
    <div class="card donut"><div class="ch">Distribuição da latência</div><div id="donut2"></div></div>
  </div>
</section>

<section class="page" id="p-infra">
  <div class="grid c3">
    <div class="card"><div class="ch">Servidor</div><dl class="kv">
      <dt>Endpoint</dt><dd id="i-ep"></dd><dt>Porta</dt><dd id="i-port">--</dd><dt>Atividade</dt><dd id="i-up">--</dd>
      <dt>Gateway</dt><dd id="i-gw">--</dd><dt>Latência</dt><dd id="i-ping">--</dd><dt>Resposta da API</dt><dd id="i-rt">--</dd></dl></div>
    <div class="card"><div class="ch">Sessão do painel</div><dl class="kv">
      <dt>Verificações</dt><dd id="i-chk">0</dd><dt>Falhas</dt><dd id="i-fail">0</dd><dt>Intervalo</dt><dd>5 segundos</dd><dt>Última resposta</dt><dd id="i-last">--</dd></dl>
      <button class="btn" id="refresh">Verificar agora</button></div>
    <div class="card"><div class="ch">Eventos recentes</div><ul class="log" id="log"></ul></div>
  </div>
</section>
</main>
</div>
<div class="pal" id="pal"><div><input class="q" id="pal-q" placeholder="Para onde ir?" aria-label="Buscar seção"><div id="pal-list" style="margin-top:8px"></div></div></div>
<div class="toast" id="toast" role="status"></div>

<script>
const $=id=>document.getElementById(id);
const IC={dashboard:'<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
sistemas:'<path d="M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5"/>',
comandos:'<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M7 10l3 2-3 2M13 15h4"/>',
analiticas:'<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
infra:'<rect x="3" y="4" width="18" height="6" rx="2"/><rect x="3" y="14" width="18" height="6" rx="2"/><path d="M7 7h.01M7 17h.01"/>'};
const PAGES=[{id:"dashboard",name:"Dashboard principal"},{id:"sistemas",name:"Sistemas"},{id:"comandos",name:"Comandos"},{id:"analiticas",name:"Analíticas"},{id:"infra",name:"Infraestrutura"}];
const pageEl=id=>$(id==="infra"?"p-infra":"p-"+id);

/* Edite aqui seus sistemas e comandos */
const SYSTEMS=["admin.py","afk.py","anti_raid.py","armadilha.py","boost.py","components_v2.py","database.py","ia_audio.py","insta.py","lembretes.py","levels.py","menu.py","musica.py","quotes.py","relacionamento.py","resenha.py","roblox.py","segurança.py","spotify.py","tellonym.py","ticket.py","tomate.py","utilidades.py","verificar.py","welcome.py"];
const COMMANDS=[["/acao","Faz um gesto carinhoso com seu cônjuge"],["/addcargo","Adiciona um cargo a um membro"],["/addemoji","Adiciona um emoji ao servidor"],["/addsticker","Adiciona um sticker ao servidor"],["/adicionar_xp","Adiciona XP a um membro (Administradores)"],["/adv","Adverte um membro"],["/advrm","Remove uma advertência de um membro"],["/afk","Define seu status como ausente (AFK)."],["/ajuda","Exibe todos os comandos separados por categoria"],["/anti-raid","Ativa ou desativa o backup e a proteção contra raids"],["/antiraid_atualizar","Atualiza o backup de canais e dados do servidor sem duplicá-los"],["/ausencia_painel","Publica o painel de registro de ausência da equipe."],["/autofix","Verifica e tenta recuperar o player de música"],["/autorole ativar","Ativa o cargo automático para novos membros"],["/autorole desativar","Desativa o cargo automático para novos membros"],["/ban","Bane um membro"],["/bantempo","Bane um membro por tempo determinado"],["/bloquear_tomates","Bloqueia tomates nas mensagens do dono do servidor e do dono do bot"],["/boasvindas","Mostra uma prévia privada da mensagem de boas-vindas"],["/boosters","Lista os membros que estão impulsionando o servidor."],["/casar","Casa com alguém do servidor"],["/ccall","Abre o painel para configurar sua call de família."],["/channelinfo","Mostra informações do canal selecionado ou atual."],["/definir lembrete","Define um lembrete para uma data e horário"],["/divorciar","Encerra seu casamento registrado"],["/gcasamento","Mostra os pontos e cooldowns do seu casamento"],["/importar playlist","Importa uma playlist externa (SoundCloud, Deezer, Spotify, etc.)"],["/infoban","Mostra informações do banimento de um usuário"],["/infoplayer","Mostra informações e comandos do player de música"],["/kick","Expulsa um membro"],["/leave","Desconecta do canal de voz"],["/lock","Bloqueia mensagens de @everyone neste canal"],["/loop","Deixa a música atual em loop, até rodar o comando de novo"],["/membercount","Mostra quantos membros e bots há no servidor."],["/menu_admin","Abre o menu administrativo do servidor"],["/menu_dev","Abre o menu exclusivo do desenvolvedor"],["/menu_sync","Atualiza os comandos globais do bot"],["/menu","Abre o painel avançado de configuração do servidor"],["/mute","Muta um membro"],["/mutecall","Silencia um membro na chamada de voz"],["/nukechat","Recria o canal após confirmação"],["/pause","Pausa a música atual"],["/ping","Exibe a latência da API do Discord"],["/play","Toca uma música"],["/postar_tellonym","Publica o painel para enviar Tellonyms."],["/queue","Mostra a fila de músicas"],["/rank","Veja o seu nível ou o de outro membro"],["/remover_xp","Remove XP de um membro (Administradores)"],["/reset","Reseta TODO o XP de TODOS os membros do servidor (Administradores)"],["/resume","Retoma a música pausada"],["/robloxavatar","Publica o avatar de um usuário Roblox no canal configurado"],["/roleta","Escolhe aleatoriamente entre 1 e 20 opções"],["/serverinfo","Exibe informações do servidor"],["/serverinvite","Mostra o convite mais usado do servidor"],["/ship","Calcula a compatibilidade de duas pessoas"],["/skip","Pula para a próxima música"],["/spotify","Abre o painel para conectar e controlar sua conta Spotify"],["/stats","Mostra estatísticas do bot e do servidor."],["/stop","Para a música e limpa a fila"],["/suggestion","Recebe uma sugestão para começar a participar do servidor."],["/ticket painel","Publica o painel de abertura de tickets"],["/tomate","Lança um tomate em uma mensagem aleatória ou em alguém específico"],["/top","Veja o ranking de XP do servidor"]].map(([c,d])=>({c,d}));

const S={samples:[],events:[],checks:0,fails:0,state:null,data:null};
const fmtT=d=>d.toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
const num=v=>{const n=Number(v);return isFinite(n)&&v!=="---"&&v!==null&&v!==""?n:null};
const DEMO=[3,5,4,7,6,9,8,11];let gid=0;

/* navegação */
$("nav").innerHTML=PAGES.map(p=>`<a href="#${p.id}" data-id="${p.id}" data-l="${p.name}" aria-label="${p.name}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${IC[p.id]}</svg></a>`).join("");
function go(){
  const id=PAGES.some(p=>p.id===location.hash.slice(1))?location.hash.slice(1):"dashboard";
  document.querySelectorAll(".page").forEach(e=>e.classList.remove("on"));pageEl(id).classList.add("on");
  document.querySelectorAll(".nav a").forEach(a=>a.classList.toggle("on",a.dataset.id===id));
  $("title").textContent=PAGES.find(p=>p.id===id).name;document.title="HAKARI · "+$("title").textContent;
}
addEventListener("hashchange",go);

/* busca rápida */
let sel=0;
function palRender(){const q=$("pal-q").value.toLowerCase(),r=PAGES.filter(p=>p.name.toLowerCase().includes(q));sel=Math.min(sel,Math.max(r.length-1,0));
 $("pal-list").innerHTML=r.map((p,i)=>`<a href="#${p.id}" class="${i===sel?"sel":""}">${p.name}</a>`).join("")||'<div class="hint" style="padding:10px">Nada encontrado.</div>'}
function palOpen(o){$("pal").classList.toggle("on",o);if(o){$("pal-q").value="";sel=0;palRender();$("pal-q").focus()}}
$("open-pal").onclick=()=>palOpen(true);
$("pal").onclick=e=>{if(e.target.id==="pal"||e.target.tagName==="A")palOpen(false)};
$("pal-q").oninput=()=>{sel=0;palRender()};
addEventListener("keydown",e=>{
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){e.preventDefault();palOpen(!$("pal").classList.contains("on"))}
 if(e.key==="Escape")palOpen(false);
 if($("pal").classList.contains("on")){const L=$("pal-list").querySelectorAll("a"),n=L.length;
  if(e.key==="ArrowDown"&&n){sel=(sel+1)%n;palRender()}if(e.key==="ArrowUp"&&n){sel=(sel-1+n)%n;palRender()}
  if(e.key==="Enter"&&L[sel]){location.hash=L[sel].getAttribute("href");palOpen(false)}}
});

/* sistemas e comandos */
$("sys-n").textContent=SYSTEMS.length+" arquivos";
const FI='<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8l-5-5zM14 3v5h5M9 13l-2 2 2 2M15 13l2 2-2 2"/></svg>';
$("proj").innerHTML=SYSTEMS.slice(0,5).map(s=>`<div class="pl"><span class="fi">${FI}</span>${s}</div>`).join("")+`<a class="more" href="#sistemas">Ver todos (${SYSTEMS.length})</a>`;
function sysRender(){const q=$("sys-q").value.toLowerCase(),r=SYSTEMS.filter(s=>s.toLowerCase().includes(q));
 $("sys-list").innerHTML=r.map(s=>`<div class="card sf"><span class="fi">${FI}</span><code>${s}</code></div>`).join("")||'<div class="empty" style="grid-column:1/-1;height:90px">Nenhum sistema encontrado. Tente outro termo.</div>';
 $("sys-count").textContent=r.length+" de "+SYSTEMS.length+" sistemas"}
$("sys-q").oninput=sysRender;sysRender();
function cmds(){const q=$("cmd-q").value.toLowerCase(),r=COMMANDS.filter(c=>(c.c+c.d).toLowerCase().includes(q));
 $("cmd-body").innerHTML=r.map(c=>`<tr><td><code>${c.c}</code></td><td>${c.d}</td></tr>`).join("");$("cmd-empty").style.display=r.length?"none":"grid";
 $("cmd-n").textContent=r.length+" de "+COMMANDS.length+" comandos"}
$("cmd-q").oninput=cmds;cmds();

/* mapa-múndi em grade de pontos: usuários no Brasil, servidor nos EUA */
(function(){
 const D="0000000000be03fe00000000000000000000|0000000035f7ffff80000016000600000000|00000011278fffff00024000000000000000|0000007ebf007fff80000001001ff801e000|000003c48b003ffa0000000408fffff08000|01f8003e67703ff8000070011bffffffff00|c3ffffd6fe5c0fe00003ff0ffbffffffffff|27fffffff87a1f01e007bcffffffffffffff|03ffffffe0080e00001effffffffffffffff|07fbffffc0700200013e4ffffffffffffc40|00601fffe07e000000073fffffffffff0180|00001ffffe7f00000218fffffffffffc0380|000007fffeffc0000fbfffffffffffff8200|000007fffffd0000027fffffffffffff4000|000003fffffcc00001ffffffffffffff0000|000003ffffff000000fff7e7fffffffe0000|000003fffff000000f8de067fffffff8c000|000003ffffc000000f12dff7ffffff608000|000001ffff8000000f041ff3ffffff100000|000000ffff80000003f067ffffffff170000|0000007fff0000000ffc83ffffffff180000|0000001ff20000000fffffffffffff800000|0000002f810000001ffffbf7ffffff000000|00000017800000003ffffdfa9fffff000000|00000003830000007ffffcff0ffffc000000|00000003884000003ffffeff07e7e0000000|00000001f80000003ffffe7c0783e0800000|000000001c0000027fffff780301f0800000|00000000060000007fffffc00301f0800000|00000000023f00003ffffff0030120400000|00000000017f00001ffffff0008000200000|00000000007fe0000f3fffe0000283000000|00000000007ff000000fffe0000106000000|0000000000fff000000fff8000008e000000|0000000000fffc00000fff000000ce810000|0000000001ffff800007ff0000004001c000|0000000000ffffc00007ff0000001801e000|00000000007fffc00007ff00000000401000|00000000007fff800007ff000000000c0000|00000000003fff000007ff100000002c4000|00000000001fff000007fe300000007fc000|00000000000fff000007fc30000000ffe000|00000000000ffe000003fc60000003fff000|00000000000ff8000003fc20000007fff800|00000000000ff8000003f800000003fff800|00000000001ff0000001f000000003fff800|00000000001fe0000001f000000003e7f800|00000000001fc0000000000000000201f000|00000000001f80000000000000000000f000|00000000001e000000000000000000000002|00000000003e000000000000000000002004|00000000001c000000000000000000000010|00000000003c000000000000000000000000|000000000038000000000000000000000000|000000000038000000000000000000000000|00000000000c004000000000000000000000|000000000000000000000000000000000000".split("|"),ST=2.5,TOP=84,C=144,R=D.length;
 const px=(lat,lon)=>[(lon+180)/ST,(TOP-lat)/ST];
 let land="";
 D.forEach((row,y)=>{for(let x=0;x<C;x++)if(parseInt(row[x>>2],16)>>(3-(x&3))&1)land+=`<circle cx="${x+.5}" cy="${y+.5}" r=".36"/>`});
 const BR=[[-23.5,-46.6],[-22.9,-43.2],[-15.8,-47.9],[-13,-38.5],[-3.7,-38.5],[-3.1,-60],[-30,-51.2],[-8,-34.9],[-19.9,-43.9],[-25.4,-49.3],[-1.5,-48.5],[-10,-67.8]];
 const US=px(39,-98),B0=px(-14,-52);
 const mid=[(US[0]+B0[0])/2,Math.min(US[1],B0[1])-9];
 const users=BR.map(([la,lo],i)=>{const[x,y]=px(la,lo);return `<circle class="pulse" cx="${x}" cy="${y}" r="1.1" fill="#b6a4ff" style="filter:drop-shadow(0 0 2px #8b6cf0);animation-delay:${i%5*.45}s"/>`}).join("");
 $("map").innerHTML=`<svg viewBox="0 0 ${C} ${R}" aria-label="Mapa-múndi: usuários no Brasil e servidor nos EUA"><g fill="#3a3f78">${land}</g>
  <path class="flow" d="M${US[0]} ${US[1]}Q${mid[0]} ${mid[1]} ${B0[0]} ${B0[1]}" fill="none" stroke="#62c3ee" stroke-width=".35" stroke-dasharray="1.2 1.4" opacity=".7"/>
  ${users}
  <circle class="pulse" cx="${US[0]}" cy="${US[1]}" r="2.6" fill="#62c3ee" opacity=".25"/><circle cx="${US[0]}" cy="${US[1]}" r="1.4" fill="#62c3ee" style="filter:drop-shadow(0 0 3px #62c3ee)"/></svg>
  <div class="mlg"><span><i style="background:#b6a4ff"></i>Usuários (Brasil)</span><span><i style="background:#62c3ee"></i>Servidor (EUA)</span></div>`;
})();

/* gráficos */
const stat=a=>{if(!a.length)return null;const s=[...a].sort((x,y)=>x-y);return{min:s[0],max:s[s.length-1],avg:a.reduce((x,y)=>x+y,0)/a.length,p95:s[Math.min(s.length-1,Math.floor(s.length*.95))]}};
function sm(p){let d=`M${p[0][0].toFixed(1)} ${p[0][1].toFixed(1)}`;for(let i=1;i<p.length;i++){const x=(p[i-1][0]+p[i][0])/2;d+=`C${x.toFixed(1)} ${p[i-1][1].toFixed(1)} ${x.toFixed(1)} ${p[i][1].toFixed(1)} ${p[i][0].toFixed(1)} ${p[i][1].toFixed(1)}`}return d}
function grad(id,c,o){return `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${c}" stop-opacity="${o}"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient>`}
function spark(v,c){let a=v.filter(x=>x!==null),dm=a.length<2;if(dm)a=DEMO;const W=200,H=58,mn=Math.min(...a),mx=Math.max(...a,mn+1);
 const p=a.map((y,i)=>[i*W/(a.length-1),H-6-(y-mn)/(mx-mn)*(H-22)]),d=sm(p),id="g"+gid++,e=p[p.length-1];
 return `<svg class="spark ${dm?"dim":""}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><defs>${grad(id,c,.4)}</defs><path d="${d}L${W} ${H}L0 ${H}Z" fill="url(#${id})"/><path d="${d}" fill="none" stroke="${c}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`}
function big(series){const W=700,H=240,L=30,B=24,T=10,R=10,n=S.samples.length,all=series.flatMap(s=>s.v.filter(x=>x!==null));
 if(all.length<2)return '<div class="empty">Coletando dados… o gráfico aparece após 2 verificações.</div>';
 const mx=Math.max(...all,10)*1.2,X=i=>L+i*(W-L-R)/Math.max(n-1,1),Y=y=>H-B-(y/mx)*(H-B-T);let g="",s="";
 for(let i=0;i<=4;i++){const y=H-B-i*(H-B-T)/4;g+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="rgba(150,140,230,.1)"/><text x="0" y="${y+3}">${Math.round(mx*i/4)}</text>`}
 for(let k=0;k<=5;k++){const i=Math.round(k*(n-1)/5);g+=`<text x="${X(i)}" y="${H-6}" text-anchor="middle">${fmtT(new Date(S.samples[i].t))}</text>`}
 series.forEach(se=>{const p=se.v.map((y,i)=>y===null?null:[X(i),Y(y)]).filter(Boolean);if(p.length<2)return;const id="g"+gid++,d=sm(p),mi=se.v.indexOf(Math.max(...se.v.filter(x=>x!==null))),e=p[p.length-1];
  s+=`<defs>${grad(id,se.c,.3)}</defs><path d="${d}L${p[p.length-1][0]} ${H-B}L${p[0][0]} ${H-B}Z" class="ar" fill="url(#${id})"/><path class="ln" pathLength="1" d="${d}" fill="none" stroke="${se.c}" stroke-width="2.2"/>
  <circle class="pt" cx="${X(mi)}" cy="${Y(se.v[mi])}" r="4" fill="#0b0c22" stroke="${se.c}" stroke-width="2"/><circle class="pt" cx="${e[0]}" cy="${e[1]}" r="3.5" fill="${se.c}" style="filter:drop-shadow(0 0 5px ${se.c})"/>`});
 return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Gráfico de latência em milissegundos">${g}${s}</svg>`}
function gauge(p){const v=p===null?0:p;return `<svg class="gauge" viewBox="0 0 120 72"><path d="M15 62A45 45 0 0 1 105 62" pathLength="100" fill="none" stroke="#2a2d62" stroke-width="7" stroke-dasharray=".7 1.6"/><path d="M15 62A45 45 0 0 1 105 62" pathLength="100" class="gp" fill="none" stroke="url(#gg)" stroke-width="7" stroke-linecap="round" stroke-dasharray="${v} 100" style="filter:drop-shadow(0 0 5px #8b6cf0)"/><defs><linearGradient id="gg"><stop stop-color="#5b7cff"/><stop offset="1" stop-color="#b6a4ff"/></linearGradient></defs></svg><div class="gv">${p===null?"--":(p.toFixed(1).replace(".0",""))+"%"}<small>desta sessão</small></div>`}
function donut(){const pg=S.samples.map(s=>s.ping).filter(x=>x!==null),B=[["Até 100 ms",x=>x<=100,"#b6a4ff"],["101 a 250 ms",x=>x>100&&x<=250,"#8b6cf0"],["251 a 500 ms",x=>x>250&&x<=500,"#5b7cff"],["Acima de 500 ms",x=>x>500,"#62c3ee"]];
 let acc=0,c="";const rows=B.map(([n,f,col])=>{const k=pg.filter(f).length,p=pg.length?k/pg.length*100:0;if(p){c+=`<circle class="sg" cx="50" cy="50" r="36" fill="none" stroke="${col}" stroke-width="11" pathLength="100" stroke-dasharray="${Math.max(p-1,.1)} ${100-Math.max(p-1,.1)}" stroke-dashoffset="${-acc}" transform="rotate(-90 50 50)"/>`;acc+=p}return `<div><i style="background:${col}"></i>${n}<b>${Math.round(p)}%</b></div>`}).join("");
 return `<svg viewBox="0 0 100 100" role="img" aria-label="Distribuição da latência"><circle cx="50" cy="50" r="36" fill="none" stroke="#202352" stroke-width="11"/>${c}<text x="50" y="50" text-anchor="middle" fill="#f0f0ff" font-size="15" font-weight="700">${pg.length}</text><text x="50" y="62" text-anchor="middle" fill="#8c8fb5" font-size="7">amostras</text></svg><div class="dl">${rows}</div>`}

function ev(t,c){S.events.unshift({t:new Date(),text:t,color:c});S.events=S.events.slice(0,30)}
let tt;function toast(m){const t=$("toast");t.textContent=m;t.classList.add("on");clearTimeout(tt);tt=setTimeout(()=>t.classList.remove("on"),3500)}
function setState(cls,txt){["s-ok","s-wn","s-er"].forEach(c=>$("conn").classList.remove(c));$("conn").classList.add(cls);$("conn-t").textContent=txt}

/* animações: só rodam na primeira exibição de cada gráfico, não a cada atualização */
const RM=matchMedia("(prefers-reduced-motion:reduce)").matches,drawn={};
function fx(k,el,html,real){el.innerHTML=html;const s=real?"r":"d";if(drawn[k]!==s){drawn[k]=s;el.classList.add("draw");clearTimeout(el._t);el._t=setTimeout(()=>el.classList.remove("draw"),2600)}}
function tween(el,to,suf){const from=parseFloat(el.dataset.v);el.dataset.v=to;if(RM||isNaN(from)){el.textContent=to+suf;return}
 const t0=performance.now();(function f(n){const k=Math.min((n-t0)/700,1),e=1-Math.pow(1-k,3);el.textContent=Math.round(from+(to-from)*e)+suf;if(k<1)requestAnimationFrame(f)})(t0)}
function render(){
 const d=S.data,pg=S.samples.map(s=>s.ping),rt=S.samples.map(s=>s.rt),pv=pg.filter(x=>x!==null),st=stat(pv),sr=stat(rt.filter(x=>x!==null)),ok=S.checks-S.fails,av=S.checks?ok/S.checks*100:null;
 $("i-chk").textContent=S.checks;$("i-fail").textContent=S.fails;$("ping-avg").textContent=st?Math.round(st.avg)+" ms":"--";
 const last12=pv.slice(-12),mxb=Math.max(...last12,1),rv=rt.filter(x=>x!==null).length>1,pr=pv.length>1;
 fx("m1",$("m1"),spark(rt,"#7385ff"),rv);fx("m2",$("m2"),spark(pg,"#a27cf0"),pr);
 const bh=(last12.length?last12:[4,7,5,9,6,8,5,10]).map((v,i)=>`<i class="${last12.length?"":"dim"}" style="--k:${i};height:${last12.length?Math.max(v/mxb*100,8):v*10}%"></i>`).join("");
 fx("m3",$("m3"),bh,last12.length>0);fx("tb",$("tb"),bh,last12.length>0);
 fx("gauge",$("gauge"),gauge(av),av!==null);
 fx("cm",$("chart-main"),big([{v:pg,c:"#62c3ee"},{v:rt,c:"#a58bff"}]),pr||rv);
 fx("cr",$("chart-rt"),big([{v:rt,c:"#a58bff"}]),rv);
 fx("d1",$("donut1"),donut(),pv.length>0);fx("d2",$("donut2"),donut(),pv.length>0);
 $("log").innerHTML=S.events.length?S.events.map(e=>`<li><i style="background:${e.color}"></i><time>${fmtT(e.t)}</time><span>${e.text}</span></li>`).join(""):'<li class="hint">Nenhum evento ainda.</li>';
 $("a-min").textContent=st?st.min+" ms":"--";$("a-avg").textContent=st?Math.round(st.avg)+" ms":"--";$("a-max").textContent=st?st.max+" ms":"--";$("a-p95").textContent=st?st.p95+" ms":"--";
 if(sr&&S.samples.length)$("i-rt").textContent=(S.samples[S.samples.length-1].rt??"--")+" ms (média "+Math.round(sr.avg)+" ms)";
 if(d){$("uptime").textContent=$("i-up").textContent=d.uptime||"--";$("gateway").textContent=$("i-gw").textContent=d.gateway_status||"SINCRONIZANDO";
  const pn=num(d.ping);$("i-ping").textContent=pn===null?"Sem sinal":d.ping+" ms";if(pn===null)$("ping").textContent="Sem sinal";else tween($("ping"),pn," ms");$("i-port").textContent=d.port||"5000";
  $("gw-d").textContent=d.gateway_status==="RÁPIDA"?"Conexão estável":"Monitoramento ativo"}
}

/* coleta */
async function update(){
 const t0=performance.now();S.checks++;
 try{const r=await fetch("/api/status",{cache:"no-store"});if(!r.ok)throw 0;
  const d=await r.json(),rt=Math.round(performance.now()-t0);
  S.data=d;S.samples.push({t:Date.now(),ping:num(d.ping),rt});S.samples=S.samples.slice(-40);
  $("i-last").textContent=fmtT(new Date());
  const bad=d.gateway_status==="INDISPONÍVEL",next=bad?"degraded":"online";
  if(next!==S.state){
   if(bad){setState("s-er","Gateway indisponível");ev("Gateway ficou indisponível","var(--er)");if(S.state)toast("Gateway indisponível")}
   else{setState("s-ok","Operacional");ev(S.state?"Conexão restabelecida":"Painel conectado ao servidor","var(--ok)");if(S.state)toast("Conexão restabelecida")}
   S.state=next}
 }catch(e){S.fails++;S.samples.push({t:Date.now(),ping:null,rt:null});S.samples=S.samples.slice(-40);
  if(S.state!=="offline"){setState("s-er","Sem conexão");ev("Servidor inacessível","var(--er)");S.state="offline";toast("Servidor inacessível. Nova tentativa em 5 segundos.")}
  $("gateway").textContent="OFFLINE";$("ping").textContent="Erro";$("gw-d").textContent="Sem resposta da API"}
 render();
}
$("i-ep").textContent=location.origin+"/api/status";
$("refresh").onclick=()=>{update();toast("Verificação enviada")};
document.querySelectorAll("#p-dashboard .card").forEach((c,i)=>c.style.setProperty("--i",i));
go();render();update();setInterval(update,5000);
</script>
</body>
</html>
"""
    return render_template_string(html)


def run():
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port)


def keep_alive(bot=None):
    global bot_instance
    bot_instance = bot

    server = Thread(target=run)
    server.daemon = True
    server.start()