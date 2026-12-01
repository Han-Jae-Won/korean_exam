import { html, render, useState, useEffect, useRef } from './vendor/preact.js';

const MARK = '①②③④⑤';
let toast = () => {};

async function api(path, opt = {}) {
  const o = { method: opt.method || (opt.body ? 'POST' : 'GET'), headers: {} };
  if (opt.form) { o.method = 'POST'; o.body = opt.form; }
  else if (opt.body) { o.body = JSON.stringify(opt.body); o.headers['content-type'] = 'application/json'; }
  const r = await fetch('/api' + path, o);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(typeof j.detail === 'string' ? j.detail : `오류 ${r.status}`); e.status = r.status; throw e; }
  return j;
}
const guard = f => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message); } };
const go = h => { location.hash = h; };
const won = n => Math.round(n || 0).toLocaleString('ko-KR') + '원';

function App() {
  const [me, setMe] = useState(null), [hash, setHash] = useState(location.hash), [msg, setMsg] = useState('');
  toast = t => { setMsg(t); clearTimeout(toast.t); toast.t = setTimeout(() => setMsg(''), 4200); };
  const load = () => api('/me').then(setMe).catch(() => setMe(false));
  useEffect(() => { load(); const f = () => setHash(location.hash); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f); }, []);
  if (me === null) return null;
  if (!me) return html`<${Login} done=${load} />${msg && html`<div class="msg" role="status">${msg}</div>`}`;
  const [page, id] = (hash.slice(1) || 'make').split('/');
  const V = { make: Make, sets: Sets, set: SetView, bank: Bank, materials: Materials, material: Material, schools: Schools, settings: Settings }[page] || Make;
  const on = { set: 'sets', material: 'materials' }[page] || page;
  return html`<div class="shell">
    <nav><div class="brand">${me.academy}<br/>출제실</div>
      ${[['make', '변형 문제 만들기'], ['sets', '만든 문제 세트'], ['bank', '문제 은행'], ['materials', '수업 자료'], ['schools', '학교별 출제 경향'], ['settings', 'AI 설정·사용량']].map(([k, t]) =>
        html`<a href=${'#' + k} class=${on === k ? 'on' : ''}>${t}</a>`)}
      <div class="who">${me.user.name}<br/>AI 구성: ${me.profiles[me.profile].label}<br/><button onClick=${() => api('/logout', { method: 'POST' }).then(load)}>로그아웃</button></div>
    </nav>
    <main><${V} me=${me} id=${+id} reload=${load} key=${hash} /></main>
    ${msg && html`<div class="msg" role="status">${msg}</div>`}
  </div>`;
}

function Login({ done }) {
  const [f, set] = useState({ login: '', pw: '' });
  const go = guard(async e => { e.preventDefault(); await api('/login', { body: f }); done(); });
  return html`<div class="login"><form class="panel" onSubmit=${go}><h1>출제실 로그인</h1>
    <div class="field"><label for="lg">아이디</label><input id="lg" autocomplete="username" value=${f.login} onInput=${e => set({ ...f, login: e.target.value })} /></div>
    <div class="field"><label for="pw">비밀번호</label><input id="pw" type="password" autocomplete="current-password" value=${f.pw} onInput=${e => set({ ...f, pw: e.target.value })} /></div>
    <button class="pri" style="width:100%">로그인</button></form></div>`;
}

/* ---------- 지문 입력 (공용) ---------- */
let seq = 0;
const blank = x => ({ key: ++seq, title: '', author: '', kind: '독서', text: '', figures: [], counts: { 하: 1, 중: 1, 상: 1 }, ...x });
const dataUrl = f => new Promise(r => { const d = new FileReader(); d.onload = () => r(d.result); d.readAsDataURL(f); });

function usePassages() {
  const [list, setList] = useState([]);
  const patch = (key, p) => setList(l => l.map(x => x.key === key ? { ...x, ...p } : x));
  const remove = key => setList(l => l.filter(x => x.key !== key));
  const addImage = async file => {
    const img = await dataUrl(file), c = blank({ img, busy: true });
    setList(l => [...l, c]);
    const form = new FormData(); form.append('file', file, 'paste.png');
    try { const r = await api('/ocr', { form }); patch(c.key, { text: r.text, doubts: r.doubts, busy: false }); }
    catch (e) { patch(c.key, { busy: false }); toast(e.message); }
  };
  const addText = t => {
    const parts = t.split(/\n\s*[-=]{3,}\s*\n/).map(x => x.trim()).filter(Boolean);
    setList(l => [...l, ...parts.map(text => blank({ text }))]);
  };
  useEffect(() => {
    const f = e => {
      if (document.querySelector('.modal')) return;
      const imgs = [...(e.clipboardData?.items || [])].filter(i => i.type.startsWith('image/')).map(i => i.getAsFile());
      if (imgs.length) { e.preventDefault(); imgs.forEach(addImage); return; }
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName)) return;
      const t = e.clipboardData?.getData('text/plain');
      if (t && t.trim().length > 20) { e.preventDefault(); addText(t); }
    };
    addEventListener('paste', f); return () => removeEventListener('paste', f);
  }, []);
  return { list, patch, remove, addImage, addText, add: x => setList(l => [...l, blank(x)]) };
}

function Shot({ c, patch }) {
  const box = useRef(), [s, setS] = useState(null);
  const at = e => { const r = box.current.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height].map(v => Math.max(0, Math.min(1, v))); };
  const down = e => { e.preventDefault(); const [x, y] = at(e); setS([x, y, x, y]); };
  const move = e => { if (s) { const [x, y] = at(e); setS([s[0], s[1], x, y]); } };
  const up = () => {
    if (!s) return;
    const [x, y, w, h] = [Math.min(s[0], s[2]), Math.min(s[1], s[3]), Math.abs(s[0] - s[2]), Math.abs(s[1] - s[3])];
    setS(null);
    if (w < .03 || h < .01) return;
    const im = box.current.querySelector('img'), cv = document.createElement('canvas');
    cv.width = w * im.naturalWidth; cv.height = h * im.naturalHeight;
    cv.getContext('2d').drawImage(im, x * im.naturalWidth, y * im.naturalHeight, cv.width, cv.height, 0, 0, cv.width, cv.height);
    patch(c.key, { figures: [...c.figures, { data: cv.toDataURL('image/png'), caption: '' }] });
  };
  return html`<div><div class="shot"><div class="in" ref=${box} onMouseDown=${down} onMouseMove=${move} onMouseUp=${up} onMouseLeave=${up}>
    <img src=${c.img} alt="붙여 넣은 시험지" draggable=${false} />
    ${s && html`<div class="sel" style=${{ left: Math.min(s[0], s[2]) * 100 + '%', top: Math.min(s[1], s[3]) * 100 + '%', width: Math.abs(s[0] - s[2]) * 100 + '%', height: Math.abs(s[1] - s[3]) * 100 + '%' }} />`}
  </div></div><div class="sub">그림이나 도표는 마우스로 끌어 선택하면 그대로 잘라 씁니다.</div></div>`;
}

function Cards({ ps }) {
  return html`<div class="drop"><kbd>Ctrl</kbd> + <kbd>V</kbd> 로 지문 글이나 시험지 캡처를 붙여 넣으세요
      <div class="sub">여러 지문은 이어서 붙여 넣거나, 글 사이에 --- 줄을 넣으면 나뉩니다.</div>
      <div class="row" style="justify-content:center;margin-top:10px"><button onClick=${() => ps.add({})}>직접 입력</button>
        <label class="row" style="display:inline-flex"><input type="file" accept="image/*" multiple style="display:none" onChange=${e => { [...e.target.files].forEach(ps.addImage); e.target.value = ''; }} />
        <span style="border:1px solid var(--line);border-radius:6px;padding:7px 14px;background:#fff;color:var(--ink);font-size:15px;cursor:pointer">이미지 파일 선택</span></label></div></div>
    ${ps.list.map((c, i) => html`<section class="panel card" key=${c.key}>
      <div class="row"><h2 style="margin:0">지문 ${i + 1}</h2><span class="sp" /><button class="link" onClick=${() => ps.remove(c.key)}>지문 빼기</button></div>
      <div class="grid" style="margin-top:10px">
        <div><label>제목</label><input value=${c.title} placeholder="작품명이나 글 제목" onInput=${e => ps.patch(c.key, { title: e.target.value })} /></div>
        <div><label>지은이</label><input value=${c.author} onInput=${e => ps.patch(c.key, { author: e.target.value })} /></div>
        <div><label>갈래</label><select value=${c.kind} onChange=${e => ps.patch(c.key, { kind: e.target.value })}>${['독서', '문학'].map(x => html`<option value=${x}>${x}</option>`)}</select></div></div>
      <div class=${'body' + (c.img ? ' img' : '')}>
        ${c.img && html`<${Shot} c=${c} patch=${ps.patch} />`}
        ${c.busy ? html`<div class="reading">AI가 글자를 읽는 중입니다</div>`
        : html`<div><textarea aria-label="지문" rows=${c.img ? 18 : 10} value=${c.text} onInput=${e => ps.patch(c.key, { text: e.target.value })} />
          <div class="sub">${c.text.length.toLocaleString()}자${c.img ? ' · 원본과 대조해 틀린 글자를 고쳐 주세요' : ''}</div>${c.doubts?.length > 0 && html`<div class="doubt"><b>두 번 읽은 결과가 다른 곳</b>${c.doubts.slice(0, 12).map(([a, b]) => html`<span>${a || '(없음)'} / ${b || '(없음)'}</span>`)}</div>`}</div>`}
      </div>
      ${c.figures.length > 0 && html`<div class="figs">${c.figures.map((f, k) => html`<div><img src=${f.data} alt="지문 속 그림" /><button aria-label="그림 빼기" onClick=${() => ps.patch(c.key, { figures: c.figures.filter((_, n) => n !== k) })}>×</button></div>`)}</div>`}
    </section>`)}`;
}
const save = c => api('/passages', { body: { title: c.title, author: c.author, kind: c.kind, text: c.text, figures: c.figures } });

function Progress({ id, done }) {
  const [j, setJ] = useState(null), box = useRef();
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try { const x = await api('/jobs/' + id); if (stop) return; setJ(x); if (x.status === 'done') return done(x.result); if (x.status === 'failed') return toast(x.error); } catch {}
      if (!stop) setTimeout(tick, 900);
    };
    tick(); return () => { stop = true; };
  }, [id]);
  useEffect(() => { if (box.current) box.current.scrollTop = 1e9; }, [j]);
  if (!j) return null;
  const pc = j.total ? Math.round(j.done / j.total * 100) : 0;
  return html`<section class="panel" id="progress"><div class="row"><h2 style="margin:0">${j.status === 'queued' ? '앞선 작업을 기다리는 중' : j.status === 'failed' ? '중단됨' : '진행 중'}</h2><span class="sp" /><span class="sub">${j.done} / ${j.total}</span></div>
    <div class="bar" role="progressbar" aria-valuenow=${pc}><i style=${{ width: pc + '%' }} /></div>
    ${j.error && html`<p class="log"><span class="bad">${j.error}</span></p>`}
    <div class="log" ref=${box}>${j.log.map(l => html`<div class=${l.kind}><time>${l.t}</time><span>${l.text}</span></div>`)}</div></section>`;
}

function Make({ me }) {
  const ps = usePassages();
  const [f, setF] = useState({ school_id: me.schools[0]?.id, grade: 2, title: '', mix: 0 }), [job, setJob] = useState(null), [busy, setBusy] = useState(false);
  const total = ps.list.reduce((s, c) => s + Object.values(c.counts).reduce((a, b) => a + (+b || 0), 0), 0);
  const start = guard(async () => {
    setBusy(true);
    try {
      const blocks = [];
      for (const c of ps.list) blocks.push({ passage_id: (await save(c)).id, counts: c.counts });
      const sc = me.schools.find(s => s.id === +f.school_id);
      const r = await api('/sets', { body: { ...f, school_id: +f.school_id, title: f.title || `${sc?.name || ''} ${f.grade}학년 변형 문제`, blocks } });
      setJob(r); scrollTo(0, 0);
    } finally { setBusy(false); }
  });
  if (job) return html`<h1>문제를 만들고 검증하는 중</h1><${Progress} id=${job.job} done=${() => go('set/' + job.id)} />`;
  return html`<h1>변형 문제 만들기</h1><div class="two"><div><${Cards} ps=${ps} /></div>
    <aside class="panel" style="position:sticky;top:20px">
      <div class="field"><label for="sc">학교</label><select id="sc" value=${f.school_id} onChange=${e => setF({ ...f, school_id: e.target.value })}>${me.schools.map(s => html`<option value=${s.id}>${s.name}</option>`)}</select></div>
      <div class="field"><label for="gr">학년</label><select id="gr" value=${f.grade} onChange=${e => setF({ ...f, grade: +e.target.value })}>${[1, 2, 3].map(g => html`<option value=${g}>${g}학년</option>`)}</select></div>
      <div class="field"><label for="tt">세트 제목</label><input id="tt" value=${f.title} placeholder="비우면 자동으로 짓습니다" onInput=${e => setF({ ...f, title: e.target.value })} /></div>
      <h2 style="margin-top:18px">지문별 문항 수</h2>
      ${!ps.list.length ? html`<p class="sub">지문을 넣으면 나타납니다.</p>` : html`<div class="cnt sub"><span /><span style="text-align:center">하</span><span style="text-align:center">중</span><span style="text-align:center">상</span></div>
      ${ps.list.map((c, i) => html`<div class="cnt"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${c.title || `지문 ${i + 1}`}</span>
        ${['하', '중', '상'].map(l => html`<input type="number" min="0" max="10" aria-label=${`${i + 1}번 지문 ${l}`} value=${c.counts[l]} onInput=${e => ps.patch(c.key, { counts: { ...c.counts, [l]: +e.target.value } })} />`)}</div>`)}`}
      <div class="field" style="margin-top:14px"><label for="mx">문제 은행에서 섞을 문항 수</label><input id="mx" type="number" min="0" max="20" value=${f.mix} onInput=${e => setF({ ...f, mix: +e.target.value })} /></div>
      <button class="pri" style="width:100%;margin-top:6px" disabled=${busy || !total || ps.list.some(c => c.busy || c.text.length < 20)} onClick=${start}>${total}문항 만들기</button>
      <p class="sub" style="margin-bottom:0">${me.profiles[me.profile].label} 구성: 출제 ${me.profiles[me.profile].models.generate}, 검증 ${me.profiles[me.profile].models.verify}</p>
    </aside></div>`;
}

/* ---------- 문항 표시 ---------- */
function Item({ it, no, checked, toggle, edit, extra }) {
  const v = it.verify || {};
  return html`<section class=${'panel q' + (checked === false ? ' off' : '')}>
    <input type="checkbox" aria-label="문항 선택" checked=${checked} onChange=${toggle} />
    <div class="qb"><div class="row" style="margin-bottom:6px"><span class=${'tag ' + (it.source === 'AI' ? it.status : '')}>${it.source === '기출' ? '기출' : it.status === 'ok' ? '검증 통과' : '확인 필요'}</span>
        <span class="tag">${it.difficulty}</span><span class="tag">${it.type}</span>${it.passage && html`<span class="sub">${it.passage}${it.school ? ' · ' + it.school + ' ' + it.grade + '학년' : ''}</span>`}
        <span class="sp" />${extra}<button class="link" onClick=${edit}>수정</button></div>
      <div class="stem">${no ? no + '. ' : ''}${it.stem}</div>
      ${it.figure_id && html`<img src=${'/api/figures/' + it.figure_id} alt="자료" />`}
      ${it.bogi && html`<div class="bogi"><b>${'<보 기>'}</b>${it.bogi}</div>`}
      <ol>${it.choices.map((c, i) => html`<li class=${i === it.answer ? 'a' : ''}>${MARK[i]} ${c}</li>`)}</ol>
      <details><summary>정답과 해설, 검증 기록</summary>
        <p>${it.explanation}</p>${it.evidence && html`<p class="sub">근거: ${it.evidence}</p>`}
        ${(it.notes || []).map((n, i) => n && html`<div>${MARK[i]} ${n}</div>`)}
        ${(v.attempts || []).length > 0 && html`<p class="sub" style="margin-bottom:0">반려 기록</p>${v.attempts.map(a => html`<div class="sub">${a.n}차 ${a.stage}: ${a.problem}</div>`)}`}
      </details></div></section>`;
}

function Edit({ it, types, close }) {
  const [f, set] = useState(() => JSON.parse(JSON.stringify({ ...it, notes: it.notes || [] })));
  const ok = guard(async () => { await api('/items/' + it.id, { method: 'PUT', body: f }); toast('저장했습니다.'); close(true); });
  return html`<div class="modal" role="dialog" aria-modal="true"><div><h2>문항 수정</h2>
    <div class="field"><label>발문</label><input value=${f.stem} onInput=${e => set({ ...f, stem: e.target.value })} /></div>
    <div class="field"><label>보기</label><textarea rows="3" value=${f.bogi} onInput=${e => set({ ...f, bogi: e.target.value })} /></div>
    ${f.choices.map((c, i) => html`<div class="row field" style="flex-wrap:nowrap"><input type="radio" name="ans" style="width:20px" aria-label=${`${i + 1}번이 정답`} checked=${f.answer === i} onChange=${() => set({ ...f, answer: i })} /><span>${MARK[i]}</span>
      <input value=${c} onInput=${e => set({ ...f, choices: f.choices.map((x, k) => k === i ? e.target.value : x) })} /></div>`)}
    <div class="field"><label>해설</label><textarea rows="4" value=${f.explanation} onInput=${e => set({ ...f, explanation: e.target.value })} /></div>
    <div class="row field"><div style="width:120px"><label>난이도</label><select value=${f.difficulty} onChange=${e => set({ ...f, difficulty: e.target.value })}>${['하', '중', '상'].map(x => html`<option value=${x}>${x}</option>`)}</select></div>
      <div style="width:220px"><label>유형</label><select value=${f.type} onChange=${e => set({ ...f, type: e.target.value })}>${types.map(x => html`<option value=${x}>${x}</option>`)}</select></div></div>
    <div class="row end"><button onClick=${() => close(false)}>취소</button><button class="pri" onClick=${ok}>저장</button></div></div></div>`;
}

function Pdf({ url, close }) {
  const [src, setSrc] = useState('');
  useEffect(() => { let u; fetch(url).then(async r => { if (!r.ok) throw Error((await r.json()).detail); u = URL.createObjectURL(await r.blob()); setSrc(u); }).catch(e => { toast(e.message); close(); }); return () => u && URL.revokeObjectURL(u); }, [url]);
  return html`<div class="modal pdf" role="dialog" aria-modal="true"><div><div class="row"><b>인쇄 미리 보기</b><span class="sp" />
    <button onClick=${() => window.open(url)}>새 창에서 열기·인쇄</button><button onClick=${close}>닫기</button></div>
    ${src ? html`<iframe src=${src} title="PDF" />` : html`<div class="reading" style="flex:1">PDF를 만드는 중입니다</div>`}</div></div>`;
}

function Sets() {
  const [l, set] = useState([]);
  useEffect(() => { api('/sets').then(set); }, []);
  return html`<h1>만든 문제 세트</h1><section class="panel">${!l.length ? html`<p class="sub">아직 만든 세트가 없습니다.</p>` : html`<table><thead><tr><th>제목</th><th>학교·학년</th><th class="n">인쇄 문항</th><th class="n">전체</th><th>만든 때</th></tr></thead>
    <tbody>${l.map(s => html`<tr><td><a href=${'#set/' + s.id}>${s.title}</a></td><td>${s.school} ${s.grade}학년</td><td class="n">${s.inc}</td><td class="n">${s.n}</td><td class="sub">${s.created_at}</td></tr>`)}</tbody></table>`}</section>`;
}

function SetView({ me, id }) {
  const [v, set] = useState(null), [edit, setEdit] = useState(null), [pdf, setPdf] = useState(null), [pick, setPick] = useState(false);
  const load = () => api('/sets/' + id).then(set).catch(e => toast(e.message));
  useEffect(load, [id]);
  if (!v) return null;
  const inc = v.items.filter(i => i.included), dist = [0, 1, 2, 3, 4].map(k => inc.filter(i => i.answer === k).length);
  let n = 0;
  // 인쇄본과 같은 순서(지문별 묶음)로 번호를 매긴다
  const order = [...new Set(v.items.map(i => i.passage_id))];
  const items = order.flatMap(p => v.items.filter(i => i.passage_id === p));
  const incOrder = [...new Set(inc.map(i => i.passage_id))].flatMap(p => inc.filter(i => i.passage_id === p));
  const num = it => incOrder.indexOf(it) + 1;
  return html`<h1>${v.set.title}</h1>
    <section class="panel row"><div><b>${inc.length}문항 인쇄</b> <span class="sub">전체 ${v.items.length}문항, 확인 필요 ${v.items.filter(i => i.status !== 'ok').length}문항</span>
      <div class="row" style="margin-top:6px"><span class="sub">정답 분포</span><div class="dist">${dist.map((d, i) => html`<span>${MARK[i]} ${d}</span>`)}</div>
      <button class="link" onClick=${guard(async () => set(await api(`/sets/${id}/rebalance`, { method: 'POST' })))}>정답 번호 다시 고르게</button></div></div><span class="sp" />
      <button onClick=${() => setPick(true)}>문제 은행에서 추가</button>
      <button onClick=${guard(async () => { const r = await api(`/sets/${id}/bank`, { method: 'POST' }); toast(`${r.n}문항을 문제 은행에 저장했습니다.`); })}>문제 은행에 저장</button>
      <button class="pri" id="mkpdf" onClick=${() => setPdf(`/api/sets/${id}/pdf?t=${Date.now()}`)}>PDF 만들기</button></section>
    ${items.map(it => html`<${Item} key=${it.id} it=${it} no=${it.included ? num(it) : ''} checked=${!!it.included} edit=${() => setEdit(it)}
      toggle=${guard(async () => set(await api(`/sets/${id}/include`, { method: 'PUT', body: { item_id: it.id, included: !it.included } })))} />`)}
    ${edit && html`<${Edit} it=${edit} types=${me.types} close=${s => { setEdit(null); s && load(); }} />`}
    ${pdf && html`<${Pdf} url=${pdf} close=${() => setPdf(null)} />`}
    ${pick && html`<${Pick} me=${me} grade=${v.set.grade} close=${guard(async ids => { setPick(false); if (ids?.length) set(await api(`/sets/${id}/add`, { body: { item_ids: ids } })); })} />`}`;
}

function Filters({ me, f, set }) {
  const S = (k, all, opts) => html`<select aria-label=${all} value=${f[k]} onChange=${e => set({ ...f, [k]: e.target.value })}><option value="">${all}</option>${opts.map(([v, t]) => html`<option value=${v}>${t}</option>`)}</select>`;
  return html`<div class="filters">${S('school', '모든 학교', me.schools.map(s => [s.id, s.name]))}${S('grade', '모든 학년', [1, 2, 3].map(g => [g, g + '학년']))}
    ${S('difficulty', '모든 난이도', ['하', '중', '상'].map(x => [x, x]))}${S('type', '모든 유형', me.types.map(x => [x, x]))}${S('source', '모든 출처', [['AI', 'AI 변형'], ['기출', '기출']])}
    <input type="search" placeholder="발문, 선지, 지문에서 찾기" value=${f.q} onInput=${e => set({ ...f, q: e.target.value })} /></div>`;
}
const F0 = { school: '', grade: '', difficulty: '', type: '', source: '', q: '' };
function useBank() {
  const [f, set] = useState(F0), [l, setL] = useState([]);
  const load = guard(async () => setL(await api('/bank?' + new URLSearchParams(Object.entries(f).filter(([, v]) => v)))));
  useEffect(() => { const t = setTimeout(load, 180); return () => clearTimeout(t); }, [f]);
  return { f, set, l, load };
}

function Pick({ me, close }) {
  const b = useBank(), [sel, setSel] = useState([]);
  const tg = id => setSel(s => s.includes(id) ? s.filter(x => x !== id) : [...s, id]);
  return html`<div class="modal" role="dialog" aria-modal="true"><div style="width:min(980px,100%)"><h2>문제 은행에서 추가</h2><${Filters} me=${me} f=${b.f} set=${b.set} />
    <div style="margin-top:12px">${b.l.map(it => html`<${Item} key=${it.id} it=${it} checked=${sel.includes(it.id)} toggle=${() => tg(it.id)} edit=${() => {}} />`)}</div>
    <div class="row end" style="position:sticky;bottom:-22px;background:#fff;padding:10px 0"><button onClick=${() => close()}>취소</button><button class="pri" disabled=${!sel.length} onClick=${() => close(sel)}>${sel.length}문항 추가</button></div></div></div>`;
}

function Bank({ me }) {
  const b = useBank(), [sel, setSel] = useState([]), [edit, setEdit] = useState(null), [pdf, setPdf] = useState(null), [past, setPast] = useState(false);
  const tg = id => setSel(s => s.includes(id) ? s.filter(x => x !== id) : [...s, id]);
  return html`<h1>문제 은행</h1><section class="panel"><${Filters} me=${me} f=${b.f} set=${b.set} />
      <div class="row" style="margin-top:12px"><span class="sub">${b.l.length}문항, ${sel.length}문항 선택</span><button class="link" onClick=${() => setSel(b.l.map(x => x.id))}>모두 선택</button><button class="link" onClick=${() => setSel([])}>선택 해제</button><span class="sp" />
      <button onClick=${() => setPast(true)}>기출 넣기</button><button class="pri" disabled=${!sel.length} onClick=${() => setPdf(`/api/bank/pdf?ids=${sel.join(',')}`)}>선택 문항 PDF</button></div></section>
    ${!b.l.length && html`<section class="panel sub">조건에 맞는 문항이 없습니다. 만든 세트에서 "문제 은행에 저장"을 누르거나 기출을 넣으세요.</section>`}
    ${b.l.map(it => html`<${Item} key=${it.id} it=${it} checked=${sel.includes(it.id)} toggle=${() => tg(it.id)} edit=${() => setEdit(it)}
      extra=${html`<button class="link" onClick=${guard(async () => { if (confirm('이 문항을 문제 은행에서 뺄까요?')) { await api('/bank/' + it.id, { method: 'DELETE' }); b.load(); } })}>은행에서 빼기</button>`} />`)}
    ${edit && html`<${Edit} it=${edit} types=${me.types} close=${s => { setEdit(null); s && b.load(); }} />`}
    ${pdf && html`<${Pdf} url=${pdf} close=${() => setPdf(null)} />`}
    ${past && html`<${Past} me=${me} close=${() => { setPast(false); b.load(); }} />`}`;
}

function Past({ me, close }) {
  const [f, set] = useState({ title: '', author: '', kind: '독서', text: '', raw: '', school_id: me.schools[0]?.id, grade: 2 }), [items, setItems] = useState(null), [busy, setBusy] = useState(false);
  const up = k => e => set({ ...f, [k]: e.target.value });
  const parse = guard(async () => { setBusy(true); try { setItems((await api('/past/parse', { body: { text: f.raw } })).items); } finally { setBusy(false); } });
  const ok = guard(async () => { const r = await api('/past', { body: { passage: { title: f.title, author: f.author, kind: f.kind, text: f.text }, school_id: +f.school_id, grade: +f.grade, items } }); toast(`기출 ${r.n}문항을 넣었습니다.`); close(); });
  const ch = (i, p) => setItems(items.map((x, k) => k === i ? { ...x, ...p } : x));
  return html`<div class="modal" role="dialog" aria-modal="true"><div><h2>기출 넣기</h2>
    ${!items ? html`<div class="row field"><div class="sp"><label>지문 제목</label><input value=${f.title} onInput=${up('title')} /></div><div><label>지은이</label><input value=${f.author} onInput=${up('author')} /></div><div><label>갈래</label><select value=${f.kind} onChange=${up('kind')}>${['독서', '문학'].map(x => html`<option value=${x}>${x}</option>`)}</select></div>
      <div><label>학교</label><select value=${f.school_id} onChange=${up('school_id')}>${me.schools.map(s => html`<option value=${s.id}>${s.name}</option>`)}</select></div><div><label>학년</label><select value=${f.grade} onChange=${up('grade')}>${[1, 2, 3].map(g => html`<option value=${g}>${g}학년</option>`)}</select></div></div>
      <div class="field"><label>지문</label><textarea rows="6" value=${f.text} onInput=${up('text')} /></div>
      <div class="field"><label>문제 글(발문, 선지, 정답을 그대로 붙여 넣기)</label><textarea rows="9" value=${f.raw} onInput=${up('raw')} /></div>
      <div class="row end"><button onClick=${close}>취소</button><button class="pri" disabled=${busy || f.text.length < 20 || f.raw.length < 20} onClick=${parse}>${busy ? 'AI가 나누는 중' : '문항으로 나누기'}</button></div>`
    : html`${items.map((x, i) => html`<div class="panel"><div class="field"><label>발문</label><input value=${x.stem} onInput=${e => ch(i, { stem: e.target.value })} /></div>
      ${x.choices.map((c, k) => html`<div class="row field" style="flex-wrap:nowrap"><input type="radio" name=${'p' + i} style="width:20px" checked=${x.answer === k + 1} onChange=${() => ch(i, { answer: k + 1 })} /><span>${MARK[k]}</span><input value=${c} onInput=${e => ch(i, { choices: x.choices.map((y, n) => n === k ? e.target.value : y) })} /></div>`)}
      <div class="row"><select style="width:100px" value=${x.difficulty || '중'} onChange=${e => ch(i, { difficulty: e.target.value })}>${['하', '중', '상'].map(y => html`<option value=${y}>${y}</option>`)}</select><select style="width:200px" value=${x.type || '내용 일치'} onChange=${e => ch(i, { type: e.target.value })}>${me.types.map(y => html`<option value=${y}>${y}</option>`)}</select><span class="sp" /><button class="link" onClick=${() => setItems(items.filter((_, k) => k !== i))}>이 문항 빼기</button></div></div>`)}
      <div class="row end"><button onClick=${() => setItems(null)}>뒤로</button><button class="pri" disabled=${!items.length} onClick=${ok}>${items.length}문항 저장</button></div>`}</div></div>`;
}

/* ---------- 수업 자료 ---------- */
function Materials() {
  const ps = usePassages(), [l, set] = useState([]), [old, setOld] = useState([]), [job, setJob] = useState(null), [pid, setPid] = useState('');
  useEffect(() => { api('/materials').then(set); api('/passages').then(setOld); }, []);
  const start = guard(async () => { const id = pid ? +pid : (await save(ps.list[0])).id; setJob((await api('/materials', { body: { passage_id: id } })).job); });
  if (job) return html`<h1>수업 자료를 만드는 중</h1><${Progress} id=${job} done=${r => go('material/' + r.id)} />`;
  return html`<h1>수업 자료</h1><div class="two"><div><${Cards} ps=${ps} /></div><div><aside class="panel">
      <div class="field"><label for="op">이미 넣은 지문에서 고르기</label><select id="op" value=${pid} onChange=${e => setPid(e.target.value)}><option value="">새로 넣은 지문 사용</option>${old.map(p => html`<option value=${p.id}>${p.title}${p.author ? ' - ' + p.author : ''}</option>`)}</select></div>
      <button class="pri" style="width:100%" id="mkmat" disabled=${!pid && !(ps.list[0]?.text.length > 20 && !ps.list[0].busy)} onClick=${start}>교사용·학생용 자료 만들기</button></aside>
    <section class="panel"><h2>만든 자료</h2>${l.length ? l.map(m => html`<div style="padding:6px 0"><a href=${'#material/' + m.id}>${m.title}</a> <span class="sub">${m.author} ${m.created_at.slice(0, 10)}</span></div>`) : html`<p class="sub">아직 없습니다.</p>`}</section></div></div>`;
}

function Material({ id }) {
  const [m, set] = useState(null), [pdf, setPdf] = useState(null), [dirty, setDirty] = useState(false);
  useEffect(() => { api('/materials/' + id).then(set).catch(e => toast(e.message)); }, [id]);
  if (!m) return null;
  const c = m.content, up = p => { setDirty(true); set({ ...m, content: { ...c, ...p } }); };
  const sec = (i, p) => up({ sections: c.sections.map((s, k) => k === i ? { ...s, ...p } : s) });
  const store = guard(async () => { await api('/materials/' + id, { method: 'PUT', body: { content: c } }); setDirty(false); toast('저장했습니다.'); });
  const open = who => setPdf(`/api/materials/${id}/${who}.pdf?t=${Date.now()}`);
  return html`<h1>${m.title} <span class="sub">${m.author}</span></h1>
    <section class="panel row"><span class="sub">내용을 고쳐 저장하면 교사용과 학생용에 함께 반영됩니다.</span><span class="sp" />
      <button class=${dirty ? 'pri' : ''} disabled=${!dirty} onClick=${store}>저장</button>
      <button id="tpdf" onClick=${() => open('teacher')}>교사용 PDF</button><button id="spdf" onClick=${() => open('student')}>학생용 PDF</button>
      <button onClick=${() => { location.href = `/api/materials/${id}/teacher.docx`; }}>교사용 워드</button><button onClick=${() => { location.href = `/api/materials/${id}/student.docx`; }}>학생용 워드</button></section>
    <section class="panel"><div class="field"><label>${m.kind === '문학' ? '주제' : '중심 내용'}</label><input value=${c.theme} onInput=${e => up({ theme: e.target.value })} /></div>
      <div class="field"><label>개관</label><textarea rows="4" value=${c.overview} onInput=${e => up({ overview: e.target.value })} /></div>
      <label>특징</label>${c.features.map((x, i) => html`<textarea rows="2" style="margin-bottom:6px" value=${x} onInput=${e => up({ features: c.features.map((y, k) => k === i ? e.target.value : y) })} />`)}</section>
    <section class="panel"><h2>단락별 분석</h2>${c.sections.map((s, i) => html`<div class="sec"><div class="qt">${s.quote}</div><div>
      <input value=${s.heading} onInput=${e => sec(i, { heading: e.target.value })} style="font-weight:600;margin-bottom:6px" />
      <textarea rows="4" value=${s.explain} onInput=${e => sec(i, { explain: e.target.value, keywords: s.keywords.filter(k => e.target.value.includes(k)) })} />
      <div class="sub">학생용 빈칸: ${s.keywords.join(', ') || '없음'}</div></div></div>`)}</section>
    <section class="panel"><h2>어휘</h2><table><tbody>${c.vocab.map(v => html`<tr><td style="width:130px">${v.word}</td><td>${v.meaning}</td></tr>`)}</tbody></table>
      <h2 style="margin-top:18px">확인 문제</h2><ol>${c.questions.map(q => html`<li>${q.q}<div class="sub">${q.a}</div></li>`)}</ol></section>
    ${pdf && html`<${Pdf} url=${pdf} close=${() => setPdf(null)} />`}`;
}

/* ---------- 학교·설정 ---------- */
function Schools({ me, reload }) {
  const [id, setId] = useState(me.schools[0]?.id), [g, setG] = useState({}), [raw, setRaw] = useState(''), [name, setName] = useState(''), [busy, setBusy] = useState(false);
  const sc = me.schools.find(s => s.id === +id), text = g[id] ?? sc?.style_guide ?? '';
  return html`<h1>학교별 출제 경향</h1><div class="two"><section class="panel">
      <div class="row field"><select style="width:200px" aria-label="학교" value=${id} onChange=${e => setId(e.target.value)}>${me.schools.map(s => html`<option value=${s.id}>${s.name}</option>`)}</select></div>
      <label>출제 규칙(문제를 만들 때 AI에게 함께 전달)</label><textarea rows="16" value=${text} onInput=${e => setG({ ...g, [id]: e.target.value })} />
      <div class="row end" style="margin-top:10px"><button class="pri" disabled=${!sc} onClick=${guard(async () => { await api('/schools/' + id, { method: 'PUT', body: { style_guide: text } }); await reload(); toast('저장했습니다.'); })}>저장</button></div></section>
    <div><section class="panel"><h2>기출에서 경향 뽑기</h2><p class="sub">시험지 글을 붙여 넣으면 AI가 발문, 유형, 오답 구성, 형식을 정리합니다. 선생님이 고친 뒤 저장하세요.</p>
      <textarea rows="9" aria-label="기출 글" value=${raw} onInput=${e => setRaw(e.target.value)} />
      <button style="margin-top:8px" disabled=${busy || raw.length < 100} onClick=${guard(async () => { setBusy(true); try { const r = await api('/trend', { body: { text: raw } }); setG({ ...g, [id]: r.guide }); } finally { setBusy(false); } })}>${busy ? '분석 중' : '경향 뽑기'}</button></section>
      <section class="panel"><h2>학교 추가</h2><div class="row" style="flex-wrap:nowrap"><input aria-label="학교 이름" value=${name} onInput=${e => setName(e.target.value)} /><button onClick=${guard(async () => { await api('/schools', { body: { name } }); setName(''); reload(); })}>추가</button></div></section></div></div>`;
}

function Settings({ me, reload }) {
  const [u, setU] = useState(null), [ac, setAc] = useState(me.academy), boss = me.user.role === '원장';
  useEffect(() => { api('/usage').then(setU); }, []);
  const pick = guard(async p => { await api('/settings', { method: 'PUT', body: { profile: p } }); await reload(); toast('AI 구성을 바꿨습니다.'); });
  const desc = { local: '학원 PC에서만 처리합니다. 지문이 밖으로 나가지 않고 사용료가 없습니다.', cloud: '출제와 검증을 서로 다른 회사의 모델이 맡습니다. 품질이 가장 높습니다.', hybrid: '글자 인식은 PC에서, 출제와 검증은 클라우드에서 처리합니다.' };
  const R = { ocr: '글자 인식', plan: '출제 계획', generate: '출제', verify: '검증', material: '수업 자료' };
  return html`<h1>AI 설정·사용량</h1><section class="panel"><h2>AI 구성</h2><div class="prof">${Object.entries(me.profiles).map(([k, p]) => html`<button class=${me.profile === k ? 'on' : ''} disabled=${!boss} onClick=${() => pick(k)}><b>${p.label}</b>${desc[k]}
      <div class="sub" style="margin-top:8px">${Object.entries(R).map(([r, t]) => html`<div>${t}: ${p.models[r]}</div>`)}</div>${p.missing.length > 0 && html`<div style="color:var(--warn);font-size:13px;margin-top:6px">${p.missing.join(', ')} 키 필요</div>`}</button>`)}</div></section>
    ${boss && html`<section class="panel"><h2>학원 이름</h2><div class="row" style="flex-wrap:nowrap;max-width:420px"><input aria-label="학원 이름" value=${ac} onInput=${e => setAc(e.target.value)} /><button onClick=${guard(async () => { await api('/settings', { method: 'PUT', body: { academy: ac } }); reload(); toast('저장했습니다.'); })}>저장</button></div></section>`}
    ${u && html`<section class="panel"><h2>누적 사용량</h2><table><thead><tr><th>모델</th><th class="n">호출</th><th class="n">입력 토큰</th><th class="n">출력 토큰</th><th class="n">처리 시간</th><th class="n">사용료</th></tr></thead><tbody>
      ${u.by_model.map(r => html`<tr><td>${r.model}</td><td class="n">${r.calls}</td><td class="n">${r.i.toLocaleString()}</td><td class="n">${r.o.toLocaleString()}</td><td class="n">${Math.round(r.ms / 1000).toLocaleString()}초</td><td class="n">${won(r.krw)}</td></tr>`)}</tbody></table></section>`}`;
}

render(html`<${App} />`, document.getElementById('app'));
