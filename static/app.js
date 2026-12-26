const $ = (id) => document.getElementById(id);
const root = document.documentElement;
const HOSTS = {
  youtube: ['youtube.com', 'youtu.be'],
  tiktok: ['tiktok.com'],
  facebook: ['facebook.com', 'fb.watch', 'fb.com'],
};
const ACTIVE = ['queued', 'preparing', 'downloading', 'processing'];
const NOTES = {
  'mp3-320': 'Mở được trên mọi thiết bị',
  'mp3-192': 'File nhẹ hơn',
  m4a: 'Giữ chất lượng của bản gốc',
};

let video = null;        // thông tin video đang xem
let lookup = null;       // AbortController của lần đọc link hiện tại
let polling = false;
const mine = new Set();  // lượt tải bắt đầu ở tab này: tự lưu khi xong
const cards = new Map();

/* ---------- Tiện ích ---------- */
async function api(path, options = {}) {
  if (options.body) options.headers = { 'Content-Type': 'application/json' };
  let res;
  try {
    res = await fetch(path, options);
  } catch (err) {
    if (err.name === 'AbortError') throw err;
    throw new Error('Không kết nối được tới DowVideo. Kiểm tra cửa sổ chay.bat còn mở không.');
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Có lỗi xảy ra. Thử lại.');
  return data;
}

function detect(text) {
  let host;
  try { host = new URL(text.includes('://') ? text : `https://${text}`).hostname; } catch { return null; }
  return Object.keys(HOSTS).find((p) => HOSTS[p].some((d) => host === d || host.endsWith(`.${d}`))) || null;
}

const number = (n, digits = 1) => n.toLocaleString('vi-VN', { maximumFractionDigits: digits });
function bytes(n) {
  if (!n) return '';
  if (n >= 1024 ** 3) return `${number(n / 1024 ** 3, 2)} GB`;
  if (n >= 1024 ** 2) return `${number(n / 1024 ** 2)} MB`;
  return `${number(n / 1024, 0)} KB`;
}
function clock(total) {
  if (!total) return '';
  const s = Math.round(total);
  const pad = (n) => String(n).padStart(2, '0');
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`;
}
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

/* ---------- Đọc link ---------- */
function paint() {
  const platform = detect($('url').value.trim());
  if (platform) root.dataset.platform = platform;
  else delete root.dataset.platform;
  return platform;
}

function show(section) {
  for (const id of ['guide', 'loading', 'result']) $(id).hidden = id !== section;
}

async function find() {
  const url = $('url').value.trim();
  $('link-error').textContent = '';
  if (!paint()) {
    lookup?.abort();
    $('find').disabled = false;
    $('link-error').textContent = url
      ? 'Link này không thuộc YouTube, TikTok hay Facebook. Kiểm tra lại link rồi dán lại.'
      : 'Hãy dán link video vào ô phía trên.';
    $('url').focus();
    show('guide');
    return;
  }
  lookup?.abort();
  const current = lookup = new AbortController();
  $('find').disabled = true;
  $('find').textContent = 'Đang đọc link…';
  show('loading');
  try {
    video = await api('/api/info', { method: 'POST', body: JSON.stringify({ url }), signal: current.signal });
    if (current !== lookup) return;
    renderVideo();
    show('result');
    $('video-title').focus({ preventScroll: true });
    if (matchMedia('(max-width: 900px)').matches) $('result').scrollIntoView({ block: 'start' });
  } catch (err) {
    if (err.name === 'AbortError' || current !== lookup) return;
    $('link-error').textContent = err.message;
    show('guide');
  } finally {
    if (current === lookup) {
      $('find').disabled = false;
      $('find').textContent = 'Lấy video';
    }
  }
}

function renderVideo() {
  $('video-title').textContent = video.title;
  $('video-author').textContent = video.author;
  $('duration').textContent = clock(video.duration);
  $('thumb').removeAttribute('src');
  $('thumb').hidden = !video.thumbnail;
  if (video.thumbnail) $('thumb').src = video.thumbnail;
  $('download-error').textContent = '';
  renderOptions();
}

const kind = () => document.querySelector('[name=kind]:checked').value;
const chosen = () => video[kind()].find((o) => o.id === document.querySelector('[name=quality]:checked').value);

function renderOptions() {
  const list = video[kind()];
  // Mặc định 1080p (hoặc mức cao nhất bên dưới): đủ nét. Ưu tiên H.264 vì mở được trên mọi máy.
  const preferred = kind() === 'video'
    ? list.find((o) => o.compat && !(parseInt(o.label, 10) > 1080)) || list.find((o) => parseInt(o.label, 10) <= 1080) || list[0]
    : list[0];
  $('options').replaceChildren(...list.map((option) => {
    const label = el('label', 'option');
    const input = el('input');
    Object.assign(input, { type: 'radio', name: 'quality', value: option.id, checked: option === preferred });
    label.append(input, el('span', 'dot'), el('b', '', option.label));
    const note = option.compat === false ? 'Nên mở bằng VLC' : NOTES[option.id];
    if (note) label.append(el('small', 'note', note));
    label.append(el('small', 'size', option.size ? `≈ ${bytes(option.size)}` : ''));
    return label;
  }));
  updateButton();
}

function updateButton() {
  $('download').textContent = `Tải ${kind() === 'video' ? 'video' : 'âm thanh'} ${chosen().label}`;
}

/* ---------- Lượt tải ---------- */
function stateText(job) {
  switch (job.status) {
    case 'queued': return 'Đang chờ đến lượt';
    case 'preparing': return 'Đang chuẩn bị';
    case 'downloading': return [
      `${number(job.percent, 0)}%`,
      job.speed && `${bytes(job.speed)}/giây`,
      job.eta && `còn ${clock(job.eta)}`,
    ].filter(Boolean).join(', ');
    case 'processing': return job.kind === 'audio' ? 'Đang chuyển sang file âm thanh' : 'Đang ghép hình và tiếng';
    case 'done': return `Đã xong, ${bytes(job.size)}`;
    case 'cancelled': return 'Đã hủy';
    default: return job.error;
  }
}

function makeCard(job) {
  const item = el('li', 'job');
  const text = el('div', 'job-text');
  const title = el('p', 'job-title', job.title);
  title.title = job.title;
  const state = el('p', 'job-state');
  text.append(title, state);
  const actions = el('div', 'job-actions');
  const save = el('a', '', 'Lưu file');
  save.href = `/api/jobs/${job.id}/file`;
  save.setAttribute('download', '');
  const remove = el('button');
  remove.type = 'button';
  remove.addEventListener('click', async () => {
    remove.disabled = true;
    try { await api(`/api/jobs/${job.id}`, { method: 'DELETE' }); } catch { /* đã hết hạn: danh sách tự cập nhật */ }
    refresh();
  });
  actions.append(save, remove);
  const bar = el('div', 'bar');
  bar.setAttribute('role', 'progressbar');
  bar.setAttribute('aria-label', `Tiến độ: ${job.title}`);
  const fill = el('i');
  bar.append(fill);
  item.append(text, actions, bar);
  return { item, state, save, remove, bar, fill, status: null };
}

function updateCard(card, job) {
  const active = ACTIVE.includes(job.status);
  card.item.dataset.status = job.status;
  card.state.textContent = `${job.label}: ${stateText(job)}`;
  card.save.hidden = job.status !== 'done';
  card.remove.textContent = active ? 'Hủy' : 'Xóa';
  card.remove.setAttribute('aria-label', `${active ? 'Hủy tải' : 'Xóa khỏi danh sách'}: ${job.title}`);
  if (card.status !== job.status) card.remove.disabled = false;
  card.bar.hidden = !active;
  card.bar.setAttribute('aria-valuenow', Math.round(job.percent));
  if (job.status !== 'preparing') card.fill.style.transform = `scaleX(${job.percent / 100})`;
  if (card.status !== job.status && mine.has(job.id) && !active) {
    mine.delete(job.id);
    if (job.status === 'done') card.save.click();
    $('announce').textContent = `${job.title}: ${stateText(job)}`;
  }
  card.status = job.status;
}

async function refresh() {
  let jobs;
  try { jobs = await api('/api/jobs'); } catch { return true; }
  const ids = new Set(jobs.map((j) => j.id));
  for (const [id, card] of cards) if (!ids.has(id)) { card.item.remove(); cards.delete(id); }
  $('downloads').hidden = !jobs.length;
  jobs.forEach((job, i) => {
    if (!cards.has(job.id)) cards.set(job.id, makeCard(job));
    const card = cards.get(job.id);
    if ($('jobs').children[i] !== card.item) $('jobs').insertBefore(card.item, $('jobs').children[i] || null);
    updateCard(card, job);
  });
  const active = jobs.filter((j) => ACTIVE.includes(j.status));
  const latest = active.length ? active : jobs.filter((j) => j.status === 'done').slice(0, 1);
  const level = latest.length ? latest.reduce((sum, j) => sum + j.percent, 0) / latest.length : 0;
  $('arrow-fill').style.transform = `translateY(${level - 100}%)`;
  return active.length > 0;
}

async function poll() {
  if (polling) return;
  polling = true;
  while (await refresh()) await new Promise((r) => setTimeout(r, 700));
  polling = false;
}

/* ---------- Sự kiện ---------- */
$('link-form').addEventListener('submit', (e) => { e.preventDefault(); find(); });
$('url').addEventListener('input', paint);
$('url').addEventListener('focus', () => $('url').select());
$('url').addEventListener('paste', () => setTimeout(() => { if (paint()) find(); }));
$('paste').addEventListener('click', async () => {
  try {
    $('url').value = (await navigator.clipboard.readText()).trim();
    find();
  } catch {
    $('url').focus();
    $('link-error').textContent = 'Trình duyệt chưa cho đọc bộ nhớ tạm. Nhấn Ctrl+V để dán.';
  }
});
$('thumb').addEventListener('error', () => { $('thumb').hidden = true; });
$('format-form').addEventListener('change', (e) => (e.target.name === 'kind' ? renderOptions() : updateButton()));
$('format-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const option = chosen();
  $('download').disabled = true;
  $('download-error').textContent = '';
  try {
    const job = await api('/api/jobs', {
      method: 'POST',
      body: JSON.stringify({ url: video.url, title: video.title, kind: kind(), quality: option.id, label: option.label }),
    });
    mine.add(job.id);
    await refresh();
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    cards.get(job.id)?.item.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' });
    poll();
  } catch (err) {
    $('download-error').textContent = err.message;
  } finally {
    $('download').disabled = false;
  }
});

poll();
