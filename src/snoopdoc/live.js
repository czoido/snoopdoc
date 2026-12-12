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
let nodes = new Map();
const edges = [];
const unread = new Map();
let selected = null;
let focusedProject = null;
let loaded = false;

function element(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

const symbols = {
  Agent: "M5 6l6 6-6 6m8 0h6",
  Python: "M8 7l-5 5 5 5m8-10 5 5-5 5M14 4l-4 16",
  Web: "M3 4h18v16H3zM3 9h18M6 6.5h1m2 0h1",
  Config: "M9 3H7v7l-3 2 3 2v7h2M15 3h2v7l3 2-3 2v7h-2",
  Images: "M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M15 8h1",
  Data: "M3 4h18v16H3zM3 9h18M3 14h18M10 9v11",
  Markdown: "M2 5h20v14H2zM5 15V9l3 4 3-4v6M17 9v6m-2-2 2 2 2-2",
  Documents: "M6 2h8l5 5v15H5V2zm8 0v6h5M9 12h6m-6 4h5"
};

function icon(group) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = '<path d="' + (symbols[group] || symbols.Documents) + '"/>';
  return svg;
}

const params = new URLSearchParams(location.search);
const initialHours = Number(params.get("hours") || 1);
if (initialHours > 0 && Number.isFinite(initialHours)) {
  if (![...windowSize.options].some(option => Number(option.value) === initialHours)) {
    windowSize.add(new Option("Last " + initialHours + " h", initialHours));
  }
  windowSize.value = String(initialHours);
}

// The URL is the filter state for this tab. Changing it never changes the hook or other open maps.
const menu = $("#types");
const filters = $("#filters");
const known = Object.values(fileGroups).flat();
const initial = params.get("include")?.split(",").filter(ext => /^[a-z0-9][a-z0-9_+-]*$/i.test(ext));
let included = new Set(initial?.length ? initial.map(ext => ext.toLowerCase()) : fileGroups.Markdown);
let allTypes = params.get("all") === "1";
const extra = [...included].filter(ext => !known.includes(ext));
if (extra.length) fileGroups.Other = extra;

function queryString() {
  const query = new URLSearchParams({hours: windowSize.value});
  if (allTypes) query.set("all", "1");
  else if ([...included].join() !== fileGroups.Markdown.join()) query.set("include", [...included].join());
  return "?" + query;
}

function updateFilters() {
  let summary = included.size + " types";
  if (included.size <= 2) summary = [...included].join(", ").toUpperCase();
  for (const box of filters.querySelectorAll("input")) {
    const group = fileGroups[box.value];
    const count = group?.filter(ext => included.has(ext)).length;
    box.checked = allTypes || (!!group && count === group.length);
    box.indeterminate = !box.checked && count > 0;
    if (box.checked && group?.length === included.size) summary = box.value;
  }
  for (const chip of filters.querySelectorAll(".extensions button")) {
    chip.setAttribute("aria-pressed", allTypes || included.has(chip.value));
  }
  $("#types summary span").textContent = allTypes ? "All files" : summary;
}

function choose(types, enabled) {
  if (!types) {
    allTypes = enabled;
    if (!enabled) included = new Set(fileGroups.Markdown);
  } else {
    if (allTypes) included = new Set(Object.values(fileGroups).flat());
    allTypes = false;
    for (const ext of types) {
      if (enabled) included.add(ext);
      else included.delete(ext);
    }
    if (!included.size) included = new Set(fileGroups.Markdown);
  }
  updateFilters();
  windowSize.onchange();
}

for (const [label, types] of Object.entries({"All files": null, ...fileGroups})) {
  const row = element("label", "");
  const box = element("input", "");
  box.type = "checkbox";
  box.value = label;
  box.onchange = () => choose(types, box.checked);
  row.append(box, label);
  const group = element("div", "filter-group");
  group.append(row);
  filters.append(group);
  if (!types) continue;
  const only = element("button", "only", "Only");
  only.setAttribute("aria-label", "Only " + label);
  only.onclick = () => {
    included.clear();
    allTypes = false;
    choose(types, true);
  };
  group.append(only);
  const chips = element("div", "extensions");
  for (const ext of types) {
    const chip = element("button", "", "." + ext);
    chip.value = ext;
    chip.onclick = () => choose([ext], !allTypes && !included.has(ext));
    chips.append(chip);
  }
  filters.append(chips);
}
const reset = element("button", "", "Reset to Markdown");
reset.id = "reset";
reset.onclick = () => choose(null, false);
filters.append(reset);
updateFilters();
document.addEventListener("pointerdown", event => {
  if (!menu.contains(event.target)) menu.open = false;
});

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
  if (doc.external || doc.group !== "Markdown") return "/__snoopdoc/live/preview/" + doc.id;
  return "/" + doc.localPath.split("/").map(encodeURIComponent).join("/");
}

function toggleList(show) {
  $("main").classList.toggle("listing", show);
  $("#toggle").setAttribute("aria-expanded", show);
}

function selectDocument(doc) {
  clearTimeout(hoverTimer);
  hovered = null;
  selected = doc?.id || null;
  $("#filename").textContent = doc ? doc.project + "/" + doc.path : frame.contentDocument.title;
  $("#open").href = doc ? urlFor(doc) : frame.contentWindow.location.href;
  const separate = doc?.external && doc.group === "Markdown";
  if (separate) $("#open").href = "/__snoopdoc/show?id=" + doc.id;
  $("#open").target = separate ? "_self" : "_blank";
  highlight();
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
  highlight();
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
  const targets = new Map();
  for (const item of documents.values()) {
    if (doc?.external) {
      if (doc.projectId === item.projectId) targets.set(item.path, item);
    } else if (item.localPath) targets.set(item.localPath, item);
  }
  for (const link of page.querySelectorAll("a[href]")) {
    const href = link.getAttribute("href");
    if (href.startsWith("#")) continue;
    if (link.origin !== location.origin) {
      link.target = "_blank";
      link.rel = "noopener";
      continue;
    }
    let target;
    try {
      const base = doc?.external ? location.origin + "/" + doc.path.split("/").map(encodeURIComponent).join("/") : page.URL;
      target = targets.get(decodeURIComponent(new URL(href, base).pathname.slice(1)));
    } catch {}
    if (target && (doc?.external || target.group !== "Markdown")) {
      link.href = urlFor(target) + link.hash;
    } else if (doc?.external) {
      // Only logged files can be previewed outside this folder.
      link.href = "/__snoopdoc/show?id=" + doc.id + "&link=" + encodeURIComponent(href);
    }
  }
});
document.addEventListener("visibilitychange", markRead);

function projectHeading({project, projectId}) {
  const heading = element("h2", "project-title");
  const button = element("button", "");
  button.dataset.project = projectId;
  button.title = "Focus project " + project;
  button.setAttribute("aria-label", button.title);
  button.append(element("span", "truncate", project), $("#fit svg").cloneNode(true));
  button.onclick = () => {
    toggleList(false);
    focusProject(projectId);
  };
  heading.append(button);
  return heading;
}

function fileRow(doc) {
  const row = element("button", "row");
  row.dataset.id = doc.id;
  row.style.setProperty("--color", doc.color);
  row.title = describe(doc);
  const title = element("span", "title");
  const folder = doc.path.slice(0, -doc.name.length);
  const label = doc.sessions.map(edit => edit.agent).join(", ") || (doc.context ? "Referenced" : doc.group);
  title.append(element("strong", "truncate", doc.name),
               element("small", "truncate", [folder.slice(0, -1), label].filter(Boolean).join(" · ")));
  const when = element("span", "when");
  if (!doc.context) {
    const time = element("time", "", age(doc.modified));
    time.dateTime = new Date(doc.modified * 1000).toISOString();
    when.append(time);
  }
  if (doc.count) when.append(badge(doc.count));
  row.append(icon(doc.group), title, when);
  row.onclick = () => openDocument(doc);
  watchHover(row);
  return row;
}

// A quick pass over files should not redraw the connections. Share the delay across
// the list and the map so moving directly between targets skips the unhighlighted state.
let hovered = null, hoverTimer;
function watchHover(button) {
  button.onpointerenter = event => {
    if (event.pointerType !== "touch" && !drag) queueHover(button.dataset.id);
  };
  button.onpointerleave = () => queueHover(null);
}

function queueHover(id) {
  clearTimeout(hoverTimer);
  if (id === hovered) return;
  hoverTimer = setTimeout(() => {
    hovered = id;
    highlight();
  }, id ? 160 : 220);
}

function highlight() {
  if (!nodes.has(hovered)) hovered = null;
  const id = hovered || (nodes.has(selected) ? selected : null);
  const related = new Set();
  for (const edge of edges) {
    const connected = edge.from.id === id || edge.to.id === id;
    edge.line.classList.toggle("active", connected);
    edge.line.classList.toggle("dim", !!id && !connected);
    if (connected) {
      related.add(edge.from.id);
      related.add(edge.to.id);
    }
  }
  for (const node of nodes.values()) {
    node.button.classList.toggle("current", node.id === selected || node.id === hovered);
    node.button.classList.toggle("related", related.has(node.id));
  }
}

function addNode(id, label, caption, color, size, agent, doc) {
  const button = element("button", agent ? "node agent" : "node");
  button.dataset.id = id;
  button.style.setProperty("--color", color);
  button.style.setProperty("--size", size + "px");
  const core = element("span", "core");
  core.append(icon(agent ? "Agent" : doc.group));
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
  watchHover(button);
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
function layout(docs, agents, offset, grouped) {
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
  // Place shared targets near the files that reference them to reduce crossed arrows.
  const rank = new Map();
  docs.forEach((doc, index) => {
    for (const id of doc.links) rank.set(id, (rank.get(id) || 0) + index / incoming.get(id));
  });
  groups[2].sort((a, b) => (rank.get(a) || 0) - (rank.get(b) || 0));
  const portrait = map.clientWidth < 550 && map.clientHeight > map.clientWidth;
  const rows = portrait ? 2 : Math.max(3, Math.ceil(Math.sqrt((docs.length + agents.size) * 1.4)));
  let level = 0;
  for (const group of groups) {
    if (!group.length) continue;
    const height = Math.ceil(group.length / Math.ceil(group.length / rows));
    for (let start = 0; start < group.length; start += height) {
      const column = group.slice(start, start + height);
      column.forEach((id, i) => {
        const node = nodes.get(id);
        node.projectId = docs[0].projectId;
        const offset = i - (column.length - 1) / 2;
        node.x = portrait ? offset * 196 : level * 235;
        node.y = portrait ? level * 145 : offset * 148;
      });
      level++;
    }
  }
  // Center the columns in a labeled band for each project.
  if (!grouped) return 0;
  const points = groups.flat().map(id => nodes.get(id));
  const xs = points.map(n => n.x), ys = points.map(n => n.y);
  const x = Math.min(...xs), y = Math.min(...ys);
  const width = Math.max(...xs) - x, height = Math.max(...ys) - y;
  for (const point of points) {
    point.x -= x + width / 2;
    point.y += offset - y;
  }
  const area = element("div", "project-area truncate", docs[0].project);
  area.dataset.project = docs[0].projectId;
  Object.assign(area.style, {left: -(width / 2 + 105) + "px", top: (offset - 83) + "px",
    width: (width + 210) + "px", height: (height + 183) + "px"});
  $("#projects").append(area);
  return offset + height + 205;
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
  for (const animation of world.getAnimations()) animation.cancel();
  world.style.transform = "translate(" + left + "px," + topOffset + "px) scale(" + scale + ")";
  $("#zoom").textContent = Math.round(scale * 100) + "%";
}

function markProject(projectId) {
  focusedProject = projectId;
  for (const item of document.querySelectorAll("[data-project]")) {
    item.setAttribute("aria-current", item.dataset.project === projectId);
  }
}

function focusProject(projectId) {
  markProject(projectId);
  const start = getComputedStyle(world).transform;
  fit({projectId});
  if (matchMedia("(prefers-reduced-motion: no-preference)").matches) {
    world.animate([{transform: start}, {transform: world.style.transform}], {duration: 240, easing: "ease-out"});
  }
}

function fit({projectId = null, rescale = true} = {}) {
  const points = [...nodes.values()].filter(node => !projectId || node.projectId === projectId);
  if (!points.length || !map.clientWidth) return;
  const xs = points.map(n => n.x), ys = points.map(n => n.y);
  const x = Math.min(...xs), y = Math.min(...ys);
  const width = Math.max(...xs) - x, height = Math.max(...ys) - y;
  if (rescale) {
    scale = Math.min(projectId ? 2 : 1.15, (map.clientWidth - 28) / (width + 210),
                     Math.max(120, map.clientHeight - 130) / (height + 195));
  }
  left = map.clientWidth / 2 - (x + width / 2) * scale;
  topOffset = map.clientHeight / 2 - (y + height / 2 + 14) * scale;
  transform();
}

// Keep the visible node nearest the center in place as files and connections change.
let viewWidth = 0, viewHeight = 0;
function preserveView(previous) {
  const width = map.clientWidth, height = map.clientHeight;
  if (!nodes.size || !width || !height) return;
  let anchor, nearest = Infinity;
  for (const node of previous.values()) {
    if (!nodes.has(node.id)) continue;
    const x = left + node.x * scale, y = topOffset + node.y * scale;
    if (x < 0 || x > viewWidth || y < 0 || y > viewHeight) continue;
    const distance = Math.hypot(x - viewWidth / 2, y - viewHeight / 2);
    if (distance < nearest) {
      nearest = distance;
      anchor = node;
    }
  }
  if (anchor) {
    const next = nodes.get(anchor.id);
    const dx = (anchor.x - next.x) * scale + (width - viewWidth) / 2;
    const dy = (anchor.y - next.y) * scale + (height - viewHeight) / 2;
    left += dx;
    topOffset += dy;
    if (drag) {
      drag.x -= dx;
      drag.y -= dy;
    }
    transform();
  } else {
    // Fit only the first nonempty view. A new filter can replace every node.
    fit({projectId: focusedProject, rescale: !viewWidth});
  }
  viewWidth = width;
  viewHeight = height;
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
$("#fit").onclick = () => focusProject(null);
new ResizeObserver(draw).observe(map);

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
  const previous = nodes;
  nodes = new Map();
  $("#projects").replaceChildren();
  const projects = new Map();
  for (const doc of docs) {
    if (!projects.has(doc.projectId)) projects.set(doc.projectId, []);
    projects.get(doc.projectId).push(doc);
  }
  for (const group of projects.values()) {
    $("#files").append(projectHeading(group[0]));
    for (const doc of group) $("#files").append(fileRow(doc));
  }
  $(".tools").hidden = !docs.length;
  $("#empty").hidden = !!docs.length;
  if (!docs.length) {
    $("#empty h2").textContent = query ? "No matching files" : "Watching for changes";
    $("#empty p").textContent = query ? "Try a different file or agent." :
      "Save a file in this folder, change the file types or use the agent hook in any project.";
    $("#empty button").textContent = query ? "Clear search" : "Show the last 24 hours";
    $("#empty button").hidden = !query && Number(windowSize.value) >= 24;
    $("#empty button").onclick = () => {
      if (query) { search.value = ""; draw(); }
      else { windowSize.value = "24"; windowSize.onchange(); }
    };
  }

  let offset = 0;
  // Keep the map stable while the list above follows the latest edit.
  for (const [projectId, group] of [...projects].sort(([a], [b]) => a.localeCompare(b))) {
    group.sort((a, b) => a.owner.localeCompare(b.owner) || a.path.localeCompare(b.path));
    const agents = new Map();
    for (const doc of group) {
      for (const edit of doc.sessions) agents.set(projectId + ":" + edit.session, edit);
    }
    for (const [id, edit] of agents) {
      addNode(id, edit.agent, edit.session.slice(0, 4), sessionColor(edit.session), 47, true);
    }
    for (const doc of group) {
      const size = doc.context ? 38 : 50 + Math.min(28, 8 * Math.log2(Math.max(1, doc.edits.length)));
      const folder = doc.path.slice(0, -doc.name.length - 1);
      const caption = folder || (projects.size > 1 ? doc.group : doc.project);
      addNode(doc.id, doc.name, caption, doc.color, size, false, doc);
    }
    offset = layout(group, agents, offset, projects.size > 1);
  }
  for (const doc of docs) {
    for (const edit of doc.sessions) connect(nodes.get(doc.projectId + ":" + edit.session), nodes.get(doc.id));
    for (const id of doc.links) if (nodes.has(id)) connect(nodes.get(doc.id), nodes.get(id));
  }
  highlight();
  position();
  markProject(projects.has(focusedProject) ? focusedProject : null);
  preserveView(previous);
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
    else if (fresh && (fresh.external || fresh.group !== "Markdown") && fresh.version !== old.version) {
      frame.src = urlFor(fresh) + "?review=1";
    }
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
    const response = await fetch("/__snoopdoc/live/data" + queryString(), {signal: request.signal});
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
  history.replaceState(null, "", queryString());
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
    if (menu.open) menu.open = false;
    else if (!$("#reader").hidden) closeDocument();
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
