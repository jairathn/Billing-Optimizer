// Ask: questions about the data in plain English (remitwatch/api_chat.py). A panel at the bottom right of every screen
// that follows the person from screen to screen: the conversation and whether the panel is open are kept for this browser
// tab only (sessionStorage, gone when the tab closes; it holds no patient detail, since the model is never sent any). Every
// figure comes from the dashboard's own counts. Answers are shown as text, never as HTML. A document the answer makes comes
// back with it and is saved from a link; it is kept nowhere. The button appears only where the site has Ask switched on.
(function(){
  const KEY = 'rwAsk';
  // what to ask first, by the screen the person is on: a press asks it
  const FIRST = {
    insurers: ['Which insurer pays us the least against Medicare, and on which codes?', 'What does each insurer pay for 99214?',
               'Is any clinician paid less than the others for the same code?',
               'Make a Word report on our largest insurer for a contract meeting: what it pays, and where it pays too little.'],
    other: ['How much is in Work now, by insurer?', 'How are each clinician\'s collections this year?', 'What does each insurer pay for 99214?',
            'Make a Word document of the ten largest items due this week.']};
  let convo = [], open = false, busy = false;
  try { const s = JSON.parse(sessionStorage.getItem(KEY) || '{}'); convo = Array.isArray(s.convo) ? s.convo.slice(-40) : []; open = !!s.open; } catch(e){ convo = []; }
  function save(){ try { sessionStorage.setItem(KEY, JSON.stringify({convo: convo.slice(-40), open})); } catch(e){ /* private mode: the panel still works on this screen */ } }
  function el(tag, cls, text){ const e = document.createElement(tag); if(cls) e.className = cls; if(text != null) e.textContent = text; return e; }
  // the screen the person is on: the dashboard's tab from the address (#worklist, #item=<id>...), or the Upload page
  function screen(){
    const h = (location.hash || '').replace(/^#/, ''), m = /^item=([0-9a-f]{24})/.exec(h);
    if(m) return {item: m[1]};
    if(/\/upload/.test(location.pathname)) return {tab: 'upload'};
    return {tab: (h.split(/[?&=]/)[0] || 'today').slice(0, 40)};
  }
  async function post(path, body){
    const headers = {'Content-Type': 'application/json', 'X-Requested-With': 'remitwatch'};
    const r = await fetch(path, {method: 'POST', credentials: 'same-origin', headers, body: JSON.stringify(body)});
    let b = null; try { b = await r.json(); } catch(e){ b = null; }
    if(!r.ok) throw new Error((b && typeof b.detail === 'string' && b.detail) || ('Ask did not answer as expected (' + r.status + ').'));
    return b;
  }
  function fileLink(f){
    try {
      const bin = atob(f.b64), bytes = new Uint8Array(bin.length);
      for(let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const a = el('a', 'rw-ask-file', 'Download ' + f.name); a.href = URL.createObjectURL(new Blob([bytes], {type: f.mime})); a.download = f.name;
      return a;
    } catch(e){ return el('div', 'rw-ask-err', 'The file could not be opened here.'); }
  }
  function build(){
    const btn = el('button', 'rw-ask-btn', 'Ask'); btn.type = 'button'; btn.title = 'Ask a question about the data, or for a document of it';
    const panel = el('div', 'rw-ask-panel'); panel.hidden = !open; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Ask about the data');
    const head = el('div', 'rw-ask-head'); head.appendChild(el('strong', null, 'Ask about the data'));
    const tools = el('span', 'rw-ask-tools');
    const clear = el('button', 'rw-ask-clear', 'New'); clear.type = 'button'; clear.title = 'Start a new conversation';
    const close = el('button', 'rw-ask-close', '×'); close.type = 'button'; close.title = 'Close';
    tools.appendChild(clear); tools.appendChild(close); head.appendChild(tools);
    const log = el('div', 'rw-ask-log'); log.setAttribute('aria-live', 'polite');
    const form = el('form', 'rw-ask-form');
    const input = el('textarea'); input.rows = 2; input.maxLength = 2000; input.placeholder = 'Type a question, then press Enter';
    const send = el('button', null, 'Send'); send.type = 'submit';
    form.appendChild(input); form.appendChild(send);
    panel.appendChild(head); panel.appendChild(log); panel.appendChild(form);
    document.body.appendChild(btn); document.body.appendChild(panel);
    function paint(){
      log.textContent = '';
      if(!convo.length){
        const first = el('div', 'rw-ask-hint', 'Ask in your own words, or for a report. For example:');
        for(const q of FIRST[screen().tab] || FIRST.other){
          const b = el('button', 'rw-ask-first', q); b.type = 'button'; b.onclick = () => ask(q); first.appendChild(b);
        }
        log.appendChild(first);
      }
      for(const m of convo) log.appendChild(el('div', m.role === 'user' ? 'rw-ask-q' : 'rw-ask-a', m.text));
      log.scrollTop = log.scrollHeight;
    }
    paint();
    btn.onclick = () => { open = panel.hidden; panel.hidden = !open; save(); if(open){ log.scrollTop = log.scrollHeight; input.focus(); } };
    close.onclick = () => { open = false; panel.hidden = true; save(); };
    clear.onclick = () => { if(busy) return; convo = []; save(); paint(); input.focus(); };
    window.addEventListener('hashchange', () => { if(!convo.length) paint(); });       // (another screen: its own first questions)
    async function ask(first){
      const q = first || input.value.trim(); if(!q || busy) return;
      busy = true; send.disabled = true; if(!first) input.value = '';
      if(!convo.length) log.textContent = '';
      log.appendChild(el('div', 'rw-ask-q', q));
      const out = el('div', 'rw-ask-a rw-ask-wait', 'Looking it up...'); log.appendChild(out); log.scrollTop = log.scrollHeight;
      convo.push({role: 'user', text: q}); save();
      try {
        const r = await post('/api/chat', {messages: convo.slice(-20), screen: screen()});
        out.textContent = (r && r.answer) || 'No answer came back.'; out.classList.remove('rw-ask-wait');
        for(const f of ((r && r.files) || [])) out.appendChild(fileLink(f));
        convo.push({role: 'assistant', text: (r && r.answer) || ''}); save();
      } catch(err){
        out.textContent = (err && err.message) || 'Ask could not answer just now.'; out.classList.remove('rw-ask-wait'); out.classList.add('rw-ask-err');
        convo.pop(); save();
      }
      busy = false; send.disabled = false; log.scrollTop = log.scrollHeight; input.focus();
    }
    form.addEventListener('submit', e => { e.preventDefault(); ask(); });
    input.addEventListener('keydown', e => { if(e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); ask(); } });
  }
  window.addEventListener('load', async () => {
    try {
      const r = await fetch('/api/chat/status', {credentials: 'same-origin', cache: 'no-store'});
      const s = r.ok ? await r.json() : null;
      if(s && s.on) build();
    } catch(e){ /* signed out, or Ask is off here: no button */ }
  });
})();
