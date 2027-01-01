const $ = selector => document.querySelector(selector);
const tree = $('#tree');
const dialog = $('dialog');
const number = n => String(n).padStart(2, '0');
const imagePath = key => `${['pelagos', 'sounder', 'low-tide'].includes(key) ? '' : 'plates/'}${key}.webp`;
const icon = id => `<svg aria-hidden="true" class="icon"><use href="#${id}"/></svg>`;
let current, sections, album, frame, opener;

function renderPlate(item, i) {
  const { title, note, photos, alt, tag, fan, main = 0 } = item;
  const photo = (j, kind) => {
    const [file, label] = photos[j];
    return `<button class="${kind}${kind === 'thumb' && j === main ? ' featured' : ''}" data-index="${j}" title="${label}" aria-label="${label} 확대">
      <img alt="${label}" src="${imagePath(file)}" ${kind === 'hero' ? '' : 'loading="lazy"'}>
      ${kind === 'stamp' ? `<span>${number(j + 1)}</span>` : kind === 'hero' ? icon('zoom') : ''}
    </button>`;
  };
  const sheet = start => `<div class="sheet">${[0,1,2,3].map(n => photo(start+n, 'stamp')).join('')}</div>`;
  return `<section class="node${alt ? ' alternative' : ''}" data-item="${i}">
    <div class="pictures${fan ? ' fan' : ''}">
      ${fan ? sheet(1) : ''}${photo(main, 'hero')}${fan ? sheet(5) : ''}
    </div>
    <div class="caption">
      ${tag ? `<span class="tag">${tag}</span>` : ''}<h3>${title}</h3><p>${note}</p>
      ${photos.length > 1 && !fan ? `<div class="strip">${photos.map((_,j) => photo(j, 'thumb')).join('')}</div>` : ''}
    </div>
  </section>`;
}

function showCase() {
  const index = Math.max(0, cases.findIndex(c => c.id === location.hash.slice(1)));
  current = cases[index];
  $('.folio span').textContent = current.series || 'MERIDIAN';
  const next = cases[(index + 1) % cases.length];
  if (dialog.open) dialog.close();
  document.title = `${current.title} · Total 제작 계보`;
  $('#number').textContent = `${number(index+1)} / ${number(cases.length)}`;
  $('h1').textContent = current.title;
  $('#intro').textContent = current.intro;
  $('#cases').innerHTML = cases.map((c,i) => `<a href="#${c.id}" ${i===index ? 'aria-current="page"' : ''}><small>${number(i+1)}</small>${c.label}</a>`).join('');
  $('#stages').innerHTML = current.steps.map(({name, revisit},i) => `<button data-step="${i}"><span>${number(i+1)}</span>${name}${revisit ? '<b aria-label="재검토">↶</b>' : ''}</button>`).join('');
  tree.innerHTML = `<svg id="paths" aria-hidden="true"></svg>` + current.steps.map(({name,items,revisit},i) => `
    <div class="stage" data-step="${i}" style="--branches:${items.length}">
      <h2><span>${number(i+1)}</span> ${name}</h2>
      <div class="generation">${items.map(renderPlate).join('')}</div>
      ${revisit ? `<span class="reason">${revisit}</span>` : ''}
    </div>`).join('');
  tree.style.setProperty('--rows', current.steps.length);
  sections = [...tree.querySelectorAll('.stage')];
  $('#verdict').textContent = current.verdict;
  $('#next').href = '#' + next.id;
  $('#next').innerHTML = `<small>다음 계보</small> ${next.title}${icon('arrow')}`;
  window.scrollTo(0, 0);
  compact(document.body.classList.contains('compact'));
  highlight();
}

function draw() {
  const origin = tree.getBoundingClientRect();
  const positions = sections.map((section, row) => [...section.querySelectorAll('.node')].map((node, i) => {
    const box = node.getBoundingClientRect();
    const picture = node.querySelector('.hero img');
    const x = box.left + box.width / 2 - origin.left;
    const width = Math.min(picture.clientWidth, picture.clientHeight * (picture.naturalWidth / picture.naturalHeight || 1));
    return { x, y: box.top - origin.top, end: box.bottom - origin.top, alt: current.steps[row].items[i].alt,
      portX: x + width / 2 + 6, portY: box.top - origin.top + picture.clientHeight / 2 };
  }));
  const lines = [], forks = [], revisions = [];
  current.steps.forEach(({items,revisit,targets}, row) => {
    if (!row) return;
    const above = positions[row-1], below = positions[row];
    const start = above[0].end + 5, end = below[0].y - 6;
    const mid = (start + end) / 2;
    const sources = above.filter(point => !point.alt);
    const center = origin.width / 2;
    for (const {x} of sources) lines.push(`<path d="M${x} ${start}V${mid}H${center}"/>`);
    items.forEach(({alt}, col) => {
      const x = below[col].x;
      const path = `<path d="M${center} ${mid}H${x}V${end}"/>`;
      if (alt) lines.unshift(`<g class="muted">${path}</g>`);
      else lines.push(path);
      forks.push(`<circle cx="${x}" cy="${end}" r="2.5" class="${alt ? 'muted' : ''}"/>`);
    });
    if (sources.length > 1 || below.length > 1) forks.push(`<path class="bud" d="M${center} ${mid-4}l4 4-4 4-4-4Z"/>`);
    if (revisit) {
      const right = origin.width - 8;
      const lower = below.at(-1);
      let route = `M${lower.portX} ${lower.portY}H${right}`;
      if (targets.length) {
        const y = start + Math.min(14, (mid - start) * .62);
        const anchors = targets.map(j => above[j].x + 15);
        route += `V${y}H${Math.min(...anchors)}`;
        for (const x of anchors) route += `M${x} ${y}V${start-3}m-3 4 3-4 3 4`;
      } else {
        route += `V${above[0].portY}H${above[0].portX}m5-4-5 4 5 4`;
      }
      revisions.push(`<circle cx="${lower.portX}" cy="${lower.portY}" r="2.4"/><path d="${route}"/>`);
      const label = sections[row].querySelector('.reason');
      label.style.top = `${mid - sections[row].getBoundingClientRect().top + origin.top}px`;
    }
  });
  $('#paths').innerHTML = lines.join('') + forks.join('') + `<g class="return">${revisions.join('')}</g>`;
}

function highlight() {
  const last = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
  const i = document.body.classList.contains('compact') ? 0 : last ? sections.length - 1
    : sections.findLastIndex(section => section.getBoundingClientRect().top < innerHeight * .4);
  $('#stages [aria-current]')?.removeAttribute('aria-current');
  $('#stages').children[Math.max(0,i)].setAttribute('aria-current','step');
}

function compact(on) {
  document.body.classList.toggle('compact',on);
  $('#mode').setAttribute('aria-pressed',String(on));
  $('#mode span').textContent = on ? '상세 보기' : '한눈에 보기';
  tree.querySelectorAll('.hero').forEach(button => {
    button.setAttribute('aria-label', button.title + (on ? ' 단계로 이동' : ' 확대'));
  });
  draw();
}

function jump(index) {
  compact(false);
  const section = sections[index];
  section.scrollIntoView({block:'start'});
  section.querySelector('.hero').focus({preventScroll:true});
}

function showPhoto(i) {
  frame = (i + album.photos.length) % album.photos.length;
  const [file,label] = album.photos[frame];
  $('#detail-photo').src = imagePath(file);
  $('#detail-photo').alt = label;
  $('#counter').textContent = `${number(frame+1)} / ${number(album.photos.length)}`;
  $('#detail-title').textContent = label;
  $('#detail-note').textContent = album.note;
  for (const id of ['prev-photo','next-photo']) $('#'+id).disabled = album.photos.length < 2;
}

tree.addEventListener('click', event => {
  const target = event.target.closest('[data-index]');
  if (!target) return;
  const row = +target.closest('.stage').dataset.step;
  if (document.body.classList.contains('compact')) return jump(row);
  opener = target;
  album = current.steps[row].items[+target.closest('.node').dataset.item];
  $('#detail-case').textContent = `${current.title}　/　${number(row+1)}　${current.steps[row].name}`;
  showPhoto(+target.dataset.index);
  dialog.showModal();
});
$('#prev-photo').onclick = () => showPhoto(frame-1);
$('#next-photo').onclick = () => showPhoto(frame+1);
$('#close-detail').onclick = () => dialog.close();
dialog.onkeydown = e => {
  if (e.key === 'ArrowLeft') showPhoto(frame-1);
  if (e.key === 'ArrowRight') showPhoto(frame+1);
};
dialog.onclick = e => {
  if (e.target !== dialog) return;
  const box = dialog.getBoundingClientRect();
  if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) dialog.close();
};
dialog.onclose = () => { $('#detail-photo').removeAttribute('src'); opener.focus({preventScroll:true}); };
$('#mode').onclick = () => { compact(!document.body.classList.contains('compact')); window.scrollTo(0,0); };
$('#stages').onclick = e => {
  const button = e.target.closest('button');
  if (button) jump(+button.dataset.step);
};
window.addEventListener('beforeprint',draw);
window.addEventListener('afterprint',draw);
window.addEventListener('hashchange',showCase);
window.addEventListener('scroll',highlight,{passive:true});
tree.addEventListener('load', event => {
  if (event.target.closest('.hero')) draw();
}, true);
showCase();
new ResizeObserver(draw).observe(tree);
document.fonts.ready.then(draw);
