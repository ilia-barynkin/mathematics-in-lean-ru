;(() => {
  function init() {
    const read = id => JSON.parse(document.getElementById(id)?.textContent || '{}');
    const after = read('mil-info-data'), before = read('mil-info-before'), extra = read('mil-info-extra');
    const pane = document.createElement('div');
    pane.id = 'mil-infoview';
    pane.hidden = true;
    pane.setAttribute('role', 'region');
    pane.setAttribute('aria-label', 'Lean InfoView');
    pane.innerHTML = '<div class="iv-bar"><strong>InfoView</strong><a class="iv-position" title="Ссылка на эту строку"></a>' +
      '<button type="button" aria-label="Предыдущая строка" title="Предыдущая строка (↑)">↑</button>' +
      '<button type="button" aria-label="Следующая строка" title="Следующая строка (↓)">↓</button>' +
      '<button type="button" aria-label="Закрыть InfoView" title="Закрыть (Esc)">×</button></div>' +
      '<div class="iv-content" aria-live="polite" tabindex="0"></div>' +
      '<div class="iv-note">Сохранённый вывод Lean · Только для чтения</div>';
    document.body.append(pane);
    const [up, down, close] = pane.querySelectorAll('button');
    const output = pane.querySelector('.iv-content');
    const position = pane.querySelector('.iv-position');
    const header = document.querySelector('header');
    let active = null;

    // Keep literal line breaks for the book's clipboard and full-text search.
    function decorate(pre) {
      const block = pre.parentNode;
      const lines = document.createDocumentFragment();
      let line;
      function startLine() {
        line = document.createElement('span');
        line.className = 'iv-line';
        line.dataset.line = lines.childElementCount + 1;
        line.id = block.id + '-L' + line.dataset.line;
      }
      startLine();
      for (const node of Array.from(pre.childNodes)) {
        const parts = node.textContent.split('\n');
        if (parts.length === 1) {
          line.append(node);
          continue;
        }
        parts.forEach((text, i) => {
          if (i) {
            lines.append(line, '\n');
            startLine();
          }
          if (text) {
            const piece = node.cloneNode(false);
            piece.textContent = text;
            line.append(piece);
          }
        });
      }
      if (line.textContent || !lines.childElementCount) lines.append(line);
      pre.replaceChildren(lines);
      pre.tabIndex = 0;
      pre.setAttribute('aria-label', 'Код Lean. Enter открывает InfoView, стрелки вверх и вниз меняют строку.');
      const open = document.createElement('button');
      open.type = 'button';
      open.className = 'iv-open';
      open.textContent = 'InfoView';
      open.title = 'Показать сохранённый вывод Lean. Можно выбрать любую строку кода.';
      open.setAttribute('aria-controls', pane.id);
      open.setAttribute('aria-expanded', 'false');
      block.prepend(open);
      block.classList.add('iv-code');
      const first = () => {
        if (active?.parentNode === pre) return active;
        return Array.from(pre.children).find(el =>
          before[block.id]?.[el.dataset.line] || after[block.id]?.[el.dataset.line] ||
          extra[block.id]?.[el.dataset.line]?.messages) ||
          Array.from(pre.children).find(el => extra[block.id]?.[el.dataset.line]) ||
          pre.firstElementChild;
      };
      open.onclick = () => active?.parentNode === pre ? hide() : show(first(), true);
      pre.addEventListener('click', event => {
        const selected = event.target.closest('.iv-line');
        if (selected && !event.getModifierState('Shift') && window.getSelection()?.isCollapsed)
          show(selected, true);
      });
      pre.addEventListener('keydown', event => {
        if (event.altKey || event.ctrlKey || event.shiftKey || event.metaKey) return;
        if (!['Enter', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        if (active?.parentNode !== pre || event.key === 'Enter') show(first(), true);
        else move(event.key === 'ArrowDown');
      });
    }

    function highlight(row, on) {
      if (!row) return;
      row.classList.toggle('iv-current', on);
      row.closest('.snippet').querySelector('.iv-open').setAttribute('aria-expanded', String(on));
    }

    function render(text) {
      const pre = document.createElement('pre');
      for (const part of text.split(/(^⊢.*$|^case .*$)/gm)) {
        if (part.startsWith('⊢') || part.startsWith('case ')) {
          const label = document.createElement('span');
          label.className = 'iv-goal';
          label.textContent = part;
          pre.append(label);
        } else pre.append(part);
      }
      return pre;
    }

    function show(row, focus = false) {
      if (!row) return;
      const oldTop = row.getBoundingClientRect().top;
      const opening = pane.hidden;
      highlight(active, false);
      active = row;
      highlight(active, true);
      const pre = row.parentNode;
      const id = pre.parentNode.id;
      const number = row.dataset.line;
      const initial = before[id]?.[number], result = after[id]?.[number];
      position.href = '#' + row.id;
      position.textContent = 'Строка ' + number + ' / ' + pre.childElementCount;
      up.disabled = !row.previousElementSibling;
      down.disabled = !row.nextElementSibling;
      const state = extra[id]?.[number] || {};
      output.replaceChildren();
      function label(text) {
        const h = document.createElement('div');
        h.className = 'iv-after';
        h.textContent = text;
        output.append(h);
      }
      if (state.hole) label(result?.startsWith('sorry 1\n') ? 'Задание · цели перед sorry' : 'Задание · цель перед sorry');
      if (initial) {
        const details = document.createElement('details');
        const title = document.createElement('summary');
        title.textContent = 'Перед шагом';
        details.open = !result || (initial.length < 430 && initial.split('\n').length <= 8);
        details.append(title, render(initial));
        output.append(details);
      }
      if (result) {
        if (!state.hole) label(initial ? 'После шага' : 'Состояние доказательства');
        output.append(render(result));
      }
      if (state.messages) {
        label('Сообщения Lean');
        output.append(render(state.messages));
      }
      if (state.term) {
        label('Ожидаемый тип · ' + state.term[0]);
        output.append(render(state.term[1]));
      }
      if (state.types?.length) {
        const box = document.createElement('details');
        const title = document.createElement('summary');
        title.textContent = 'Типы в этой строке';
        box.open = !(initial || result || state.messages);
        box.append(title,render(state.types.join('\n\n')));
        output.append(box);
      }
      if (state.note || !output.childElementCount) {
        const empty = document.createElement('div');
        empty.className = 'iv-empty';
        if (state.note) label('Комментарий к примеру');
        empty.textContent = state.note || 'Для этой строки нет сохранённого вывода Lean.';
        output.append(empty);
      }
      pane.querySelector('.iv-note').textContent = state.note ? 'Только для чтения' : 'Сохранённый вывод Lean · Только для чтения';
      output.scrollTop = 0;
      pane.hidden = false;
      document.body.classList.add('iv-visible');
      if (focus) pre.focus({preventScroll:true});
      const rect = row.getBoundingClientRect();
      const top = (header?.getBoundingClientRect().bottom || 0) + 10;
      const bottom = (pane.getBoundingClientRect().top || window.innerHeight) - 12;
      const anchor = opening ? oldTop : rect.top;
      const target = Math.max(top, Math.min(bottom - rect.height, anchor));
      if (Math.abs(rect.top - target) >= 1) window.scrollBy(0, rect.top - target);
    }

    function hide(navigation = false) {
      if (!active) return;
      const row = active;
      const oldTop = row.getBoundingClientRect().top;
      const inView = oldTop > 0 && oldTop < window.innerHeight;
      const restoreFocus = pane.contains(document.activeElement);
      highlight(active, false);
      active = null;
      pane.hidden = true;
      document.body.classList.remove('iv-visible');
      if (navigation) return;
      if (restoreFocus) row.parentNode.focus({preventScroll:true});
      if (inView) window.scrollBy(0, row.getBoundingClientRect().top - oldTop);
    }

    function move(next) {
      show(next ? active?.nextElementSibling : active?.previousElementSibling);
    }
    up.onclick = () => move(false);
    down.onclick = () => move(true);
    close.onclick = () => hide();
    pane.addEventListener('keydown', event => {
      if (event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault();
        move(event.key === 'ArrowDown');
      }
    });
    document.addEventListener('keydown', event => {
      if (active && event.key === 'Escape' && !document.body.classList.contains('drawer') &&
          !event.target.closest('input,textarea,aside')) hide();
    }, true);
    document.addEventListener('click', event => {
      if (active && !pane.contains(event.target) && event.target.closest('a[href^="#"]')) hide(true);
    }, true);
    document.querySelectorAll('article .snippet[id] > pre').forEach(decorate);

    function followLine() {
      const row = document.getElementById(location.hash.slice(1));
      if (!row?.classList.contains('iv-line')) return;
      row.scrollIntoView({block:'center'});
      show(row);
    }
    window.addEventListener('hashchange', followLine);
    if (location.hash) document.fonts.ready.then(() => requestAnimationFrame(followLine));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
