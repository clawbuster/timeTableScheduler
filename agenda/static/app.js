"use strict";
const $ = id => document.getElementById(id);
const form = $("event-form");
const field = name => form.elements.namedItem(name);
let week, mode = "upload", file = null, useSample = false, moving = null, review = null, busy = false;
let reading = null, imageURL = null;
const choices = new Map();
const dateFormatter = new Intl.DateTimeFormat("en-GB", {weekday:"short", day:"numeric", month:"short", year:"numeric", timeZone:"UTC"});
function dateOf(text) { return new Date(text + "T12:00:00Z"); }
function dayAfter(text, delta) {
  const date = dateOf(text);
  date.setUTCDate(date.getUTCDate() + delta);
  return date.toISOString().slice(0, 10);
}
function elem(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(text, cls, handler) {
  const b = elem("button", text, cls);
  b.type = "button";
  b.addEventListener("click", handler);
  return b;
}
function message(id, text = "") {
  $(id).textContent = text;
  $(id).hidden = !text;
}
async function api(url, body, raw = false) {
  const options = {cache:"no-store"};
  if (body !== undefined) {
    options.method = "POST";
    options.headers = {"X-StudentAgenda":"1", "Content-Type":raw ? "application/octet-stream" : "application/json"};
    options.body = raw ? body : JSON.stringify(body);
  }
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `The request returned HTTP ${res.status}.`);
  return data;
}
async function runTask(text, work, errorTarget = "local-error") {
  if (busy) return;
  busy = true;
  message("local-error"); message("global-error"); message("progress", text);
  const areas = [$("editor"), $("review"), $("outcome"), $("checker"), $("source-preview"), $("week-events"), $("refresh"), $("fresh-start"), document.querySelector(".week-controls")];
  areas.forEach(area => { area.inert = true; });
  try { await work(); }
  catch (error) {
    message(errorTarget, error.message || "The request could not finish.");
    $(errorTarget).scrollIntoView({block:"nearest"});
  }
  finally {
    busy = false;
    areas.forEach(area => { area.inert = false; });
    message("progress");
  }
}
function showPanel(name) {
  for (const id of ["editor", "checker", "review", "outcome"]) $(id).hidden = id !== name;
  $("source-preview").hidden = !(name === "checker" && imageURL);
  message("local-error");
}
function setMode(next) {
  mode = next; message("week-change");
  review = null; choices.clear(); showPanel("editor");
  $("tab-upload").setAttribute("aria-pressed", String(mode === "upload"));
  $("tab-manual").setAttribute("aria-pressed", String(mode === "manual"));
  $("upload-form").hidden = mode !== "upload";
  form.hidden = mode !== "manual";
  $("editor-title").textContent = moving && mode === "manual" ? "Reschedule event" : "Add to your calendar";
}
function resetManual() {
  moving = null; form.reset(); field("title").readOnly = false; field("location").readOnly = false;
  $("move-source").hidden = true; $("cancel-move").hidden = true;
  field("date").value = week || "";
  $("end-day-field").hidden = true; field("endDate").required = false;
}
function beginMove(e) {
  resetManual(); moving = e; setMode("manual");
  field("title").value = e.title; field("location").value = e.location;
  field("title").readOnly = true; field("location").readOnly = true;
  field("date").value = e.day; field("start").value = e.startTime; field("end").value = e.endTime;
  field("endDate").value = e.end.slice(0, 10);
  $("overnight").checked = e.day !== e.end.slice(0, 10);
  $("overnight").dispatchEvent(new Event("change"));
  message("move-source", `Currently booked for ${e.when}.`); $("cancel-move").hidden = false;
  field("date").focus();
}
function chooseFile(f, sample = false) {
  reading = null;
  if (imageURL) URL.revokeObjectURL(imageURL);
  $("thumbnail").removeAttribute("src"); $("full-image").removeAttribute("src"); imageURL = null;
  message("local-error"); file = null; useSample = false; $("review-file").disabled = true;
  $("file-label").textContent = "Drop your timetable here";
  $("file-info").textContent = "PDF, PNG, JPG or WebP up to 24 MiB";
  if (!f && !sample) return;
  if (!sample && (!/\.(pdf|png|jpe?g|webp)$/i.test(f.name) || f.size === 0 || f.size > 24 * 1024 * 1024)) {
    message("local-error", "Choose a nonempty PDF, PNG, JPEG or WebP up to 24 MiB."); return;
  }
  if (f && !f.name.toLowerCase().endsWith(".pdf")) {
    imageURL = URL.createObjectURL(f);
    $("thumbnail").src = $("full-image").src = imageURL;
  }
  file = f; useSample = sample; $("review-file").disabled = false;
  $("file-label").textContent = sample ? "timetable.png" : f.name;
  $("file-info").textContent = sample ? "Bundled example for 7–11 December 2026" : `${Math.max(1, Math.round(f.size / 1024))} KiB selected`;
}
async function loadWeek(day) {
  const data = await api("/api/week" + (day ? "?week=" + encodeURIComponent(day) : ""));
  $("fresh-start").disabled = false;
  week = data.week; $("week").value = week;
  $("calendar-name").textContent = data.demo ? "Offline demo calendar" : data.calendar;
  $("zone").textContent = data.zone;
  $("week-range").textContent = `${dateFormatter.format(dateOf(week))} – ${dateFormatter.format(dateOf(dayAfter(week, 6)))}`;
  const list = $("week-events"); list.replaceChildren();
  let lastDay, group;
  for (const e of data.events) {
    const groupDay = e.day < week ? week : e.day;
    if (groupDay !== lastDay) {
      group = elem("section", undefined, "day"); group.append(elem("h3", dateFormatter.format(dateOf(groupDay))));
      list.append(group); lastDay = groupDay;
    }
    const item = elem("div", undefined, "event"), body = elem("div");
    const multiDay = e.day !== e.end.slice(0, 10);
    body.append(elem("p", e.allDay ? "All day" : multiDay ? e.when : `${e.startTime}–${e.endTime}`, "event-time"), elem("strong", e.title));
    if (e.location) body.append(elem("p", e.location, "location"));
    item.append(body);
    if (!e.allDay) {
      const move = button("Reschedule", "text-btn", () => beginMove(e));
      move.setAttribute("aria-label", `Reschedule ${e.title}`); item.append(move);
    }
    group.append(item);
  }
  if (!data.events.length) list.append(elem("p", "No events this week.", "empty"));
  if (!field("date").value) field("date").value = week;
}
function changeWeek(day) {
  if (!day) return;
  runTask("Reading calendar…", async () => {
    const old = week;
    await loadWeek(day);
    if (week !== old) { resetManual(); setMode(mode); }
  }, "global-error");
}
function choice(row, value, text, type) {
  const label = elem("label", undefined, "choice"), input = elem("input");
  input.type = type; input.name = `row-${row.row}`; input.dataset.row = String(row.row); input.dataset.option = String(value);
  input.checked = choices.get(row.row) === value || (value === -1 && !choices.has(row.row));
  input.addEventListener("change", () => {
    if (!input.checked || value < 0) choices.delete(row.row); else choices.set(row.row, value);
    updateChoices();
  });
  label.append(input, document.createTextNode(text)); return label;
}
function chosenSlot(row, value) { return value === 0 ? row : row.options[value - 1]; }
function overlaps(a, b) { return Date.parse(a.start) < Date.parse(b.end) && Date.parse(b.start) < Date.parse(a.end); }
function updateChoices() {
  const selected = review.rows.filter(row => choices.has(row.row)).map(row => [row.row, chosenSlot(row, choices.get(row.row))]);
  for (const input of $("rows").querySelectorAll("input")) {
    const number = Number(input.dataset.row), option = Number(input.dataset.option);
    const row = review.rows[number - 1];
    const blocked = option >= 0 && selected.some(([other, slot]) => other !== number && overlaps(chosenSlot(row, option), slot));
    input.disabled = blocked;
    input.parentElement.title = blocked ? "Overlaps another time selected in this review." : "";
  }
  const count = choices.size;
  $("apply").disabled = count === 0;
  $("apply").textContent = review.rows.some(r => r.original) ? "Confirm move" : count ? `Add ${count} event${count === 1 ? "" : "s"} to calendar` : "Add to calendar";
}
// Source pixels stay in the browser while edits go through the normal write gate.
function eventCount(n) { return n + " event" + (n === 1 ? "" : "s"); }
function noteList(target, values) {
  target.replaceChildren();
  if (!values.length) return;
  const details = elem("details", undefined, "reader-notes"), list = elem("ul");
  details.append(elem("summary", "Reader notes (" + values.length + ")"), list);
  values.forEach(v => list.append(elem("li", v)));
  target.append(details);
  if (values.some(v => v.includes("missing events"))) details.open = true;
}
async function focusWeek(monday) {
  if (!monday || monday === week) return;
  try {
    await loadWeek(monday);
    field("date").value = week;
    message("week-change", "Showing the week of " + dateFormatter.format(dateOf(week)) + " from the timetable.");
  } catch (error) { message("global-error", "Check the displayed week. " + error.message); }
}
function includedCount() {
  const rows = reading.drafts;
  const count = rows.filter(d => d.include).length;
  $("included-count").textContent = count + " of " + rows.length + " selected";
  $("check-rows").disabled = count === 0;
}
function draftCard(d, i) {
  const card = elem("article", undefined, "draft");
  const line = elem("div", undefined, "draft-heading"), stamp = elem("p", "", "stamp");
  const include = elem("input"), name = elem("label", "", "draft-name");
  include.type = "checkbox"; include.checked = d.include;
  name.htmlFor = include.id = "include-" + i;
  include.onchange = () => { d.include = include.checked; includedCount(); refresh(); };
  const fields = elem("div", undefined, "draft-fields");
  fields.id = "fields-" + i;
  const edit = button("Edit", "text-btn small", () => toggle(fields.hidden));
  edit.setAttribute("aria-controls", fields.id);
  function toggle(open) {
    fields.hidden = !open; edit.setAttribute("aria-expanded", String(open));
    edit.textContent = open ? "Done" : "Edit";
    edit.setAttribute("aria-label", (open ? "Finish editing " : "Edit ") + (d.title || "event " + (i+1)));
  }
  const concern = elem("p", d.issue, "detail");
  const refresh = () => {
    if (d.issue) {
      concern.textContent = (d.include ? "Original reader note · " : "") + d.issue;
      concern.className = d.include ? "muted" : "detail";
    }
    name.textContent = d.title.trim() || "Untitled event";
    const day = d.date && !isNaN(dateOf(d.date)) ? dateFormatter.format(dateOf(d.date)) : "Date needed";
    stamp.textContent = day + " · " + (d.start || "—") + "–" + (d.end || "—") + (d.location ? " · " + d.location : "");
  };
  line.append(include, name, edit); card.append(line, stamp);
  if (d.issue) card.append(concern);
  const addField = (parent, key, label, type) => {
    const wrap = elem("label", label), input = elem("input");
    input.type = type; input.value = d[key] || ""; input.dataset.field = key;
    if (key !== "location") input.required = true;
    if (type === "text") input.maxLength = key === "title" ? 512 : 1024;
    input.addEventListener("input", () => { d[key] = input.value; refresh(); });
    wrap.append(input); parent.append(wrap);
  };
  const times = elem("div", undefined, "form-grid");
  addField(fields, "title", "Event title", "text");
  addField(times, "date", "Date", "date"); addField(times, "start", "Start", "time"); addField(times, "end", "End", "time");
  fields.append(times); addField(fields, "location", "Location (optional)", "text");
  if (d.evidence) fields.append(elem("p", d.evidence, "muted"));
  if (d.note) fields.append(elem("p", d.note, "muted"));
  card.append(fields); toggle(Boolean(!d.date || !d.title || !d.start || !d.end)); refresh();
  return card;
}
function showDrafts() {
  showPanel("checker"); review = null; choices.clear();
  const rows = reading.drafts;
  const intro = reading.found ? eventCount(reading.found) + " detected. " : "No events detected. Try a clearer image or enter the missing events here. ";
  const grid = rows.some(d => d.estimated) ? "Times read from grid lines are estimates. " : "";
  $("check-help").textContent = intro + grid + "Verify the dates and times, and untick classes you do not attend.";
  message("check-issues", rows.some(d => d.issue) ? "Rows with unresolved details start unticked. Correct or verify them, then tick each one you want to include." : "");
  noteList($("page-notes"), reading.notes);
  $("drafts").replaceChildren(...rows.map(draftCard));
  $("view-image").hidden = !imageURL;
  includedCount(); $("checker-title").scrollIntoView({block:"nearest"});
}
$("add-missing").onclick = () => {
  const newRow = {title:"", date:week, start:"", end:"", location:"", include:true, evidence:"Added by hand"};
  reading.drafts.push(newRow);
  const card = draftCard(newRow, reading.drafts.length - 1);
  $("drafts").append(card); includedCount();
  card.scrollIntoView({block:"center"}); card.querySelector("[data-field='title']").focus();
};
$("edit-drafts").onclick = showDrafts;
$("to-entry").onclick = () => setMode("upload");
$("check-rows").onclick = () => {
  const rows = [];
  for (const [i, d] of reading.drafts.entries()) {
    if (!d.include) continue;
    const fields = $("fields-" + i), missing = fields.querySelector("input:invalid");
    if (missing) {
      if (fields.hidden) fields.parentElement.querySelector("button").click();
      missing.scrollIntoView({block:"center"}); missing.reportValidity(); return;
    }
    const {title, date, start, end, location, evidence} = d;
    rows.push({title, date, start, end, location, evidence});
  }
  runTask("Checking selected events against the calendar…", async () => {
    const data = await api("/api/check-rows", {rows});
    const omitted = reading.drafts.length - rows.length;
    data.trace.unshift("Timetable reader · " + eventCount(reading.found) + " detected");
    await focusWeek(data.week); showReview(data);
    if (omitted) $("review-count").textContent += " · " + omitted + " excluded in editor";
  });
};
$("enlarge").onclick = $("view-image").onclick = () => {
  $("full-image").classList.remove("zoomed"); $("zoom").textContent = "Zoom in";
  $("image-dialog").showModal();
};
$("zoom").onclick = () => { $("zoom").textContent = $("full-image").classList.toggle("zoomed") ? "Zoom out" : "Zoom in"; };
$("close-image").onclick = () => $("image-dialog").close();

function showReview(data) {
  review = data; choices.clear(); showPanel("review");
  const clashes = data.rows.filter(r => r.status === "conflict").length;
  $("review-count").textContent = `${data.rows.length} event${data.rows.length === 1 ? "" : "s"} reviewed · ${clashes} conflict${clashes === 1 ? "" : "s"}`;
  const notes = $("notes"), rows = $("rows"); notes.replaceChildren(); rows.replaceChildren();
  $("edit-drafts").hidden = !(mode === "upload" && reading);
  noteList(notes, data.notes);
  for (const row of data.rows) {
    if (row.status === "ready") choices.set(row.row, 0);
    const box = elem("article", undefined, `review-row ${row.status}`), head = elem("div", undefined, "row-head");
    const statuses = {ready:"Available", conflict:"Conflict", duplicate:"Already included", stale:"Changed", unchanged:"Already at this time"};
    head.append(elem("h3", row.title), elem("span", statuses[row.status] || row.status, "status " + (row.status === "ready" ? "" : row.status === "conflict" ? "conflict" : "neutral")));
    box.append(head);
    if (row.original) box.append(elem("p", `From ${row.original}`, "muted"));
    box.append(elem("p", `${row.original ? "Requested " : ""}${row.when}${row.location ? " · " + row.location : ""}`, "detail"));
    if (row.status === "ready") box.append(choice(row, 0, row.original ? "Use this new time" : "Add at this time", "checkbox"));
    if (row.status === "conflict") {
      box.append(elem("p", "Conflicts with", "detail"));
      const blockers = elem("ul", undefined, "blockers detail");
      row.blockers.forEach(b => blockers.append(elem("li", `${b.title} · ${b.when}`))); box.append(blockers);
      if (row.options.length) {
        const options = elem("fieldset"); options.append(elem("legend", `Would you like to shift “${row.title}” to a free slot?`));
        options.append(choice(row, -1, row.original ? "Keep the original booking" : "Skip this event", "radio"));
        row.options.forEach((v, i) => options.append(choice(row, i + 1, v.when, "radio")));
        box.append(options);
      } else box.append(elem("p", "No slot fits between 08:00 and 22:00 on the requested date or the next six days. Choose another date or time.", "detail"));
    } else if (row.detail) box.append(elem("p", row.detail, "muted"));
    if (data.trace.length && row.evidence) {
      const source = elem("details"); source.append(elem("summary", "Timetable source"), elem("p", row.evidence)); box.append(source);
    }
    rows.append(box);
  }
  if (!data.rows.length) rows.append(elem("p", "No eligible events. Check the source or enter an event manually.", "empty"));
  $("activity").hidden = !data.trace.length; $("activity").open = false; $("trace").replaceChildren(...data.trace.map(t => elem("li", t)));
  updateChoices(); $("review-title").scrollIntoView({block:"nearest"});
}
function reviewInput() {
  return runTask(mode === "upload" ? "Reading timetable and checking the calendar…" : "Checking availability…", async () => {
    if (!week) throw new Error("Refresh the calendar and choose a reference week first.");
    if (mode === "upload") {
      if (!file && !useSample) throw new Error("Choose a timetable file.");
      const query = new URLSearchParams({week});
      if (useSample) query.set("sample", "1"); else query.set("name", file.name);
      const data = await api("/api/timetable?" + query, useSample ? "" : file, true);
      reading = {found:data.drafts.length, notes:data.notes, drafts:data.drafts.map(d => ({...d, include:!d.issue}))};
      reading.drafts.sort((a,b) => (a.date + a.start).localeCompare(b.date + b.start));
      await focusWeek(data.week);
      if (data.needsCheck) showDrafts(); else showReview(data);
    } else {
      const payload = Object.fromEntries(new FormData(form));
      if (!$("overnight").checked) delete payload.endDate;
      if (moving) { payload.eventId = moving.id; payload.version = moving.version; }
      showReview(await api("/api/manual", payload));
    }
  });
}
function showResults(data) {
  showPanel("outcome"); const list = $("receipts"); list.replaceChildren();
  const success = new Set(["created", "moved", "verified"]);
  const saved = data.receipts.filter(r => success.has(r.status)).length;
  $("outcome-title").textContent = saved === data.receipts.length ? `${saved} event${saved === 1 ? "" : "s"} saved` : "Calendar results";
  for (const r of data.receipts) {
    const box = elem("article", undefined, "receipt"), head = elem("div", undefined, "row-head");
    head.append(elem("strong", r.title), elem("span", r.status, success.has(r.status) ? "status" : "status warn"));
    box.append(head, elem("p", r.detail, "detail"));
    if (r.link && /^https:\/\//i.test(r.link)) {
      const a = elem("a", "Open in Google Calendar"); a.href = r.link; a.target = "_blank"; a.rel = "noopener noreferrer";
      const linkLine = elem("p"); linkLine.append(a); box.append(linkLine);
    }
    if (success.has(r.status) && (r.day < week || r.day > dayAfter(week, 6))) box.append(button("View event week", "text-btn", () => changeWeek(r.day)));
    list.append(box);
  }
  const skipped = review.rows.length - data.receipts.length;
  if (skipped) list.append(elem("p", `${skipped} unselected event${skipped === 1 ? "" : "s"} skipped.`, "progress"));
  $("recheck").hidden = mode !== "upload" && saved === data.receipts.length;
  $("outcome-title").scrollIntoView({block:"nearest"});
}
$("apply").addEventListener("click", () => runTask("Saving your selection…", async () => {
  const selected = [...choices].sort((a,b) => a[0] - b[0]);
  showResults(await api("/api/apply", {review:review.review, choices:selected}));
  try { await loadWeek(week); } catch (e) { message("global-error", `Calendar results are shown. Week refresh failed. ${e.message}`); }
}));
$("tab-upload").onclick = () => { if (moving) resetManual(); setMode("upload"); };
$("tab-manual").onclick = () => setMode("manual");
$("cancel-move").onclick = () => { resetManual(); setMode("manual"); };
$("previous").onclick = () => week && changeWeek(dayAfter(week,-7));
$("next").onclick = () => week && changeWeek(dayAfter(week,7));
$("week").onchange = e => changeWeek(e.target.value);
$("refresh").onclick = () => runTask("Reading calendar…", () => loadWeek(week), "global-error");
$("browse").onclick = () => $("file").click();
$("file").onchange = e => { if (e.target.files[0]) chooseFile(e.target.files[0]); };
$("sample").onclick = () => { chooseFile(null,true); reviewInput(); };
for (const name of ["dragenter", "dragover", "dragleave", "drop"]) {
  $("dropzone").addEventListener(name, e => {
    e.preventDefault(); $("dropzone").classList.toggle("dragging", name === "dragenter" || name === "dragover");
    if (name === "drop" && !busy) {
      if (e.dataTransfer.files.length === 1) chooseFile(e.dataTransfer.files[0]);
      else message("local-error", "Drop one timetable at a time.");
    }
  });
}
// Keep a misplaced file drop from navigating away from an active review.
for (const name of ["dragover", "drop"]) window.addEventListener(name, e => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); });
$("overnight").onchange = () => {
  $("end-day-field").hidden = !$("overnight").checked; field("endDate").required = $("overnight").checked;
  if ($("overnight").checked && !field("endDate").value && field("date").value) field("endDate").value = dayAfter(field("date").value, 1);
};
for (const el of [form, $("upload-form")]) el.onsubmit = e => { e.preventDefault(); reviewInput(); };
$("back").onclick = () => setMode(mode);
$("discard").onclick = () => { resetManual(); chooseFile(null); $("file").value = ""; setMode(mode); };
$("another").onclick = () => { resetManual(); chooseFile(null); $("file").value = ""; setMode("manual"); };
$("recheck").onclick = () => {
  if (mode === "upload" && reading) showDrafts();
  else { setMode(mode); reviewInput(); }
};
// Changing scope always obtains a new preview. A delayed response must never
// enable confirmation for a different week or scope.
let deletionKey = "", previewGeneration = 0, removing = false;
function removalList(rows) {
  const list = $("fresh-list"); list.replaceChildren(); list.scrollTop = 0;
  for (const e of rows) {
    const item = elem("article");
    item.append(elem("strong", e.title), elem("p", e.when + (e.legacy ? " · Earlier import" : ""), "muted"));
    if (e.status) item.append(elem("p", e.status + (e.detail ? " · " + e.detail : ""), "detail warning"));
    list.append(item);
  }
}
async function previewRemoval() {
  const generation = ++previewGeneration;
  deletionKey = ""; $("fresh-delete").disabled = true; $("fresh-delete").textContent = "Delete events";
  $("fresh-warning").hidden = true;
  message("fresh-error"); removalList([]);
  message("fresh-status", "Looking for StudentAgenda events…");
  const scope = $("fresh-scope").querySelector("input:checked").value;
  try {
    const data = await api("/api/fresh-preview", {week, scope});
    if (generation !== previewGeneration) return;
    const n = data.entries.length;
    $("fresh-calendar").textContent = data.calendar + " · " + $("zone").textContent;
    message("fresh-status", n ? eventCount(n) + " to remove" : "No matching StudentAgenda events.");
    removalList(data.entries); deletionKey = data.preview;
    $("fresh-delete").disabled = !deletionKey || !n;
    $("fresh-delete").textContent = n ? "Delete " + eventCount(n) : "Delete events";
    $("fresh-warning").hidden = !n;
  } catch (error) {
    if (generation === previewGeneration) { message("fresh-status"); message("fresh-error", error.message); }
  }
}
$("fresh-start").onclick = () => {
  $("fresh-dialog").showModal(); $("fresh-cancel").textContent = "Cancel";
  $("fresh-calendar").textContent = $("calendar-name").textContent;
  for (const id of ["fresh-summary","fresh-delete","fresh-legacy"]) $(id).hidden = false;
  $("scope-week").textContent = "This week · " + $("week-range").textContent;
  $("fresh-scope").querySelector("[value=week]").checked = true;
  previewRemoval();
};
$("fresh-scope").onchange = previewRemoval;
$("fresh-cancel").onclick = () => $("fresh-dialog").close();
$("fresh-dialog").addEventListener("cancel", e => { if (removing) e.preventDefault(); });
$("fresh-dialog").addEventListener("close", () => { deletionKey = ""; previewGeneration++; });
$("fresh-delete").onclick = async () => {
  if (!deletionKey || removing) return;
  removing = true;
  const preview = deletionKey; deletionKey = "";
  $("fresh-scope").disabled = $("fresh-delete").disabled = $("fresh-cancel").disabled = true;
  message("fresh-status", "Removing the listed events…");
  try {
    const {results} = await api("/api/fresh-confirm", {preview, confirm:true});
    const kept = results.filter(r => r.status !== "deleted");
    message("fresh-status", eventCount(results.length - kept.length) + " deleted." +
      (kept.length ? " Check the outcomes below before trying again." : ""));
    removalList(kept);
    for (const id of ["fresh-summary","fresh-legacy","fresh-warning","fresh-delete"]) $(id).hidden = true;
    $("fresh-cancel").textContent = "Done";
    if ($("checker").hidden && (review || moving)) { resetManual(); setMode(mode); }
  } catch (error) {
    message("fresh-status", "Could not confirm the result.");
    message("fresh-error", error.message + " Check the calendar before trying again.");
  } finally {
    try { await loadWeek(week); }
    catch (error) { message("global-error", "Week refresh failed. " + error.message); }
    removing = false; $("fresh-scope").disabled = $("fresh-cancel").disabled = false;
    $("fresh-cancel").focus();
  }
};

runTask("Reading calendar…", () => loadWeek(), "global-error");
