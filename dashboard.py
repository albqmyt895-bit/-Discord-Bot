import html
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response)
from starlette.middleware.sessions import SessionMiddleware

import modules as M

API = "https://discord.com/api/v10"
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")
SESSION_SECRET = os.getenv("SESSION_SECRET") or secrets.token_hex(32)
REDIRECT_URI = f"{BASE_URL}/callback"
# طرد + حظر + رتب + رومات + لوق + رسائل + Embed + ملفات + كتم الأعضاء
BOT_PERMS = 1099780189334

UPLOAD_DIR = Path("data/uploads")
MAX_IMG = 8 * 1024 * 1024
SESSIONS: dict[str, dict] = {}
e = html.escape

LANDING = r'''<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#080808">
<title>OITSHR | Royal Experience</title>
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;500;600;700;800;900&display=swap" rel="stylesheet">
<style>
:root{--red:#a30d26;--gold:#c8a45d;--black:#080808}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Cairo',sans-serif;background:var(--black);color:#fff;min-height:100vh;overflow-x:hidden}
body:before{content:"";position:fixed;inset:0;z-index:-2;background:radial-gradient(ellipse at 50% 35%,#5d071a55,transparent 48%),radial-gradient(ellipse at 10% 90%,#8b102322,transparent 40%),linear-gradient(145deg,#090909,#10090b 55%,#050505)}
body:after{content:"";position:fixed;inset:0;z-index:-1;opacity:.12;pointer-events:none;background-image:linear-gradient(#ffffff12 1px,transparent 1px),linear-gradient(90deg,#ffffff12 1px,transparent 1px);background-size:55px 55px}
header{width:min(1150px,92%);margin:25px auto;padding:15px 22px;border:1px solid #c8a45d38;border-radius:16px;background:#ffffff08;backdrop-filter:blur(18px);display:flex;align-items:center;justify-content:space-between}
.logo{font-size:25px;font-weight:900;letter-spacing:4px;color:var(--gold);text-shadow:0 0 22px #c8a45d55}
.status{color:#b8a98e;font-size:12px;display:flex;align-items:center;gap:9px}
.dot{width:7px;height:7px;border-radius:50%;background:#c8a45d;box-shadow:0 0 12px #c8a45d}
.hero{width:min(1000px,92%);margin:85px auto 70px;text-align:center;animation:appear 1.1s ease both}
.emblem{width:100px;height:100px;margin:0 auto 27px;border:1px solid #c8a45d99;transform:rotate(45deg);display:grid;place-items:center;box-shadow:0 0 45px #9b102633,inset 0 0 25px #c8a45d15;background:linear-gradient(135deg,#310712,#0b0809)}
.emblem span{transform:rotate(-45deg);color:var(--gold);font-size:39px;font-weight:900}
.overline{color:var(--gold);font-size:12px;letter-spacing:5px;font-weight:700;margin-bottom:15px}
h1{font-size:clamp(48px,10vw,100px);font-weight:900;letter-spacing:8px;line-height:1.25;background:linear-gradient(110deg,#fff2cf,#c8a45d 42%,#fff0c4 65%,#9d6b30);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 8px 30px #c8a45d22)}
.line{width:130px;height:1px;margin:24px auto;background:linear-gradient(90deg,transparent,var(--gold),transparent)}
.description{color:#bcb4b2;font-size:15px;line-height:2.2;max-width:600px;margin:0 auto}
.login{display:inline-flex;align-items:center;justify-content:center;gap:12px;margin-top:35px;padding:15px 35px;border:1px solid #d9b66f;border-radius:9px;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;text-decoration:none;font-weight:800;font-family:inherit;font-size:14px;box-shadow:0 0 30px #9b102633,inset 0 1px #ffffff25;transition:.3s}
.login:hover{transform:translateY(-4px);box-shadow:0 10px 40px #b0183b55;background:linear-gradient(110deg,#a20e2b,#570817)}
.login svg{width:21px;height:21px;fill:white}
.note{margin-top:14px;color:#716a66;font-size:11px}
.features{width:min(950px,92%);margin:0 auto 75px;display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.feature{padding:27px 18px;text-align:center;border:1px solid #c8a45d28;background:linear-gradient(145deg,#ffffff0b,#ffffff03);border-radius:14px;backdrop-filter:blur(12px);transition:.3s}
.feature:hover{border-color:#c8a45d88;transform:translateY(-5px);background:#8c102018}
.feature .symbol{font-size:25px;color:var(--gold);margin-bottom:12px}
.feature h3{font-size:15px;margin-bottom:8px;color:#eee0c3}
.feature p{font-size:12px;color:#938b87;line-height:2}
footer{border-top:1px solid #ffffff12;padding:22px;text-align:center;color:#69615d;font-size:11px;letter-spacing:1px}
footer span{color:var(--gold)}
@keyframes appear{from{opacity:0;transform:translateY(25px)}to{opacity:1;transform:translateY(0)}}
@media(max-width:650px){.hero{margin:70px auto 55px}.features{grid-template-columns:1fr;max-width:390px}header{margin-top:14px}.status{font-size:10px}h1{letter-spacing:4px}}
</style>
</head>
<body>
<header><div class="logo">OITSHR</div><div class="status"><span class="dot"></span> عالم OITSHR الرسمي</div></header>
<main>
<section class="hero">
<div class="emblem"><span>O</span></div>
<div class="overline">THE ROYAL EXPERIENCE</div>
<h1>OITSHR</h1>
<div class="line"></div>
<p class="description">السلام عليكم في بوتي المتواضع، فيه تقريباً كل الأوامر الحلوة، وبس إن شاء الله يفيدكم.<br>عالم مختلف، تجربة استثنائية، وفخامة تليق بك.</p>
<a class="login" href="/login"><svg viewBox="0 0 24 24"><path d="M19.7 5.3a19.8 19.8 0 0 0-4.9-1.5l-.6 1.2a18 18 0 0 0-5.4 0l-.6-1.2a19.8 19.8 0 0 0-4.9 1.5C.2 9.1-.6 12.8-.2 16.4a20 20 0 0 0 6 3l1.3-2.1-2-1a13 13 0 0 0 .5-.4 14 14 0 0 0 12.8 0l.5.4-2 1 1.3 2.1a20 20 0 0 0 6-3c.5-4.2-.8-7.8-4.5-11.1ZM8.5 14.5c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Zm7 0c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Z"/></svg>تسجيل الدخول عبر Discord</a>
<p class="note">بوابتك إلى تجربة OITSHR</p>
</section>
<section class="features">
<div class="feature"><div class="symbol">♛</div><h3>الأوامر</h3><p>مجموعة من الأوامر المميزة لتجربة أفضل.</p></div>
<div class="feature"><div class="symbol">✧</div><h3>الحماية</h3><p>تجربة منظمة واهتمام بسلامة مجتمعك.</p></div>
<div class="feature"><div class="symbol">◇</div><h3>التفاعل</h3><p>أدوات تفاعلية تضيف لمجتمعك طابعاً مختلفاً.</p></div>
</section>
</main>
<footer><span>OITSHR</span> — THE ROYAL EXPERIENCE<br>ALL RIGHTS RESERVED © 2026</footer>
</body>
</html>
'''

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&display=swap');
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{scroll-behavior:smooth}
body{margin:0;font-family:'Cairo',system-ui,sans-serif;color:#f3ead7;min-height:100vh;background:radial-gradient(ellipse at 50% 0,#5d071a66,transparent 50%),radial-gradient(ellipse at 10% 100%,#8b102333,transparent 45%),#080808;background-attachment:fixed}
a{color:inherit;text-decoration:none}
h1{font-size:22px;margin:0;color:#e8cf9a}
h3{margin:0 0 8px;font-size:17px;color:#e8cf9a}
.wrap{max-width:720px;margin:0 auto;padding:18px 16px 90px}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.muted{color:#b8a98e;font-size:13px}
.lbl{font-weight:800;color:#e8cf9a;margin-bottom:6px}
.btn{display:inline-block;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#fff;border:1px solid #d9b66f;border-radius:12px;padding:13px 22px;font:inherit;font-weight:800;cursor:pointer;text-align:center;box-shadow:0 0 24px #9b102633}
.btn:disabled{opacity:.4;cursor:not-allowed}
.btn.alt{background:#ffffff0a;color:#e8cf9a;border:1px solid #c8a45d55;box-shadow:none}
.btn.sm{padding:9px 15px;font-size:14px}
.btn.out{background:#1a0508;color:#e8cf9a;border:1px solid #c8a45d55;width:100%;padding:15px;box-shadow:none}
.btn.wide{width:100%}
.top{position:sticky;top:0;z-index:50;height:64px;background:#0c0708ee;backdrop-filter:blur(14px);display:flex;align-items:center;justify-content:space-between;padding:0 14px;border-bottom:1px solid #c8a45d38}
.hb{width:46px;height:46px;border:1px solid #c8a45d44;border-radius:13px;background:#ffffff0a;display:flex;flex-direction:column;gap:5px;align-items:center;justify-content:center;cursor:pointer}
.hb i{display:block;width:22px;height:3px;background:#c8a45d;border-radius:3px}
.chip{display:flex;align-items:center;gap:10px;background:#ffffff0a;border:1px solid #c8a45d44;border-radius:30px;padding:5px 6px 5px 16px;max-width:60vw}
.chip img{width:38px;height:38px;border-radius:50%;object-fit:cover;border:2px solid #c8a45d}
.chip span{font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.menu{position:fixed;top:70px;right:12px;width:min(310px,92vw);max-height:calc(100vh - 90px);overflow:auto;background:#0f0809;border:1px solid #c8a45d55;border-radius:18px;z-index:60;box-shadow:0 20px 50px #000a;display:none}
.menu.open{display:block}
.menu h3{margin:0;padding:16px 18px;background:linear-gradient(110deg,#7c0b20,#3b0711);color:#e8cf9a;font-size:20px;border-bottom:1px solid #c8a45d55}
.menu a{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-top:1px solid #c8a45d1f;font-size:16px}
.menu a:active{background:#a30d2633}
.mh{padding:8px 18px;font-size:12px;color:#c8a45d;background:#ffffff08;border-top:1px solid #c8a45d1f}
.tag{font-size:11px;background:#c8a45d22;color:#c8a45d;border:1px solid #c8a45d55;padding:3px 10px;border-radius:20px;font-weight:800}
.card{background:linear-gradient(145deg,#ffffff0b,#ffffff03);border:1px solid #c8a45d33;border-radius:18px;padding:16px;margin-bottom:14px}
.card.ok{background:#12351f;border-color:#2c6b45}
.card.err{background:#2a0508;border-color:#a30d26}
label{display:block;margin:12px 0 6px;color:#d9c28f;font-size:14px}
input,textarea,select{width:100%;background:#0b0607;color:#fff;border:1px solid #c8a45d3d;border-radius:12px;padding:12px;font:inherit}
input[type=color]{height:48px;padding:4px}
.fl{margin-bottom:10px}
.sw{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:12px 0;border-top:1px solid #c8a45d1f;color:#f3ead7;font-size:15px;cursor:pointer}
.sw input{display:none}
.sw i{width:46px;height:26px;border-radius:30px;background:#3a1a1f;position:relative;flex:none;transition:.2s}
.sw i:after{content:"";position:absolute;top:3px;right:3px;width:20px;height:20px;border-radius:50%;background:#e8cf9a;transition:.2s}
.sw input:checked + i{background:#a30d26}
.sw input:checked + i:after{right:23px}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chipc{margin:0}.chipc input{display:none}
.chipc span{display:block;padding:8px 14px;border-radius:20px;background:#140a0d;border:1px solid #c8a45d33;font-size:14px}
.chipc input:checked + span{background:#c8a45d;color:#080808;font-weight:800}
.gi{width:46px;height:46px;border-radius:50%;object-fit:cover;flex:none}
.gi.ph{background:#c8a45d;color:#080808;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:20px}
.g .gn{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:14px}
.sc{text-align:center;margin:0}.sc b{display:block;font-size:24px;color:#e8cf9a}.sc span{font-size:12px;color:#b8a98e}
.mod{align-items:center}.mod .muted{margin-top:2px}
.st{font-size:12px;padding:3px 10px;border-radius:20px;border:1px solid #c8a45d55;white-space:nowrap}
.st.on{background:#12351f;border-color:#2c6b45;color:#9be8b3}
.dc{background:#313338;color:#dbdee1;border-radius:10px;padding:12px;margin-top:8px}
.dcbar{border-inline-start:5px solid var(--c,#b3121b);background:#2b2d31;border-radius:6px;padding:12px}
.dcbar:after{content:"";display:block;clear:both}
.dct{font-weight:700;color:#fff;margin-bottom:6px}
.dcd{font-size:14px;white-space:pre-wrap;line-height:1.9}
.dcbar img{max-width:100%;border-radius:8px;margin-top:10px;display:none}
.dcbar img.th{display:block;float:left;width:64px;height:64px;max-width:64px;object-fit:cover;margin:0 10px 6px 0}
.ft{clear:both;font-size:12px;color:#b5bac1;margin-top:8px}
.imgbox{background:#0b0607;border:1px dashed #c8a45d55;border-radius:14px;padding:10px;text-align:center;margin-bottom:10px;min-height:80px;display:flex;align-items:center;justify-content:center}
.imgbox img{max-width:100%;max-height:200px;border-radius:10px;display:none}
.imgrow{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.imgrow label{margin:0}
.savebar{position:sticky;bottom:12px;z-index:20;background:#080808cc;backdrop-filter:blur(8px);padding:8px;border-radius:16px;border:1px solid #c8a45d33}
.toast{position:fixed;bottom:90px;left:50%;transform:translateX(-50%) translateY(30px);background:#0f0809;color:#e8cf9a;border:1px solid #c8a45d;border-radius:14px;padding:12px 20px;opacity:0;pointer-events:none;transition:.3s;z-index:200;max-width:90vw;text-align:center}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0)}
.soon{min-height:calc(100vh - 150px);display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:6px}
.soon h2{font-size:64px;margin:0;letter-spacing:6px;color:#c8a45d;text-shadow:0 0 30px #c8a45d55}
.acc{min-height:calc(100vh - 100px);display:flex;flex-direction:column;justify-content:center;gap:22px}
.idc{position:relative;overflow:hidden;border-radius:28px;background:linear-gradient(145deg,#7c0b20,#3b0711 55%,#120407);border:1px solid #c8a45d77;box-shadow:0 30px 70px #000a,inset 0 1px 0 #ffffff20;padding:0 20px 24px;text-align:center}
.idc .bn{height:120px;margin:0 -20px;background:linear-gradient(120deg,var(--a,#a30d26),#210409)}
.idc .bn:after{content:"";display:block;height:100%;background:radial-gradient(circle at 20% 0,rgba(255,255,255,.3),transparent 55%)}
.idc .av{width:132px;height:132px;border-radius:50%;margin:-66px auto 0;padding:5px;background:conic-gradient(#c8a45d,#7c0b20,#c8a45d,#7c0b20,#c8a45d);box-shadow:0 0 40px #c8a45d44}
.idc .av img{width:100%;height:100%;border-radius:50%;object-fit:cover;border:4px solid #080808;background:#080808}
.idc h2{margin:14px 0 2px;font-size:26px;color:#fff2cf}
.idc .un{color:#d9c28f;direction:ltr}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:20px}
.stats div{background:#0006;border:1px solid #c8a45d33;border-radius:16px;padding:12px 4px}
.stats b{display:block;font-size:15px}.stats span{font-size:11px;color:#b8a98e}
.hint{text-align:center;color:#c8a45d;animation:bob 1.6s infinite}
@keyframes bob{50%{transform:translateY(8px)}}
.stars{display:flex;justify-content:center;gap:6px;direction:ltr;margin:14px 0}
.star{border:0;background:none;font-size:40px;color:#3a1a1f;cursor:pointer;padding:0}
.star.on{color:#c8a45d;text-shadow:0 0 14px #c8a45d88}
.avg{text-align:center;color:#b8a98e}
"""

MENU_JS = ("<script>(function(){var b=document.getElementById('hb'),m=document.getElementById('menu');"
           "b.onclick=function(v){v.stopPropagation();m.classList.toggle('open')};"
           "document.addEventListener('click',function(v){if(!m.contains(v.target))m.classList.remove('open')})})();</script>")

MOD_PAGE = r"""
<div class="row"><h1>__ICON__ __TITLE__</h1><a class="btn alt sm" href="/g/__GID__">رجوع</a></div>
<p class="muted">__DESC__</p>
<div class="card" id="pvc" style="display:none"><div class="lbl">👁️ معاينة مباشرة</div><div id="pv"></div></div>
<div id="form"></div>
<div class="savebar">
  <button class="btn wide" id="save">💾 حفظ</button>
  <button class="btn alt wide" id="testb" style="display:none;margin-top:8px">🧪 حفظ وإرسال تجربة</button>
</div>
<div class="toast" id="toast"></div>
<script>
(function(){
var S=__INIT__,V=S.values,API='/api/'+S.gid+'/'+S.mod,tt;
function $(i){return document.getElementById(i)}
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n}
function toast(t){var b=$('toast');b.textContent=t;b.classList.add('on');clearTimeout(tt);tt=setTimeout(function(){b.classList.remove('on')},2600)}
function post(u,b){var o={method:'POST',credentials:'same-origin',headers:{'X-CSRF':S.csrf}};
 if(b instanceof FormData){o.body=b}else{o.headers['Content-Type']='application/json';o.body=JSON.stringify(b)}
 return fetch(u,o).then(function(r){return r.json()}).catch(function(){return {ok:false,error:'تعذر الاتصال بالسيرفر.'}})}
function opt(s,v,t){var o=document.createElement('option');o.value=v;o.textContent=t;s.appendChild(o)}

function R(t){return String(t||'').replace(/\{(user|name|server|number|count)\}/g,function(m,k){
 if(k==='user')return S.mod==='welcome'?'@'+S.me:S.me;if(k==='name')return S.me;if(k==='server')return S.guild_name;return String(S.count)})}
function prev(){
 if(S.preview!=='embed')return;
 var box=$('pv');box.textContent='';var dc=el('div','dc');
 var c=R(V.message).trim();if(c){var cm=el('div','dcd',c);cm.style.marginBottom='8px';dc.appendChild(cm)}
 var bar=el('div','dcbar');bar.style.setProperty('--c',V.color);
 if(V.thumb){var th=document.createElement('img');th.className='th';th.src=S.avatar;bar.appendChild(th)}
 var t=R(V.title);if(t)bar.appendChild(el('div','dct',t));
 var d=R(V.description);
 if(V.numbering&&String(V.num_text).trim()){var ln=R(V.num_text);d=d.trim()?d+'\n\n'+ln:ln}
 if(d.trim())bar.appendChild(el('div','dcd',d));
 if(V.image){var im=document.createElement('img');im.src=V.image;im.style.display='block';bar.appendChild(im)}
 var f=R(V.footer);if(f)bar.appendChild(el('div','ft',f));
 dc.appendChild(bar);box.appendChild(dc)}

function ctl(f){
 var k=f.k,t=f.t,box=el('div','fl'),i;
 if(t==='toggle'){
  var l=el('label','sw');l.appendChild(el('span','',f.label));
  i=document.createElement('input');i.type='checkbox';i.checked=!!V[k];
  i.onchange=function(){V[k]=this.checked;prev()};
  l.appendChild(i);l.appendChild(document.createElement('i'));box.appendChild(l);return box}
 box.appendChild(el('label','',f.label));
 if(f.hint)box.appendChild(el('div','muted',f.hint));
 if(t==='text'||t==='color'||t==='number'){
  i=document.createElement('input');i.type=t;
  if(t==='number'){i.min=f.min;i.max=f.max}
  if(t==='text')i.maxLength=f.max||200;
  i.value=V[k];i.oninput=function(){V[k]=this.value;prev()};box.appendChild(i)}
 else if(t==='textarea'){
  i=document.createElement('textarea');i.rows=4;i.maxLength=f.max||2000;
  i.value=V[k];i.oninput=function(){V[k]=this.value;prev()};box.appendChild(i)}
 else if(t==='roles'){
  var c=el('div','chips');
  S.roles.forEach(function(r){
   var lb=el('label','chipc'),cb=document.createElement('input');cb.type='checkbox';cb.checked=V[k].indexOf(r.id)>-1;
   cb.onchange=function(){var x=V[k].indexOf(r.id);if(this.checked&&x<0)V[k].push(r.id);if(!this.checked&&x>-1)V[k].splice(x,1)};
   lb.appendChild(cb);lb.appendChild(el('span','',r.name));c.appendChild(lb)});
  if(!S.roles.length)c.appendChild(el('span','muted','ما فيه رتب'));
  box.appendChild(c)}
 else if(t==='image'){
  var ib=el('div','imgbox'),pi=document.createElement('img'),nn=el('span','muted','بدون صورة');
  pi.alt='';ib.appendChild(pi);ib.appendChild(nn);box.appendChild(ib);
  var pv=function(){if(V[k]){pi.src=V[k];pi.style.display='block';nn.style.display='none'}else{pi.removeAttribute('src');pi.style.display='none';nn.style.display='block'}};
  var row=el('div','imgrow'),lb2=el('label','btn alt sm','📷 اختر من المعرض'),fi=document.createElement('input');
  fi.type='file';fi.accept='image/*';fi.hidden=true;lb2.appendChild(fi);
  var rm=el('button','btn alt sm','🗑️ بدون صورة');rm.type='button';row.appendChild(lb2);row.appendChild(rm);box.appendChild(row);
  var u=document.createElement('input');u.placeholder='أو الصق رابط صورة https://...';
  u.value=(V[k]&&V[k].indexOf('https://')===0)?V[k]:'';box.appendChild(u);
  fi.onchange=function(){var fl=this.files[0];if(!fl)return;var fd=new FormData();fd.append('image_file',fl);toast('⏳ جاري الرفع...');
   post('/api/'+S.gid+'/upload',fd).then(function(r){if(r.ok){V[k]=r.url;u.value='';pv();prev();toast('✅ تم رفع الصورة')}else toast(r.error||'فشل الرفع')})};
  u.oninput=function(){var x=this.value.trim();V[k]=x.indexOf('https://')===0?x:'';pv();prev()};
  rm.onclick=function(){V[k]='';u.value='';pv();prev()};
  pv()}
 else{
  var s=document.createElement('select');
  if(t==='select'){f.opts.forEach(function(o){opt(s,o[0],o[1])})}
  else{opt(s,'0','— بدون —');(t==='channel'?S.channels:S.roles).forEach(function(x){opt(s,x.id,x.name)})}
  s.value=String(V[k]);
  if(s.value!==String(V[k])){s.value=(t==='select')?f.opts[0][0]:'0';V[k]=s.value}
  s.onchange=function(){V[k]=this.value;prev()};box.appendChild(s)}
 return box}

var root=$('form');
S.groups.forEach(function(g){var c=el('div','card');c.appendChild(el('h3','',g.title));
 g.fields.forEach(function(f){c.appendChild(ctl(f))});root.appendChild(c)});
if(S.preview==='embed')$('pvc').style.display='block';
if(S.test)$('testb').style.display='block';
$('save').onclick=function(){var b=this;b.disabled=true;
 post(API,V).then(function(r){b.disabled=false;toast(r.ok?'✅ تم الحفظ':(r.error||'صار خطأ'))})};
$('testb').onclick=function(){var b=this;b.disabled=true;
 post(API,V).then(function(r){if(!r.ok){b.disabled=false;toast(r.error||'صار خطأ');return}
  post(API+'/test',{}).then(function(r2){b.disabled=false;toast(r2.ok?'🧪 تم إرسال التجربة':(r2.error||'صار خطأ'))})})};
prev();
})();
</script>
"""


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1">'
           '<meta name="theme-color" content="#080808">'
           f'<title>{e(title)}</title><style>{CSS}</style></head><body>{body}</body></html>')
    return HTMLResponse(doc, status_code=status, headers={"Cache-Control": "no-store"})


def menu_html(sess: dict) -> str:
    gid = sess.get("gid")
    h = '<h3>الأقسام</h3><a href="/servers"><span>🌐 السيرفرات</span></a>'
    if gid and str(gid) in sess["guilds"]:
        h += f'<a href="/g/{gid}"><span>🏠 نظرة عامة</span></a>'
        cat = ""
        for key, m in M.MODULES.items():
            if m["cat"] != cat:
                cat = m["cat"]
                h += f'<div class="mh">{e(cat)}</div>'
            h += f'<a href="/g/{gid}/{key}"><span>{m["icon"]} {e(m["title"])}</span></a>'
        h += '<div class="mh">قريباً</div>'
        for key, ic, t in M.SOON:
            h += f'<a href="/soon/{key}"><span>{ic} {e(t)}</span><span class="tag">SOON</span></a>'
    h += '<a href="/account"><span>👤 حسابي</span></a>'
    return h


def app_page(sess: dict, title: str, body: str, status: int = 200) -> HTMLResponse:
    top = (f'<header class="top"><button class="hb" id="hb" aria-label="القائمة"><i></i><i></i><i></i></button>'
           f'<a class="chip" href="/account"><img src="{e(sess["avatar"])}" alt="">'
           f'<span>{e(sess["user"])}</span></a></header>'
           f'<nav class="menu" id="menu">{menu_html(sess)}</nav>')
    return page(title, f'{top}<main class="wrap">{body}</main>{MENU_JS}', status)


def get_session(request: Request) -> dict | None:
    return SESSIONS.get(request.session.get("sid", ""))


def csrf_ok(sess: dict, token: str) -> bool:
    return secrets.compare_digest(token.encode(), sess["csrf"].encode())


def flash_html(sess: dict) -> str:
    f = sess.pop("flash", None)
    return f'<div class="card {"ok" if f[0] == "ok" else "err"}">{e(f[1])}</div>' if f else ""


def avatar_url(u: dict) -> str:
    if u.get("avatar"):
        ext = "gif" if u["avatar"].startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{u['id']}/{u['avatar']}.{ext}?size=256"
    return f"https://cdn.discordapp.com/embed/avatars/{(int(u['id']) >> 22) % 6}.png"


def jerr(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


def json_for_script(obj) -> str:
    return (json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


async def read_json(request: Request) -> dict | None:
    try:
        if int(request.headers.get("content-length") or 0) > 200_000:
            return None
        d = await request.json()
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def create_app(bot) -> FastAPI:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET,
                       same_site="lax", https_only=True, max_age=86400)

    # ---------- الدخول ----------
    @app.get("/")
    async def home(request: Request):
        if get_session(request):
            return RedirectResponse("/servers")
        return HTMLResponse(LANDING, headers={"Cache-Control": "no-store"})

    @app.get("/login")
    async def login(request: Request):
        state = secrets.token_urlsafe(24)
        request.session["state"] = state
        q = urlencode({"client_id": CLIENT_ID, "response_type": "code",
                       "redirect_uri": REDIRECT_URI, "scope": "identify guilds",
                       "state": state, "prompt": "none"})
        return RedirectResponse(f"https://discord.com/oauth2/authorize?{q}")

    @app.get("/callback")
    async def callback(request: Request, code: str = "", state: str = ""):
        expected = request.session.pop("state", None)
        if not code or not expected or not secrets.compare_digest(state.encode(), expected.encode()):
            return RedirectResponse("/")
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.post(f"{API}/oauth2/token", data={
                "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI})
            if r.status_code != 200:
                return page("خطأ", '<div class="wrap"><div class="card err">فشل تسجيل الدخول، جرب مرة ثانية.</div>'
                                   '<a class="btn" href="/">رجوع</a></div>', 400)
            h = {"Authorization": f"Bearer {r.json()['access_token']}"}
            ur = await http.get(f"{API}/users/@me", headers=h)
            gr = await http.get(f"{API}/users/@me/guilds", headers=h)
        if ur.status_code != 200 or gr.status_code != 200:
            return RedirectResponse("/")
        u = ur.json()
        guilds = {g["id"]: {"name": g["name"], "icon": g.get("icon")} for g in gr.json()
                  if g.get("owner") or int(g.get("permissions", 0)) & 0x28}
        sid = secrets.token_urlsafe(32)
        SESSIONS[sid] = {"uid": int(u["id"]), "user": u.get("global_name") or u["username"],
                         "username": u["username"], "avatar": avatar_url(u),
                         "accent": u.get("accent_color"), "guilds": guilds,
                         "csrf": secrets.token_urlsafe(24), "gid": None}
        request.session["sid"] = sid
        return RedirectResponse("/servers")

    @app.post("/logout")
    async def logout(request: Request, csrf: str = Form("")):
        sess = get_session(request)
        if sess and csrf_ok(sess, csrf):
            SESSIONS.pop(request.session.pop("sid", ""), None)
        return RedirectResponse("/", status_code=303)

    # ---------- الحماية ----------
    def guard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, RedirectResponse("/")
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return sess, None, app_page(sess, "ممنوع",
                '<div class="card err">ما عندك صلاحية على هذا السيرفر.</div>'
                '<a class="btn" href="/servers">رجوع</a>', 403)
        sess["gid"] = gid
        return sess, guild, None

    def jguard(request: Request, gid: int):
        sess = get_session(request)
        if not sess:
            return None, None, jerr("انتهت الجلسة، سجّل دخول من جديد.", 401)
        guild = request.app.state.bot.get_guild(gid)
        if str(gid) not in sess["guilds"] or guild is None:
            return None, None, jerr("ما عندك صلاحية على هذا السيرفر.", 403)
        if not csrf_ok(sess, request.headers.get("x-csrf", "")):
            return None, None, jerr("انتهت الجلسة، حدّث الصفحة.", 403)
        return sess, guild, None

    # ---------- السيرفرات ----------
    @app.get("/servers")
    async def servers(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        bot = request.app.state.bot
        rows = ""
        for gid, g in sess["guilds"].items():
            if g["icon"]:
                img = f'<img class="gi" src="https://cdn.discordapp.com/icons/{gid}/{e(g["icon"])}.png?size=64" alt="">'
            else:
                img = f'<div class="gi ph">{e(g["name"][:1])}</div>'
            if bot.get_guild(int(gid)):
                act = f'<a class="btn sm" href="/g/{gid}">إدارة</a>'
            else:
                q = urlencode({"client_id": CLIENT_ID, "scope": "bot applications.commands",
                               "permissions": BOT_PERMS, "guild_id": gid,
                               "disable_guild_select": "true"})
                act = f'<a class="btn sm alt" href="https://discord.com/oauth2/authorize?{q}">إضافة البوت</a>'
            rows += f'<div class="card row g">{img}<b class="gn">{e(g["name"])}</b>{act}</div>'
        if not rows:
            rows = '<div class="card muted">ما لقيت سيرفرات تملك فيها صلاحية Manage Server.</div>'
        return app_page(sess, "السيرفرات", '<div class="row"><h1>🌐 سيرفراتك</h1></div>'
                                           f'<p class="muted">اختر السيرفر اللي تبي تديره</p>{rows}')

    # ---------- نظرة عامة ----------
    @app.get("/g/{gid}")
    async def overview(request: Request, gid: int):
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        db = request.app.state.bot.db
        stats = (f'<div class="grid2"><div class="card sc"><b>{guild.member_count or 0}</b><span>الأعضاء</span></div>'
                 f'<div class="card sc"><b>{len(guild.text_channels) + len(guild.voice_channels)}</b><span>الرومات</span></div>'
                 f'<div class="card sc"><b>{len(guild.roles)}</b><span>الرتب</span></div>'
                 f'<div class="card sc"><b>{guild.premium_subscription_count or 0}</b><span>البوستات</span></div></div>')
        cards = ""
        for key, m in M.MODULES.items():
            on = (await M.get(db, gid, key)).get("enabled")
            cls = "st on" if on else "st"
            txt = "✅ مفعّل" if on else "⚪ معطّل"
            cards += (f'<a class="card row mod" href="/g/{gid}/{key}"><span><b>{m["icon"]} {e(m["title"])}</b>'
                      f'<div class="muted">{e(m["desc"])}</div></span><span class="{cls}">{txt}</span></a>')
        return app_page(sess, "نظرة عامة",
                        f'<div class="row"><h1>🏠 {e(guild.name)}</h1></div>{stats}'
                        f'<div class="lbl">الأقسام</div>{cards}')

    # ---------- صفحة القسم ----------
    @app.get("/g/{gid}/{mod}")
    async def module_page(request: Request, gid: int, mod: str):
        if mod not in M.MODULES:
            return RedirectResponse(f"/g/{gid}")
        sess, guild, deny = guard(request, gid)
        if deny:
            return deny
        m = M.MODULES[mod]
        vals = await M.get(request.app.state.bot.db, gid, mod)
        values = {}
        for f in M.fields(mod):
            v = vals[f["k"]]
            if f["t"] == "channel":
                v = str(v) if v else "0"
            elif f["t"] == "roles":
                v = [str(x) for x in v]
            values[f["k"]] = v
        init = {
            "gid": str(gid), "csrf": sess["csrf"], "mod": mod, "values": values,
            "groups": [{"title": g["title"],
                        "fields": [{k: v for k, v in f.items() if k != "d"} for f in g["fields"]]}
                       for g in m["groups"]],
            "preview": m.get("preview", ""), "test": bool(m.get("test")),
            "me": sess["user"], "avatar": sess["avatar"], "guild_name": guild.name,
            "count": guild.member_count or 1,
            "channels": [{"id": str(c.id), "name": f"# {c.name}"} for c in guild.text_channels][:100],
            "roles": [{"id": str(r.id), "name": r.name}
                      for r in reversed(guild.roles) if not r.is_default() and not r.managed][:100],
        }
        body = (MOD_PAGE.replace("__ICON__", m["icon"]).replace("__TITLE__", e(m["title"]))
                .replace("__GID__", str(gid)).replace("__DESC__", e(m["desc"]))
                .replace("__INIT__", json_for_script(init)))
        return app_page(sess, m["title"], body)

    # ---------- واجهات JSON ----------
    @app.post("/api/{gid}/upload")
    async def api_upload(request: Request, gid: int, image_file: UploadFile = File(...)):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        data = await image_file.read(MAX_IMG + 1)
        if len(data) > MAX_IMG:
            return jerr("الصورة أكبر من 8MB")
        ext = sniff(data)
        if not ext:
            return jerr("نوع الصورة غير مدعوم (PNG أو JPG أو GIF أو WEBP)")
        name = f"{secrets.token_hex(16)}.{ext}"
        (UPLOAD_DIR / name).write_bytes(data)
        return JSONResponse({"ok": True, "url": f"/uploads/{name}"})

    @app.post("/api/{gid}/{mod}/test")
    async def api_test(request: Request, gid: int, mod: str):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        if mod not in ("welcome", "leave"):
            return jerr("قسم غير معروف.")
        cog = request.app.state.bot.get_cog("Community")
        if cog is None:
            return jerr("ملف cogs/community.py غير مرفوع أو ما اشتغل.")
        member = guild.get_member(sess["uid"]) or guild.me
        err = await cog.test(guild, mod, member)
        return jerr(err) if err else JSONResponse({"ok": True})

    @app.post("/api/{gid}/{mod}")
    async def api_save(request: Request, gid: int, mod: str):
        sess, guild, deny = jguard(request, gid)
        if deny:
            return deny
        if mod not in M.MODULES:
            return jerr("قسم غير معروف.")
        d = await read_json(request)
        if d is None:
            return jerr("بيانات غير صحيحة.")
        data = M.clean(mod, d, guild)
        if data.get("enabled"):
            for key in M.MODULES[mod].get("need", []):
                if not data.get(key):
                    return jerr("اختر الروم أول قبل التفعيل.")
        await M.save(request.app.state.bot.db, gid, mod, data)
        return JSONResponse({"ok": True})

    # ---------- قريباً ----------
    @app.get("/soon/{key}")
    async def soon(request: Request, key: str):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        item = next((x for x in M.SOON if x[0] == key), None)
        if not item:
            return RedirectResponse("/servers")
        return app_page(sess, item[2], f'<div class="soon"><h2>SOON</h2><b>{item[1]} {e(item[2])}</b>'
                                        '<span class="muted">قريباً إن شاء الله 🔥</span></div>')

    # ---------- حسابي ----------
    @app.get("/account")
    async def account(request: Request):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/")
        db = request.app.state.bot.db
        mine = await db.get_rating(sess["uid"])
        avg, cnt = await db.rating_stats()
        created = datetime.fromtimestamp(((sess["uid"] >> 22) + 1420070400000) / 1000,
                                         tz=timezone.utc).strftime("%Y-%m-%d")
        accent = f"#{sess['accent']:06x}" if sess.get("accent") else "#a30d26"
        stars = "".join(f'<button type="button" class="star{" on" if mine >= n else ""}" data-v="{n}">★</button>'
                        for n in range(1, 7))
        avg_txt = f"⭐ {avg:.1f} من 6 • {cnt} تقييم" if cnt else "كن أول من يقيّم البوت ✨"
        body = f"""
        <section class="acc">
          <div class="idc" style="--a:{accent}">
            <div class="bn"></div>
            <div class="av"><img src="{e(sess['avatar'])}" alt=""></div>
            <h2>{e(sess['user'])}</h2>
            <div class="un">@{e(sess['username'])}</div>
            <div class="stats">
              <div><b>{len(sess['guilds'])}</b><span>سيرفر تديره</span></div>
              <div><b>{created}</b><span>إنشاء الحساب</span></div>
              <div><b>{str(sess['uid'])[-6:]}</b><span>آخر أرقام ID</span></div>
            </div>
          </div>
          <div class="hint">اسحب للأسفل ⌄</div>
        </section>
        <section id="rate">
          {flash_html(sess)}
          <div class="card">
            <h3 style="text-align:center">⭐ قيّم البوت</h3>
            <div class="avg">{avg_txt}</div>
            <form method="post" action="/rate">
              <input type="hidden" name="csrf" value="{e(sess['csrf'])}">
              <input type="hidden" name="stars" id="sv" value="{mine}">
              <div class="stars">{stars}</div>
              <button class="btn wide" type="submit">إرسال التقييم</button>
            </form>
          </div>
          <form method="post" action="/logout">
            <input type="hidden" name="csrf" value="{e(sess['csrf'])}">
            <button class="btn out" type="submit">🚪 تسجيل الخروج</button>
          </form>
        </section>
        <script>(function(){{var s=document.querySelectorAll('.star'),i=document.getElementById('sv');
        s.forEach(function(b){{b.onclick=function(){{var v=+b.getAttribute('data-v');i.value=v;
        s.forEach(function(x){{x.classList.toggle('on',+x.getAttribute('data-v')<=v)}})}}}})}})();</script>"""
        return app_page(sess, "حسابي", body)

    @app.post("/rate")
    async def rate(request: Request, csrf: str = Form(""), stars: str = Form("0")):
        sess = get_session(request)
        if not sess:
            return RedirectResponse("/", status_code=303)
        if csrf_ok(sess, csrf) and stars.isdigit() and 1 <= int(stars) <= 6:
            await request.app.state.bot.db.set_rating(sess["uid"], int(stars))
            sess["flash"] = ("ok", "شكراً على تقييمك 💛")
        else:
            sess["flash"] = ("err", "اختر عدد النجوم أول.")
        return RedirectResponse("/account#rate", status_code=303)

    # ---------- الصور المرفوعة ----------
    @app.get("/uploads/{name}")
    async def uploads(name: str):
        if not re.fullmatch(r"[a-f0-9]{32}\.(png|jpg|gif|webp)", name):
            return Response(status_code=404)
        p = UPLOAD_DIR / name
        if not p.is_file():
            return Response(status_code=404)
        return FileResponse(p, headers={"X-Content-Type-Options": "nosniff",
                                        "Cache-Control": "public, max-age=86400"})

    return app
