const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const token = $('meta[name=token]').content, form = $('#options');
const NAMES = { mine: 'My handwriting', f912z: 'Neat print', xq3p1: 'Slanted' };
const NOTE = ['Drop your answers here.', '', 'Word or PDF, with graphs,', 'tables and equations.', '', 'Or click to choose a file.'];
let S = { parts: [], options: {}, styles: [] }, working = false, written = '', src = 1, figures = {};

const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null)); return e; };
const link = (path, q = {}) => `${path}?${new URLSearchParams({ ...q, t: token, v: S.version || 0 })}`;

async function call(path, body, raw) {
  const r = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers: { 'X-Token': token }, body: raw ? body : body && JSON.stringify(body) }).catch(() => null);
  if (!r) throw new Error('The app stopped answering. Close this window and open it again.');
  const j = await r.json(); if (!r.ok) throw new Error(j.problem); return j;
}

function say(text, bad, action) {
  const d = make('div', { className: bad ? 'bad' : '' }, make('span', { textContent: text })), off = () => d.remove();
  d.append(make('button', { type: 'button', textContent: action ? action[0] : 'Close', onclick: () => { off(); if (action) action[1](); } }));
  $('#say').replaceChildren(d); if (!bad) setTimeout(off, 7000);
}

async function during(text, job) {
  if (working) return; working = true; $('#busy').hidden = false; $('#busytext').textContent = text; buttons();
  const tick = setInterval(async () => { try { const s = (await call('/status')).status; if (s) $('#busytext').textContent = s; } catch { } }, 700);
  try { return await job(); } catch (e) { say(e.message, true); } finally { clearInterval(tick); working = false; $('#busy').hidden = true; buttons(); }
}

function buttons() {
  const has = S.parts.length > 0, now = JSON.stringify([read(), figures]);
  $('#write').disabled = working || !has; $('#pick').disabled = $('#start').disabled = working; $('#save').disabled = working || !S.pages;
  $('#stale').hidden = !S.pages || now === written; $('#write').textContent = S.pages ? 'Write pages again' : 'Write pages';
}

// ---- settings
function read() {
  const o = {};
  for (const e of form.elements) if (e.name) { if (e.type === 'radio') { if (e.checked) o[e.name] = e.value; } else o[e.name] = e.type === 'checkbox' ? e.checked : e.type === 'range' || e.type === 'number' ? Number(e.value) : e.value; }
  return o;
}
function fill(o) {
  $('#style').replaceChildren(...S.styles.map(s => make('option', { value: s, textContent: S.names?.[s] || NAMES[s] || s })));
  for (const e of form.elements) if (e.name in o) { if (e.type === 'radio') e.checked = e.value === o[e.name]; else if (e.type === 'checkbox') e.checked = o[e.name]; else e.value = o[e.name]; }
  shown();
}
function shown() {
  const o = read(); $('#graphopts').classList.toggle('off', !o.graphs); $$('#graphopts input').forEach(e => e.disabled = !o.graphs);
  $('#paperopts').classList.toggle('off', !o.real); $$('#paperopts input, #paperopts select').forEach(e => e.disabled = !o.real);
  $('#clearrow').hidden = o.style === 'mine' || o.style.startsWith('own-'); $('output[for=size]').textContent = `${o.size.toFixed(1)} mm`; $('output[for=neatness]').textContent = `${Math.round(o.neatness * 100)}%`; $('output[for=amount]').textContent = `${Math.round(o.amount * 100)}%`; $('output[for=noise]').textContent = `${Math.round(o.noise * 100)}%`; for (const k of ['crossed', 'slips', 'spelling']) $(`output[for=${k}]`).textContent = o[k] ? `${o[k]} a page` : 'Off'; buttons();
}
function note() { $('#note').src = link('/note', { style: $('#style').value, text: NOTE.join('|') }); $('#note').alt = NOTE.filter(Boolean).join(' '); }
form.addEventListener('input', e => { shown(); if (e.target.name === 'style') note(); if (e.target.name === 'pen') call('/look', read()).then(note).catch(() => {}); });
form.addEventListener('change', async e => { if (['style', 'pen', 'colours', 'shade', 'uneven', 'size', 'neatness', 'seed', 'graphs'].includes(e.target.name) && document.body.dataset.view === 'graphs') drawGraphs(); });
form.addEventListener('submit', e => e.preventDefault());

// ---- adding a file
async function add(f) {
  if (!f) return;
  const s = await during('Reading your file', () => call(`/open?name=${encodeURIComponent(f.name)}`, f, true));
  if (!s) return; S = s; figures = {}; written = ''; src = 1; $('#filename').textContent = S.name; $('#pick').textContent = 'Change file'; $('#tabs').hidden = false;
  $('#tabs [data-go=graphs]').hidden = !S.parts.some(p => p.kind === 'image'); $('#pages').replaceChildren(make('p', { className: 'onmat', textContent: 'Choose your settings, then press Write pages.' })); check(); go('check'); buttons();
}
$('#pick').onclick = $('#start').onclick = () => $('#file').click();
$('#file').onchange = e => { add(e.target.files[0]); e.target.value = ''; };
let depth = 0; const dragging = e => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
addEventListener('dragenter', e => { if (dragging(e)) { depth++; $('#drop').hidden = false; } });
addEventListener('dragleave', e => { if (dragging(e) && --depth <= 0) { depth = 0; $('#drop').hidden = true; } });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); depth = 0; $('#drop').hidden = true; if (working) return; if (document.body.dataset.view === 'hand') photos([...e.dataTransfer.files]); else add(e.dataTransfer.files[0]); });

// ---- views
function go(v) { document.body.dataset.view = v; $$('#tabs button').forEach(b => b.setAttribute('aria-current', b.dataset.go === v)); if (v === 'graphs') drawGraphs(); }
$('#tabs').onclick = e => { if (e.target.dataset.go) go(e.target.dataset.go); };

function report(r) {
  const box = $('#report'); box.replaceChildren();
  for (const [k, cls, one, many] of [['missed', 'missed', 'thing will not be handwritten', 'things will not be handwritten'], ['check', 'look', 'thing to compare with your file', 'things to compare with your file'], ['info', '', 'note', 'notes']])
    if (r && r[k].length) box.append(make('details', { className: cls, open: k === 'missed' && r[k].length < 9 }, make('summary', { textContent: `${r[k].length} ${r[k].length === 1 ? one : many}` }), make('ul', {}, ...r[k].map(t => make('li', { textContent: t })))));
}

function check() {
  report(S.report); $('#source').hidden = !S.source; if (S.source) source(src);
  $('#parts').replaceChildren(...S.parts.map(p => {
    const li = make('li', { className: p.kind }); li.dataset.page = p.page;
    if ('text' in p) li.append(line(p));
    else if (p.kind === 'table') li.append(make('table', {}, make('tbody', {}, ...p.rows.map((r, y) => make('tr', {}, ...r.map((c, x) => { const td = make('td'); td.append(make('button', { type: 'button', className: 'text', textContent: c || '\u00a0', title: 'Edit this cell', onclick: () => editor(td, c, t => call('/cell', { n: p.n, r: y, c: x, text: t })) })); return td; }))))));
    else li.append(make('span', { textContent: p.kind === 'image' ? (p.lines ? 'Graph or diagram' : 'Picture, kept as it is') : 'A picture that could not be read: an empty box marks its place' }));
    li.append(make('button', { type: 'button', className: 'leave', textContent: 'Leave out', onclick: () => leave(p.n) })); return li;
  })); here();
}
function line(p) {
  const b = make('button', { type: 'button', className: 'text', title: 'Edit this text' }); if (p.label) b.append(p.label);
  for (const t of p.text.split(/(\[formula \d+\]|\^\{[^{}]*\}|_\{[^{}]*\})/)) {
    const f = t.match(/^\[formula (\d+)\]$/), s = t.match(/^([\^_])\{(.*)\}$/);
    b.append(f ? make('span', { className: 'f', textContent: p.formulas[f[1] - 1] || 'formula' }) : s ? make(s[1] === '^' ? 'sup' : 'sub', { textContent: s[2] }) : t);
  }
  b.onclick = () => editor(b.parentElement, p.text, t => call('/edit', { n: p.n, text: t }), p.formulas); return b;
}
function editor(box, text, send, formulas) {
  const old = [...box.childNodes], a = make('textarea', { value: text, rows: Math.min(12, Math.ceil(text.length / 60) + 1) }); a.setAttribute('aria-label', 'Text');
  const back = () => { box.replaceChildren(...old); $('.text', box)?.focus(); };
  const save = async () => { try { const y = $('#check').scrollTop, r = S.report; S = await send(a.value); S.report = r; written = S.pages ? 'edited' : ''; check(); buttons(); $('#check').scrollTop = y; } catch (e) { say(e.message, true); a.focus(); } };
  a.onkeydown = e => { if (e.key === 'Escape') back(); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save(); };
  box.replaceChildren(a, formulas?.length || /[\^_]\{/.test(text) ? make('p', { className: 'key', textContent: [...(formulas || []).map((f, i) => `[formula ${i + 1}] is ${f}`), '^{2} is raised, _{2} is lowered'].join('. ') + '.' }) : null, make('div', { className: 'edit' }, make('button', { type: 'button', className: 'quiet', textContent: 'Keep changes', onclick: save }), make('button', { type: 'button', className: 'quiet', textContent: 'Cancel', onclick: back }))); a.focus();
}
async function leave(n) {
  const r = S.report, y = $('#check').scrollTop, again = s => { S = s; S.report = r; figures = {}; written = S.pages ? 'edited' : ''; check(); buttons(); $('#check').scrollTop = y; };
  try { again(await call('/drop', { n })); say('Left out.', false, ['Put it back', async () => { try { again(await call('/undrop', {})); } catch (e) { say(e.message, true); } }]); } catch (e) { say(e.message, true); }
}
function source(n) { src = Math.min(S.source, Math.max(1, n)); $('#srcimg').src = link('/source', { n: src - 1 }); $('#srcimg').alt = `Your file, page ${src}`; $('#srcno').textContent = `Your file, page ${src} of ${S.source}`; $('#prev').disabled = src === 1; $('#next').disabled = src === S.source; here(); }
function here() { $$('#parts > li').forEach(l => l.classList.toggle('here', S.source > 0 && Number(l.dataset.page) === src)); }
const jump = n => { source(n); const l = $('#parts > li.here'); if (l) $('#check').scrollTop += l.getBoundingClientRect().top - $('#check').getBoundingClientRect().top - 60; };
$('#prev').onclick = () => jump(src - 1); $('#next').onclick = () => jump(src + 1);

// ---- graphs
let round = 0;
async function drawGraphs() {
  const me = ++round, list = S.parts.filter(p => p.kind === 'image'), o = read(), box = $('#graphs'); if (!list.length) return;
  try { await call('/look', o); } catch (e) { return say(e.message, true); }
  if (me !== round) return; const y = box.scrollTop;
  box.replaceChildren(...list.map((p, i) => {
    if (!p.lines) return make('div', { className: 'graph' }, make('p', { textContent: `Picture ${i + 1} is a photo or image file, not real lines, so it stays as it is.` }), make('img', { src: link('/figure', { n: p.n, hand: 0 }), alt: `Picture ${i + 1}`, loading: 'lazy' }));
    const hand = figures[p.n] ?? o.graphs, pick = (v, t) => make('label', {}, make('span', {}, make('input', { type: 'radio', name: `g${p.n}`, checked: hand === v, onchange: () => { figures[p.n] = v; buttons(); } }), t), make('img', { src: link('/figure', { n: p.n, hand: v ? 1 : 0, r: me }), alt: `Graph ${i + 1}, ${t.toLowerCase()}`, loading: 'lazy' }));
    return make('div', { className: 'graph', role: 'radiogroup' }, make('div', { className: 'pair' }, pick(true, 'Drawn by hand'), pick(false, 'Original')));
  })); box.scrollTop = y;
}

// ---- my own handwriting
let P = { pages: [], all: [] }, before = 'empty';
$('#teach').onclick = async () => { before = document.body.dataset.view === 'hand' ? before : document.body.dataset.view; go('hand'); try { P = await call('/pile'); pile(); } catch (e) { say(e.message, true); } };
$('#handback').onclick = () => go(before);
$('#getsheet').onclick = async () => { const r = await during('Making the sheet', () => call('/sheet', {})); if (!r) return; if (r.download) { make('a', { href: link('/sheet.pdf'), download: r.download }).click(); say('Sheet saved to your downloads. Print it at 100% on A4.'); } else if (r.saved) say(`Sheet saved: ${r.saved}. Print it at 100% on A4.`); };
$('#addphotos').onclick = () => $('#photos').click();
$('#photos').onchange = e => { const f = [...e.target.files]; e.target.value = ''; photos(f); };
async function photos(list) {
  const bad = [];
  for (const [i, f] of list.entries()) await during(`Reading photo ${i + 1} of ${list.length}`, async () => { try { P = await call(`/photo?name=${encodeURIComponent(f.name)}`, f, true); pile(); } catch (e) { bad.push(`${f.name}: ${e.message}`); } });
  if (bad.length) say(bad.join(' '), true); else if (list.length) say(list.length === 1 ? 'Photo read.' : `${list.length} photos read.`);
}
function pile() {
  const some = P.pages.length > 0, y = $('#hand').scrollTop; $('#lettersstep').hidden = $('#namestep').hidden = !some; $('#addphotos').textContent = some ? 'Add more photos' : 'Add photos';
  $('#havepages').textContent = some ? `Read so far: page ${P.pages.map(n => n + 1).join(', ')} of ${P.all.length}.${P.pages.includes(0) ? '' : ' Page 1 is still needed.'}` : '';
  const tips = []; if (some) {
    if (P.alike.length) tips.push(`These look alike in your writing: ${P.alike.map(a => `${a[0]} and ${a[1]}`).join(', ')}. In homework they could be misread, so consider writing one of them more clearly.`);
    const none = P.chars.filter(c => c.page === 0 && !c.v.some(v => v.on)).map(c => c.c); if (none.length) tips.push(`No usable version of: ${none.join(' ')}. A neat print letter is used instead.`);
    if (P.pages.includes(0) && !P.spacing) tips.push('Your word spacing could not be measured from the sentence, so usual spacing is used.'); if (P.notes.length) tips.push(P.notes.join('\n'));
  }
  $('#lettertips').replaceChildren(...tips.map(t => make('p', { textContent: t })));
  $('#letters').replaceChildren(...P.pages.map(n => make('div', {}, make('h4', { textContent: P.all[n] }), make('div', { className: 'chars' }, ...P.chars.filter(c => c.page === n).map(letter))))); $('#hand').scrollTop = y;
  const own = Object.entries(S.names || {}); $('#owned').replaceChildren(...own.length ? [make('h3', { textContent: 'Handwriting you added' }), make('ul', {}, ...own.map(([i, t]) => make('li', {}, make('span', { textContent: t + (S.borrowed?.[i] ? `, missing ${[...S.borrowed[i]].join(' ')}` : '') }), forgetter(i, t))))] : []);
}
function forgetter(i, t) {
  const b = make('button', { type: 'button', className: 'plainlink', textContent: 'Delete' });
  b.onclick = async () => { if (b.textContent === 'Delete') { b.textContent = `Really delete ${t}?`; b.onblur = () => b.textContent = 'Delete'; return; } try { S = await call('/forget', { id: i }); fill(S.options); note(); pile(); say(`${t} deleted.`); } catch (e) { say(e.message, true); } }; return b;
}
function letter(c) {
  const box = make('div', { className: 'char' + (c.v.length ? '' : ' none') }, make('b', { textContent: c.c })); if (!c.v.length) box.append(make('i', { textContent: 'empty' }));
  c.v.forEach((v, k) => { const all = v.s.flat(), x = all.map(p => p[0]), w = 11.4, l = (Math.min(...x) + Math.max(...x)) / 2 - w / 2;
    const b = make('button', { type: 'button', title: v.on ? 'Leave this one out' : 'Use this one' }); b.setAttribute('aria-pressed', v.on); b.setAttribute('aria-label', `${c.c}, version ${k + 1}`);
    b.innerHTML = `<svg viewBox="${l} -8 ${w} 12.4" aria-hidden="true">${v.s.map(q => `<path d="M${(q.length > 1 ? q : [q[0], q[0]]).map(p => p.map(Number).join(' ')).join('L')}"/>`).join('')}</svg>`;
    b.onclick = async () => { try { P = await call('/pick', { c: c.c, k, on: !v.on }); pile(); } catch (e) { say(e.message, true); } }; box.append(b); }); return box;
}
$('#nameform').onsubmit = async e => { e.preventDefault(); const s = await during('Saving your handwriting', () => call('/learn', { name: $('#handname').value })); if (!s) return; const rep = S.report; S = s; S.report = rep; P = { pages: [], all: P.all }; fill(S.options); note(); pile(); go(before); say('Your handwriting is ready and selected.'); };

// ---- pages
$('#write').onclick = async () => {
  const o = read(), sent = JSON.stringify([o, figures]), s = await during('Writing the pages', () => call('/write', { options: o, figures }));
  if (!s) return; S = s; written = sent; const y = $('#pages').scrollTop;
  $('#pages').replaceChildren(...Array.from({ length: S.pages }, (_, n) => make('img', { className: 'a4', src: link('/page', { n }), alt: `Page ${n + 1} of ${S.pages}`, loading: 'lazy' })));
  report(S.report); go('pages'); $('#pages').scrollTop = y; buttons();
  const m = S.report.missed.length; say(m ? `${S.pages} pages written. ${m} ${m === 1 ? 'thing is' : 'things are'} not handwritten.` : `${S.pages} ${S.pages === 1 ? 'page' : 'pages'} written.`, false, m ? ['See the list', () => { go('check'); $('#check').scrollTop = 0; }] : undefined);
};
$('#save').onclick = async () => {
  try { const r = await call('/save', {}); if (r.download) { make('a', { href: link('/pages.pdf'), download: r.download }).click(); say('PDF saved to your downloads.'); } else if (r.saved) say(`PDF saved: ${r.saved}`); } catch (e) { say(e.message, true); }
};

(async () => { try { S = await call('/state'); fill(S.options); note(); $('#mistakes').open = ['crossed', 'slips', 'spelling'].some(k => S.options[k]); if (S.parts.length) { $('#filename').textContent = S.name; $('#tabs').hidden = false; $('#pick').textContent = 'Change file'; $('#tabs [data-go=graphs]').hidden = !S.parts.some(p => p.kind === 'image'); check(); go('check'); } buttons(); } catch (e) { say(e.message, true); } })();
