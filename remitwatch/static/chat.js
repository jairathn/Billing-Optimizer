// Ask: questions about the data in plain English (remitwatch/api_chat.py). Every figure comes from the dashboard's own
// counts. The conversation lives in this page's memory only: it is never stored in the browser, and answers are shown as
// text, never as HTML. The button appears only where the site has Ask switched on.
(function(){
  const convo = [];
  let busy = false;
  function el(tag, cls, text){ const e = document.createElement(tag); if(cls) e.className = cls; if(text != null) e.textContent = text; return e; }
  function build(){
    const btn = el('button', 'rw-ask-btn', 'Ask'); btn.type = 'button'; btn.title = 'Ask a question about the data';
    const panel = el('div', 'rw-ask-panel'); panel.hidden = true; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Ask about the data');
    const head = el('div', 'rw-ask-head'); head.appendChild(el('strong', null, 'Ask about the data'));
    const close = el('button', 'rw-ask-close', '×'); close.type = 'button'; close.title = 'Close'; head.appendChild(close);
    const log = el('div', 'rw-ask-log'); log.setAttribute('aria-live', 'polite');
    log.appendChild(el('div', 'rw-ask-hint', 'For example: How much is in Work now for radiation? Which payers have the most denied dollars? What are the five largest items due this week?'));
    const form = el('form', 'rw-ask-form');
    const input = el('textarea'); input.rows = 2; input.maxLength = 2000; input.placeholder = 'Type a question, then press Enter';
    const send = el('button', null, 'Send'); send.type = 'submit';
    form.appendChild(input); form.appendChild(send);
    panel.appendChild(head); panel.appendChild(log); panel.appendChild(form);
    document.body.appendChild(btn); document.body.appendChild(panel);
    btn.onclick = () => { panel.hidden = !panel.hidden; if(!panel.hidden) input.focus(); };
    close.onclick = () => { panel.hidden = true; };
    async function ask(){
      const q = input.value.trim(); if(!q || busy) return;
      busy = true; send.disabled = true; input.value = '';
      log.appendChild(el('div', 'rw-ask-q', q));
      const out = el('div', 'rw-ask-a rw-ask-wait', 'Looking it up...'); log.appendChild(out); log.scrollTop = log.scrollHeight;
      convo.push({role: 'user', text: q});
      try {
        const r = await api('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({messages: convo.slice(-20)})});
        out.textContent = (r && r.answer) || 'No answer came back.'; out.classList.remove('rw-ask-wait');
        convo.push({role: 'assistant', text: out.textContent});
      } catch(err){
        out.textContent = (err && err.message) || 'Ask could not answer just now.'; out.classList.remove('rw-ask-wait'); out.classList.add('rw-ask-err');
        convo.pop();
      }
      busy = false; send.disabled = false; log.scrollTop = log.scrollHeight; input.focus();
    }
    form.addEventListener('submit', e => { e.preventDefault(); ask(); });
    input.addEventListener('keydown', e => { if(e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); ask(); } });
  }
  window.addEventListener('load', async () => {
    try { const s = await api('/api/chat/status'); if(s && s.on) build(); } catch(e){ /* signed out, or Ask is off here: no button */ }
  });
})();
