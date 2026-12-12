// No external scripts or network services. The same browser tab keeps the map and its reader.
const $ = (selector) => document.querySelector(selector);
const map = $("#map");
const world = $("#world");
const frame = $("iframe");
const windowSize = $("#hours");
const search = $("#search");
const theme = document.documentElement;
const palette = [
  "light-dark(#2266c9, #81b9ff)", "light-dark(#b55422, #ffa578)", "light-dark(#147866, #63d5bf)",
  "light-dark(#8344bc, #cd9fff)", "light-dark(#bd3970, #fd91be)", "light-dark(#847000, #dcca6b)"
];
const colors = new Map();
const documents = new Map();
const nodes = new Map();
const edges = [];
const unread = new Map();
let selected = null;
let graphKey = "";
let loaded = false;

function element(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function icon(agent) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = agent
    ? '<path d="M5 6l6 6-6 6m8 0h6"/>'
    : '<path d="M6 2h8l5 5v15H5V2zm8 0v6h5M9 12h6m-6 4h5"/>';
  return svg;
}

const initialHours = Number(new URLSearchParams(location.search).get("hours"));
if (initialHours > 0 && Number.isFinite(initialHours)) {
  if (![...windowSize.options].some(option => Number(option.value) === initialHours)) {
    windowSize.add(new Option("Last " + initialHours + " h", initialHours));
  }
  windowSize.value = String(initialHours);
}

function age(timestamp) {
  const seconds = Math.max(0, Math.floor(Date.now() / 1000 - timestamp));
  if (seconds < 5) return "now";
  if (seconds < 60) return seconds + "s";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m";
  if (seconds < 86400) return Math.floor(seconds / 3600) + "h";
  return Math.floor(seconds / 86400) + "d";
}

function sessionColor(id) {
  if (!colors.has(id)) colors.set(id, palette[colors.size % palette.length]);
  return colors.get(id);
}

function sessionName(edit) {
  return edit.agent + (edit.session ? " · " + edit.session.slice(0, 4) : "");
}

function describe(doc) {
  return [doc.project + "/" + doc.path, doc.title, ...doc.sessions.map(sessionName)].filter(Boolean).join("\n");
}

// Count successful hook writes, or distinct file versions observed between polls for a local file.
// Only the reader can acknowledge an edit. Changing the time filter never marks a file as read.
function updateUnread(doc) {
  if (doc.context) {
    doc.count = 0;
    return;
  }
  const key = "snoopdoc-live:" + doc.id;
  let state = unread.get(doc.id);
  if (!state) {
    try { state = JSON.parse(sessionStorage.getItem(key)); } catch {}
  }
  if (!state) state = {read: 0, local: 0};
  const latestHook = doc.edits[0]?.at || 0;
  if (doc.version !== state.version && doc.modified > latestHook) {
    state.local++;
  }
  if (latestHook && latestHook >= doc.modified) state.local = 0;
  state.version = doc.version;
  doc.count = state.local + doc.edits.filter(edit => edit.at > state.read).length;
  unread.set(doc.id, state);
  try { sessionStorage.setItem(key, JSON.stringify(state)); } catch {}
}

// The reader reloads independently. Whichever finishes last acknowledges the matching revision.
function markRead() {
  const doc = documents.get(selected);
  if (!doc?.count || document.hidden) return;
  const article = frame.contentDocument?.querySelector(".markdown-body");
  if (!article || article.dataset.version !== doc.version || article.dataset.pending !== "0" ||
      frame.contentWindow.location.pathname !== urlFor(doc)) return;
  const state = unread.get(doc.id);
  state.read = doc.modified;
  state.local = 0;
  updateUnread(doc);
  document.querySelectorAll('[data-id="' + doc.id + '"] .badge').forEach(item => item.remove());
  updateLegend();
}

function badge(count) {
  const item = element("span", "badge", count);
  item.title = count + (count === 1 ? " unread edit" : " unread edits");
  item.setAttribute("aria-label", item.title);
  return item;
}

function urlFor(doc) {
  if (doc.external) return "/__snoopdoc/live/preview/" + doc.id;
  return "/" + doc.path.split("/").map(encodeURIComponent).join("/");
}

function toggleList(show) {
  $("main").classList.toggle("listing", show);
  $("#toggle").setAttribute("aria-expanded", show);
}

function selectDocument(doc) {
  selected = doc?.id || null;
  $("#filename").textContent = doc ? doc.project + "/" + doc.path : frame.contentDocument.title;
  $("#open").href = doc ? urlFor(doc) : frame.contentWindow.location.href;
  if (doc?.external) $("#open").href = "/__snoopdoc/show?id=" + doc.id;
  $("#open").target = doc?.external ? "_self" : "_blank";
  for (const node of nodes.values()) node.button.classList.toggle("current", node.id === selected);
}

function openDocument(doc) {
  selectDocument(doc);
  toggleList(false);
  $("#reader").hidden = false;
  $("main").classList.add("reading");
  frame.src = urlFor(doc) + "?review=1";
}

function closeDocument() {
  $("#reader").hidden = true;
  $("main").classList.remove("reading");
  frame.src = "about:blank";
  const button = nodes.get(selected)?.button;
  selected = null;
  button?.classList.remove("current");
  button?.focus({preventScroll: true});
}

frame.addEventListener("load", () => {
  const page = frame.contentDocument;
  if (!page || $("#reader").hidden) return;
  const doc = [...documents.values()].find(item => urlFor(item) === frame.contentWindow.location.pathname);
  selectDocument(doc);
  page.addEventListener("keydown", event => { if (event.key === "Escape") closeDocument(); });
  page.addEventListener("snoopdoc-read", markRead);
  markRead();
  for (const link of page.querySelectorAll("a[href]")) {
    const href = link.getAttribute("href");
    if (href.startsWith("#")) continue;
    if (link.origin !== location.origin) {
      link.target = "_blank";
      link.rel = "noopener";
    } else if (doc?.external) {
      // Only logged documents can be previewed outside this folder.
      link.href = "/__snoopdoc/show?id=" + doc.id + "&link=" + encodeURIComponent(href);
    }
  }
});
document.addEventListener("visibilitychange", markRead);

function fileRow(doc) {
  const row = element("button", "row");
  row.dataset.id = doc.id;
  row.style.setProperty("--color", doc.color);
  row.title = describe(doc);
  const title = element("span", "title");
  const folder = doc.path.slice(0, -doc.name.length);
  const label = doc.sessions.map(edit => edit.agent).join(", ");
  title.append(element("strong", "truncate", doc.name),
               element("small", "truncate", [doc.project + (folder ? "/" + folder.slice(0, -1) : ""), label].filter(Boolean).join(" · ")));
  const when = element("span", "when");
  if (!doc.context) {
    const time = element("time", "", age(doc.modified));
    time.dateTime = new Date(doc.modified * 1000).toISOString();
    when.append(time);
  }
  if (doc.count) when.append(badge(doc.count));
  row.append(icon(false), title, when);
  row.onclick = () => openDocument(doc);
  row.onpointerenter = () => highlight(doc.id);
  row.onpointerleave = () => highlight(null);
  return row;
}

function highlight(id) {
  const related = new Set([id]);
  for (const edge of edges) {
    const connected = edge.from.id === id || edge.to.id === id;
    edge.line.classList.toggle("dim", !!id && !connected);
    if (connected) {
      related.add(edge.from.id);
      related.add(edge.to.id);
    }
  }
  for (const node of nodes.values()) node.button.classList.toggle("dim", !!id && !related.has(node.id));
}

function addNode(id, label, caption, color, size, agent, doc) {
  const button = element("button", agent ? "node agent" : "node");
  button.dataset.id = id;
  button.style.setProperty("--color", color);
  button.style.setProperty("--size", size + "px");
  const core = element("span", "core");
  core.append(icon(agent));
  button.append(core, element("span", "label truncate", label), element("span", "caption truncate", caption));
  if (agent) {
    button.title = "Filter by " + label + " " + caption;
    button.onclick = () => {
      if (!$("#reader").hidden) closeDocument();
      search.value = search.value === caption ? "" : caption;
      draw();
    };
  } else {
    button.title = describe(doc);
    button.classList.toggle("current", id === selected);
    button.classList.toggle("context", doc.context);
    button.classList.toggle("pulse", doc.pulse);
    doc.pulse = false;
    if (doc.count) core.append(badge(doc.count));
    if (doc.sessions.length > 1) {
      const marks = element("span", "marks");
      for (const edit of doc.sessions) {
        const mark = element("i", "");
        mark.style.background = sessionColor(edit.session);
        marks.append(mark);
      }
      core.append(marks);
    }
    button.onclick = () => openDocument(doc);
  }
  button.onpointerenter = () => highlight(id);
  button.onpointerleave = () => highlight(null);
  $("#nodes").append(button);
  nodes.set(id, {id, button, color, size, agent});
}

function connect(from, to) {
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("stroke", from.agent ? from.color : "var(--link)");
  if (from.agent) line.classList.add("writes");
  else line.setAttribute("marker-end", "url(#arrow)");
  $("#edges g").append(line);
  edges.push({from, to, line});
}

// Stable columns keep the map still when a document is saved. Writers sit to the left,
// shared targets to the right. Wrap large groups so a busy project doesn't become a long strip.
function layout(docs, agents) {
  const incoming = new Map();
  for (const doc of docs) {
    for (const id of doc.links) incoming.set(id, (incoming.get(id) || 0) + 1);
  }
  const groups = [[...agents.keys()], [], [], []];
  for (const doc of docs) {
    const count = incoming.get(doc.id) || 0;
    const shared = doc.sessions.length > 1 || count > 1 || (count && !doc.links.length);
    const column = doc.context ? 3 : shared ? 2 : 1;
    groups[column].push(doc.id);
  }
  const portrait = map.clientWidth < 550 && map.clientHeight > map.clientWidth;
  const rows = portrait ? 2 : Math.max(3, Math.ceil(Math.sqrt(nodes.size * 1.4)));
  let level = 0;
  for (const group of groups) {
    if (!group.length) continue;
    const height = Math.ceil(group.length / Math.ceil(group.length / rows));
    for (let start = 0; start < group.length; start += height) {
      const column = group.slice(start, start + height);
      column.forEach((id, i) => {
        const node = nodes.get(id);
        const offset = i - (column.length - 1) / 2;
        node.x = portrait ? offset * 196 : level * 235;
        node.y = portrait ? level * 145 : offset * 148;
      });
      level++;
    }
  }
  position();
}

function position() {
  for (const node of nodes.values()) {
    node.button.style.left = node.x + "px";
    node.button.style.top = (node.y - node.size / 2) + "px";
  }
  for (const {from, to, line} of edges) {
    const right = from.x <= to.x ? 1 : -1;
    const same = Math.abs(to.x - from.x) < 70;
    const start = from.x + right * (from.size / 2 + 5);
    const end = to.x + (same ? right : -right) * (to.size / 2 + 9);
    const curve = same ? 87 : Math.abs(to.x - from.x) * .44;
    line.setAttribute("d", "M" + start + "," + from.y + " C" + (start + right * curve) + "," + from.y +
      " " + (end + (same ? right : -right) * curve) + "," + to.y + " " + end + "," + to.y);
  }
}

let scale = 1, left = 0, topOffset = 0;
function transform() {
  world.style.transform = "translate(" + left + "px," + topOffset + "px) scale(" + scale + ")";
  $("#zoom").textContent = Math.round(scale * 100) + "%";
}

function fit() {
  if (!nodes.size || !map.clientWidth) return;
  const points = [...nodes.values()];
  const xs = points.map(n => n.x), ys = points.map(n => n.y);
  const x = Math.min(...xs), y = Math.min(...ys);
  const width = Math.max(...xs) - x, height = Math.max(...ys) - y;
  scale = Math.min(1.15, (map.clientWidth - 28) / (width + 210), Math.max(120, map.clientHeight - 130) / (height + 148));
  left = map.clientWidth / 2 - (x + width / 2) * scale;
  topOffset = map.clientHeight / 2 - (y + height / 2 + 14) * scale;
  transform();
}

function zoom(factor, x = map.clientWidth / 2, y = map.clientHeight / 2) {
  const next = Math.min(3, Math.max(.08, scale * factor));
  left = x - (x - left) * next / scale;
  topOffset = y - (y - topOffset) * next / scale;
  scale = next;
  transform();
}

let drag;
map.addEventListener("pointerdown", event => {
  if (event.button !== 0 || event.target.closest("button, .tools, .legend, #empty")) return;
  map.setPointerCapture(event.pointerId);
  drag = {x: event.clientX - left, y: event.clientY - topOffset};
  map.classList.add("dragging");
});
map.addEventListener("pointermove", event => {
  if (!drag) return;
  left = event.clientX - drag.x;
  topOffset = event.clientY - drag.y;
  transform();
});
map.addEventListener("lostpointercapture", () => { drag = null; map.classList.remove("dragging"); });
map.addEventListener("wheel", event => {
  event.preventDefault();
  const bounds = map.getBoundingClientRect();
  zoom(Math.exp(-event.deltaY * .002), event.clientX - bounds.left, event.clientY - bounds.top);
}, {passive: false});
$("#plus").onclick = () => zoom(1.25);
$("#minus").onclick = () => zoom(.8);
$("#fit").onclick = fit;
new ResizeObserver(() => {
  draw();
  fit();
}).observe(map);

function updateLegend() {
  $("#agent-key").hidden = !edges.some(edge => edge.from.agent);
  $("#link-key").hidden = !edges.some(edge => !edge.from.agent);
  $("#unread-key").hidden = !$("#nodes .badge");
  $(".legend").hidden = !$(".legend span:not([hidden])");
}

function draw() {
  const query = search.value.trim().toLowerCase();
  const docs = [...documents.values()].filter(doc => describe(doc).toLowerCase().includes(query));
  $("#total").textContent = docs.filter(doc => !doc.context).length;
  $("#files").replaceChildren();
  $("#nodes").replaceChildren();
  $("#edges g").replaceChildren();
  edges.length = 0;
  nodes.clear();
  let context = false;
  for (const doc of docs) {
    if (doc.context && !context) {
      const heading = element("h2", "", "Linked documents");
      heading.id = "linked";
      $("#files").append(heading);
      context = true;
    }
    $("#files").append(fileRow(doc));
  }
  $(".tools").hidden = !docs.length;
  $("#empty").hidden = !!docs.length;
  if (!docs.length) {
    $("#empty h2").textContent = query ? "No matching documents" : "Watching for Markdown edits";
    $("#empty p").textContent = query ? "Try a different file or agent." :
      "Save a Markdown file in this folder or use the agent hook in any project.";
    $("#empty button").textContent = query ? "Clear search" : "Show the last 24 hours";
    $("#empty button").hidden = !query && Number(windowSize.value) >= 24;
    $("#empty button").onclick = () => {
      if (query) { search.value = ""; draw(); }
      else { windowSize.value = "24"; windowSize.onchange(); }
    };
  }

  docs.sort((a, b) => a.owner.localeCompare(b.owner) || a.path.localeCompare(b.path) || a.id.localeCompare(b.id));
  const agents = new Map();
  for (const doc of docs) {
    for (const edit of doc.sessions) agents.set(edit.session, edit);
  }
  for (const [id, edit] of agents) addNode(id, edit.agent, id.slice(0, 4), sessionColor(id), 47, true);
  const names = new Set(), duplicate = new Set();
  for (const doc of docs) {
    if (names.has(doc.name)) duplicate.add(doc.name);
    names.add(doc.name);
  }
  for (const doc of docs) {
    const size = doc.context ? 38 : 50 + Math.min(28, 8 * Math.log2(Math.max(1, doc.edits.length)));
    const caption = duplicate.has(doc.name) ? doc.project + "/" + doc.path : doc.project;
    addNode(doc.id, doc.name, caption, doc.color, size, false, doc);
  }
  for (const doc of docs) {
    for (const edit of doc.sessions) connect(nodes.get(edit.session), nodes.get(doc.id));
    for (const id of doc.links) if (nodes.has(id)) connect(nodes.get(doc.id), nodes.get(id));
  }
  const key = [...nodes.keys()].join(",") + ":" + edges.map(edge => edge.from.id + edge.to.id).join(",");
  layout(docs, agents);
  if (key !== graphKey) fit();
  graphKey = key;
  updateLegend();
}

function receive(data) {
  $("#folder").textContent = data.folder;
  const next = new Map();
  let changed = !loaded || data.documents.length !== documents.size;
  for (const doc of data.documents) {
    const previous = documents.get(doc.id);
    doc.pulse = loaded && (!previous || previous.version !== doc.version || previous.edits[0]?.at !== doc.edits[0]?.at);
    doc.sessions = [...new Map(doc.edits.map(edit => [edit.session, edit])).values()];
    doc.owner = doc.sessions[0]?.session || "";
    doc.color = doc.sessions.length ? sessionColor(doc.owner) : "var(--link)";
    if (doc.pulse || !previous || previous.context !== doc.context || previous.edits.length !== doc.edits.length ||
        previous.links.join() !== doc.links.join()) changed = true;
    updateUnread(doc);
    next.set(doc.id, doc);
  }
  if (changed) {
    const old = documents.get(selected);
    documents.clear();
    for (const [id, doc] of next) documents.set(id, doc);
    const fresh = documents.get(selected);
    if (selected && !fresh) closeDocument();
    else if (fresh?.external && fresh.version !== old.version) frame.contentWindow.location.reload();
    draw();
    markRead();
  } else {
    for (const time of document.querySelectorAll("time")) {
      time.textContent = age(documents.get(time.closest("button").dataset.id).modified);
    }
  }
  loaded = true;
}

let timer, current;
async function poll() {
  clearTimeout(timer);
  current?.abort();
  const request = current = new AbortController();
  try {
    const response = await fetch("/__snoopdoc/live/data?hours=" + windowSize.value, {signal: request.signal});
    if (!response.ok) throw new Error(response.statusText);
    receive(await response.json());
    $("#status").textContent = "Live";
    $("#status").classList.remove("offline");
  } catch (error) {
    if (request.signal.aborted) return;
    $("#status").textContent = "Reconnecting";
    $("#status").classList.add("offline");
  }
  timer = setTimeout(poll, 2000);
}

windowSize.onchange = () => {
  history.replaceState(null, "", "?hours=" + windowSize.value);
  poll();
};
search.oninput = draw;
$("#toggle").onclick = () => {
  if (!$("#reader").hidden) closeDocument();
  toggleList(!$("main").classList.contains("listing"));
};
$("#close").onclick = closeDocument;
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    if (!$("#reader").hidden) closeDocument();
    else toggleList(false);
  }
});
$("#theme").onclick = () => {
  const dark = getComputedStyle(theme).colorScheme === "dark" ||
    (theme.dataset.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  theme.dataset.theme = dark ? "light" : "dark";
  fetch("/__snoopdoc/theme?set=" + theme.dataset.theme).catch(() => {});
  if (frame.contentDocument) frame.contentDocument.documentElement.dataset.theme = theme.dataset.theme;
};
poll();
