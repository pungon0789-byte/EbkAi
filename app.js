const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); try { tg.setHeaderColor('#0b0e11'); tg.setBackgroundColor('#0b0e11'); } catch (e) {} }
const INIT = tg ? tg.initData : "";
if (!INIT) { document.getElementById('app').style.display = 'none'; document.getElementById('noTg').style.display = 'block'; }

const COINS = ["BTC", "ETH", "SOL", "OLTIN"];
const TFS = ["1m", "15m", "1h", "4h"];
const SYM = {BTC: "BTC/USDT", ETH: "ETH/USDT", SOL: "SOL/USDT", OLTIN: "PAXG/USDT (oltin)"};
let coin = "BTC", tf = "15m", state = null, lines = [], epoch = 0, busy = false;

const $ = id => document.getElementById(id);
const tz = x => ({...x, time: x.time + 18000});  // grafik vaqti O'zbekiston (UTC+5) bo'yicha
const fmt = n => (n == null || isNaN(n)) ? "—" : Number(n).toLocaleString("en-US", {maximumFractionDigits: Math.abs(n) < 1 ? 6 : 2});
const sgn = n => (n >= 0 ? "+" : "") + fmt(n);
const cls = n => n >= 0 ? "up" : "dn";

function toast(t) { const el = $('toast'); el.textContent = t; el.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove('show'), 2600); }

async function api(path, body) {
  const opt = {headers: {"X-Init-Data": INIT, "Content-Type": "application/json"}};
  if (body !== undefined) { opt.method = "POST"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let j = {}; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(j.error || ("Xato " + r.status));
  return j;
}

/* ---------- chart ---------- */
const chartEl = $('chart');
const chart = LightweightCharts.createChart(chartEl, {
  width: chartEl.clientWidth, height: 320,
  layout: {background: {type: 'solid', color: '#0b0e11'}, textColor: '#848e9c', fontSize: 11},
  grid: {vertLines: {color: '#171c22'}, horzLines: {color: '#171c22'}},
  rightPriceScale: {borderColor: '#222a33'},
  timeScale: {borderColor: '#222a33', timeVisible: true, secondsVisible: false},
  crosshair: {mode: 0}
});
const series = chart.addCandlestickSeries({
  upColor: '#0ecb81', downColor: '#f6465d', borderVisible: false,
  wickUpColor: '#0ecb81', wickDownColor: '#f6465d'
});
new ResizeObserver(() => chart.applyOptions({width: chartEl.clientWidth})).observe(chartEl);

function setPrice(p) { $('price').firstChild.nodeValue = fmt(p); $('sym').textContent = SYM[coin]; }

async function loadCandles() {
  const my = ++epoch;
  series.setData([]);
  try {
    const d = await api(`/api/candles?coin=${coin}&tf=${tf}&limit=300`);
    if (my !== epoch) return;
    series.setData(d.map(tz));
    chart.timeScale().fitContent();
    if (d.length) setPrice(d[d.length - 1].close);
    drawLines();
  } catch (e) { toast(e.message); }
}

async function pollCandles() {
  const my = epoch;
  try {
    const d = await api(`/api/candles?coin=${coin}&tf=${tf}&limit=3`);
    if (my !== epoch) return;
    d.forEach(x => series.update(tz(x)));
    if (d.length) setPrice(d[d.length - 1].close);
  } catch (e) {}
}

function drawLines() {
  lines.forEach(l => { try { series.removePriceLine(l); } catch (e) {} });
  lines = [];
  const add = (price, color, title, style) => {
    if (price == null) return;
    lines.push(series.createPriceLine({price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title}));
  };
  const a = state && state.analysis && state.analysis[coin];
  if (a && a.action && a.action !== "WAIT" && a.sl) {
    add(a.price, '#f0b90b', 'Signal', 0);
    add(a.sl, '#f6465d', 'SL AI', 2);
    add(a.tp, '#0ecb81', 'TP AI', 2);
  }
  ((state && state.positions) || []).filter(p => p.coin === coin).forEach(p => {
    add(p.entry, '#eaecef', `#${p.id} ${p.side}`, 0);
    add(p.sl, '#f6465d', `SL #${p.id}`, 2);
    add(p.tp, '#0ecb81', `TP #${p.id}`, 2);
  });
}

/* ---------- UI ---------- */
function buildTabs() {
  $('tabs').innerHTML = COINS.map(c => `<div class="tab ${c === coin ? 'act' : ''}" data-c="${c}">${c}</div>`).join('');
  $('tfs').innerHTML = TFS.map(t => `<div class="tf ${t === tf ? 'act' : ''}" data-t="${t}">${t}</div>`).join('');
}
$('tabs').addEventListener('click', e => { const c = e.target.dataset.c; if (!c || c === coin) return; coin = c; buildTabs(); renderSignal(); loadCandles(); });
$('tfs').addEventListener('click', e => { const t = e.target.dataset.t; if (!t || t === tf) return; tf = t; buildTabs(); loadCandles(); });

function renderSignal() {
  const a = state && state.analysis && state.analysis[coin];
  const b = $('sigBadge');
  if (!a) {
    b.className = 'badge b-WAIT'; b.textContent = 'Kutilmoqda';
    $('sigConf').textContent = ''; $('sigReason').textContent = 'Hali tahlil qilinmagan. Pastdagi tugmani bosing.'; $('sigLv').innerHTML = '';
    return;
  }
  b.className = 'badge b-' + a.action;
  b.textContent = a.action === 'BUY' ? '🟢 BUY' : a.action === 'SELL' ? '🔴 SELL' : '⏸ KUTISH';
  $('sigConf').textContent = 'Ishonch ' + (a.conf != null ? a.conf : '?') + '%';
  $('sigReason').textContent = a.reason || '';
  $('sigLv').innerHTML = (a.action !== 'WAIT' && a.sl)
    ? `<div><span>Kirish</span><b>${fmt(a.price)}</b></div><div><span>Stop loss</span><b class="dn">${fmt(a.sl)}</b></div><div><span>Take profit</span><b class="up">${fmt(a.tp)}</b></div>`
    : '';
}

function renderState() {
  if (!state) return;
  $('bal').textContent = fmt(state.balance) + ' $';
  $('eq').textContent = fmt(state.equity) + ' $';
  const o = $('opnl'); o.textContent = sgn(state.open_pnl) + ' $'; o.className = cls(state.open_pnl);
  const c = $('cpnl'); c.textContent = sgn(state.closed_pnl) + ' $'; c.className = cls(state.closed_pnl);
  const st = state.stats || {n: 0, wins: 0};
  $('cnt').textContent = st.n;
  $('wr').textContent = st.n ? Math.round(100 * st.wins / st.n) + '%' : '—';
  $('autoSw').classList.toggle('on', !!state.auto);
  const P = state.positions || [];
  $('positions').innerHTML = P.length ? P.map(p => `
    <div class="pos">
      <div class="row">
        <div><b>${p.coin}</b> <span class="badge b-${p.side}" style="padding:2px 8px;font-size:11px">${p.side}</span></div>
        <div class="row"><span class="pnl ${cls(p.pnl)}">${sgn(p.pnl)} $</span><button class="x" data-id="${p.id}">Yopish</button></div>
      </div>
      <div class="sub">#${p.id} · kirish ${fmt(p.entry)} · hozir ${fmt(p.price)}<br>SL ${fmt(p.sl)} · TP ${fmt(p.tp)} · hajm ${fmt(p.margin)} $</div>
    </div>`).join('') : '<div class="empty">Ochiq savdo yo\'q</div>';
  renderSignal();
  drawLines();
}

async function refreshState() {
  try { state = await api('/api/state'); renderState(); } catch (e) {}
}

$('positions').addEventListener('click', async e => {
  const id = e.target.dataset.id; if (!id || busy) return;
  busy = true;
  try { const r = await api('/api/close', {id: Number(id)}); toast('Yopildi: ' + sgn(r.pnl) + ' $'); await refreshState(); }
  catch (err) { toast(err.message); }
  busy = false;
});

async function trade(side) {
  if (busy) return; busy = true;
  $('buyBtn').disabled = $('sellBtn').disabled = true;
  try { const r = await api('/api/trade', {coin, side}); toast(`#${r.id} ${coin} ${side} ochildi`); await refreshState(); }
  catch (err) { toast(err.message); }
  busy = false; $('buyBtn').disabled = $('sellBtn').disabled = false;
}
$('buyBtn').onclick = () => trade('BUY');
$('sellBtn').onclick = () => trade('SELL');

$('anaBtn').onclick = async () => {
  if (busy) return; busy = true;
  const btn = $('anaBtn'); btn.disabled = true; btn.textContent = '⏳ Tahlil qilinmoqda...';
  try { const r = await api('/api/analyze', {coin}); if (r.cached) toast('Tahlil hozirgina yangilangan'); await refreshState(); }
  catch (err) { toast(err.message); }
  btn.disabled = false; btn.textContent = '🧠 Qayta tahlil qilish'; busy = false;
};

$('autoSw').onclick = async () => {
  const on = !$('autoSw').classList.contains('on');
  try { await api('/api/auto', {on}); toast(on ? 'Avto rejim yoqildi' : 'Avto rejim o\'chirildi'); await refreshState(); }
  catch (err) { toast(err.message); }
};

if (INIT) {
  buildTabs();
  loadCandles();
  refreshState();
  setInterval(pollCandles, 4000);
  setInterval(refreshState, 5000);
                        }
