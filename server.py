from __future__ import annotations

import calendar
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

import config
import db

from worker import (
    delete_document as delete_document_task,
    generate_questions as generate_questions_task,
    ingest_document as ingest_document_task,
)

app = FastAPI(title="DocQA v1", version="1.0")

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DocQA</title>
<style>

*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg:#f5f7f8;          --card:#ffffff;        --card-2:#eef2f4;
  --border:#dde3e7;      --border-2:#c9d0d5;
  --text:#0f1419;        --text-2:#4a535a;      --text-3:#6b7580;
  --accent:#0f766e;      --accent-2:#0d9488;     --accent-soft:#d1faf1;
  --accent-text:#ffffff;
  --success:#15803d;     --success-bg:#dcfce7;
  --warning:#b45309;     --warning-bg:#fef3c7;
  --danger:#b91c1c;      --danger-bg:#fee2e2;
  --info:#1d4ed8;        --info-bg:#dbeafe;
  --shadow:0 1px 2px rgba(15,20,25,.05),0 1px 3px rgba(15,20,25,.06);
  --shadow-lg:0 4px 12px rgba(15,20,25,.08);
  --radius:8px;
}
@media(prefers-color-scheme:dark){
  :root{
    --bg:#0f1419;        --card:#1a2027;        --card-2:#242b32;
    --border:#2d353d;    --border-2:#3d454d;
    --text:#e8ecf0;      --text-2:#a8b3bd;      --text-3:#7a8690;
    --accent:#2dd4bf;    --accent-2:#5eead4;     --accent-soft:#0f4f48;
    --accent-text:#0f1419;
    --success:#4ade80;   --success-bg:#14532d;
    --warning:#fbbf24;   --warning-bg:#78350f;
    --danger:#f87171;    --danger-bg:#7f1d1d;
    --info:#60a5fa;      --info-bg:#1e3a8a;
    --shadow:0 1px 2px rgba(0,0,0,.3),0 1px 3px rgba(0,0,0,.2);
    --shadow-lg:0 4px 12px rgba(0,0,0,.4);
  }
}
html,body{height:100%}
body{
  font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;
  font-size:14px; line-height:1.6;
  background:var(--bg); color:var(--text);
  -webkit-font-smoothing:antialiased;
}
button,input,select,textarea{font:inherit;color:var(--text)}
::placeholder{color:var(--text-3);opacity:1}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
small,.muted{color:var(--text-2)}

.app{display:flex;height:100vh;overflow:hidden}

.sidebar{
  width:310px;flex-shrink:0;display:flex;flex-direction:column;
  background:var(--card);
  border-inline-end:1px solid var(--border);
}
.sb-header{
  padding:14px 16px 10px;border-bottom:1px solid var(--border);
}
.sb-brand{
  font-size:19px;font-weight:700;color:var(--text);
  letter-spacing:-.3px;margin-bottom:6px;
}
.sb-brand span{color:var(--accent)}
.sb-status{
  display:flex;gap:8px;font-size:11px;color:var(--text-2);
  flex-wrap:wrap;
}
.status-pill{
  display:inline-flex;align-items:center;gap:5px;
  padding:2px 8px;background:var(--card-2);border-radius:20px;
  border:1px solid var(--border);
}
.dot{
  width:7px;height:7px;border-radius:50%;display:inline-block;
  background:var(--text-3);flex-shrink:0;
}
.dot.ok{background:#10b981}
.dot.warn{background:var(--warning)}
.dot.err{background:var(--danger)}

.sb-toolbar{
  padding:10px 12px;border-bottom:1px solid var(--border);
  display:flex;gap:8px;
}
.sb-tree{
  flex:1;overflow-y:auto;padding:8px 6px;
  scrollbar-width:thin;
}
.sb-tree::-webkit-scrollbar{width:6px}
.sb-tree::-webkit-scrollbar-thumb{background:var(--border-2);border-radius:3px}

.sb-footer{
  padding:10px 16px;border-top:1px solid var(--border);
  font-size:11px;color:var(--text-3);
}

.tree-node{margin-bottom:2px}
.tree-row{
  display:flex;align-items:center;gap:6px;
  padding:7px 8px;border-radius:6px;cursor:pointer;
  user-select:none;transition:background .12s;
}
.tree-row:hover{background:var(--card-2)}
.tree-row.selected{background:var(--accent-soft)}
.tree-row.selected .tree-label{color:var(--text);font-weight:600}

.chevron{
  width:18px;height:18px;flex-shrink:0;
  display:inline-flex;align-items:center;justify-content:center;
  background:transparent;border:0;cursor:pointer;
  color:var(--text-3);font-size:10px;
  transition:transform .15s;border-radius:4px;
}
.chevron:hover{background:var(--border)}
.chevron.open{transform:rotate(90deg)}

.tree-icon{flex-shrink:0;font-size:14px;line-height:1}
.tree-label{
  flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap;font-size:13px;color:var(--text);
}
.tree-badge{
  flex-shrink:0;font-size:10px;padding:1px 6px;border-radius:10px;
  font-weight:600;line-height:1.5;
}
.badge-ready{background:var(--success-bg);color:var(--success)}
.badge-processing{background:var(--info-bg);color:var(--info)}
.badge-failed{background:var(--danger-bg);color:var(--danger)}
.badge-uploaded,.badge-deleting,.badge-queued{background:var(--card-2);color:var(--text-2)}
.badge-running{background:var(--info-bg);color:var(--info)}
.badge-done{background:var(--success-bg);color:var(--success)}
.badge-cancelled{background:var(--card-2);color:var(--text-2)}

.tree-action{
  width:20px;height:20px;flex-shrink:0;
  background:transparent;border:0;cursor:pointer;
  color:var(--text-3);border-radius:4px;
  display:none;align-items:center;justify-content:center;
  font-size:14px;line-height:1;
}
.tree-row:hover .tree-action{display:inline-flex}
.tree-action:hover{background:var(--danger-bg);color:var(--danger)}

.tree-children{margin-inline-start:22px}
.tree-empty,.tree-empty-run{
  padding:6px 10px 6px 32px;font-size:12px;color:var(--text-3);
  font-style:italic;
}
.tree-run .tree-row{padding:5px 8px}
.tree-run .tree-icon{font-size:12px}

.empty-tree{
  padding:40px 20px;text-align:center;color:var(--text-2);
}
.empty-tree .icon{font-size:32px;margin-bottom:8px;opacity:.6}
.empty-tree .title{font-weight:600;margin-bottom:4px;color:var(--text)}
.empty-tree .hint{font-size:12px;color:var(--text-3)}

.main{flex:1;overflow-y:auto;background:var(--bg)}
.main-inner{max-width:900px;margin:0 auto;padding:28px 32px 60px}

.page-empty{
  display:flex;flex-direction:column;align-items:center;justify-content:center;
  height:100vh;text-align:center;padding:40px;
}
.page-empty .big-icon{font-size:56px;margin-bottom:16px;opacity:.5}
.page-empty h1{font-size:22px;font-weight:700;margin-bottom:8px;color:var(--text)}
.page-empty p{color:var(--text-2);margin-bottom:24px;max-width:400px}

.page-header{
  display:flex;align-items:flex-start;justify-content:space-between;
  gap:16px;margin-bottom:20px;padding-bottom:18px;
  border-bottom:1px solid var(--border);
}
.page-header .title-block{flex:1;min-width:0}
.page-header h1{
  font-size:22px;font-weight:700;color:var(--text);
  word-break:break-word;line-height:1.3;margin-bottom:4px;
}
.page-header .subtitle{font-size:13px;color:var(--text-2)}
.page-header .actions{display:flex;gap:8px;flex-shrink:0;flex-wrap:wrap}

.meta-grid{
  display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
  gap:10px;margin-bottom:24px;
}
.meta-card{
  background:var(--card);border:1px solid var(--border);
  border-radius:var(--radius);padding:10px 12px;
}
.meta-card .label{
  font-size:11px;color:var(--text-2);
  text-transform:uppercase;letter-spacing:.5px;margin-bottom:2px;
}
.meta-card .value{
  font-size:15px;font-weight:600;color:var(--text);
}

.card{
  background:var(--card);border:1px solid var(--border);
  border-radius:var(--radius);padding:20px;
  box-shadow:var(--shadow);margin-bottom:16px;
}
.card-title{
  font-size:15px;font-weight:700;color:var(--text);
  margin-bottom:14px;display:flex;align-items:center;gap:8px;
}
.card-title::before{
  content:'';display:inline-block;width:3px;height:16px;
  background:var(--accent);border-radius:2px;
}
.field{margin-bottom:14px}
.field label{
  display:block;font-size:13px;font-weight:600;
  color:var(--text-2);margin-bottom:6px;
}
.field textarea,.field input[type=text],.field input[type=number],.field select{
  width:100%;padding:9px 12px;
  background:var(--card-2);color:var(--text);
  border:1px solid var(--border);border-radius:6px;
  transition:border-color .12s,background .12s;
}
.field textarea:focus,.field input:focus,.field select:focus{
  outline:none;border-color:var(--accent);background:var(--card);
}
.field textarea{resize:vertical;min-height:90px;font-family:inherit}
.field .help{font-size:12px;color:var(--text-3);margin-top:4px}

.checkbox-row{
  display:flex;flex-wrap:wrap;gap:8px;margin-top:4px;
}
.checkbox-chip{
  display:inline-flex;align-items:center;gap:6px;
  padding:6px 12px;background:var(--card-2);
  border:1px solid var(--border);border-radius:20px;
  cursor:pointer;font-size:13px;color:var(--text);
  transition:all .12s;user-select:none;
}
.checkbox-chip:hover{border-color:var(--border-2)}
.checkbox-chip input{accent-color:var(--accent);cursor:pointer}
.checkbox-chip:has(input:checked){
  background:var(--accent-soft);border-color:var(--accent);
  color:var(--text);font-weight:600;
}

.inline-row{
  display:flex;align-items:center;gap:10px;flex-wrap:wrap;
}
.inline-row .divider{color:var(--text-3)}

.btn{
  display:inline-flex;align-items:center;justify-content:center;
  gap:6px;padding:8px 16px;
  border:1px solid transparent;border-radius:6px;
  font-size:13px;font-weight:600;cursor:pointer;
  transition:all .12s;white-space:nowrap;
  background:var(--card-2);color:var(--text);border-color:var(--border);
}
.btn:hover{background:var(--border);border-color:var(--border-2)}
.btn:disabled{opacity:.5;cursor:not-allowed}
.btn-primary{
  background:var(--accent);color:var(--accent-text);
  border-color:var(--accent);
}
.btn-primary:hover{
  background:var(--accent-2);border-color:var(--accent-2);
}
.btn-danger{
  background:transparent;color:var(--danger);
  border-color:var(--border);
}
.btn-danger:hover{background:var(--danger-bg);border-color:var(--danger)}
.btn-sm{padding:5px 10px;font-size:12px}
.btn-block{width:100%}
.btn-ghost{
  background:transparent;border-color:transparent;
  color:var(--text-2);padding:6px 10px;
}
.btn-ghost:hover{background:var(--card-2);color:var(--text)}

.progress-wrap{margin:14px 0}
.progress-head{
  display:flex;justify-content:space-between;align-items:center;
  font-size:12px;color:var(--text-2);margin-bottom:6px;
}
.progress-head .stage{font-weight:600;color:var(--text)}
.progress{
  height:8px;background:var(--card-2);
  border-radius:4px;overflow:hidden;
  border:1px solid var(--border);
}
.progress > div{
  height:100%;background:var(--accent);
  transition:width .35s ease;border-radius:3px;
}

.topic-group{margin-bottom:28px}
.topic-heading{
  font-size:15px;font-weight:700;color:var(--text);
  margin-bottom:12px;display:flex;align-items:center;gap:8px;
}
.topic-count{
  display:inline-block;padding:1px 8px;
  background:var(--accent-soft);color:var(--accent);
  border-radius:10px;font-size:11px;font-weight:600;
}
.question-card{
  background:var(--card);border:1px solid var(--border);
  border-radius:var(--radius);padding:14px 16px;
  margin-bottom:10px;box-shadow:var(--shadow);
}
.question-card.ungrounded{
  border-inline-start:3px solid var(--warning);
}
.q-head{
  display:flex;align-items:center;gap:8px;
  margin-bottom:8px;flex-wrap:wrap;
}
.q-num{
  font-weight:700;color:var(--accent);font-size:13px;
}
.q-type{
  padding:1px 8px;background:var(--card-2);
  color:var(--text-2);border-radius:10px;font-size:11px;font-weight:600;
}
.q-warn{
  padding:1px 8px;background:var(--warning-bg);
  color:var(--warning);border-radius:10px;font-size:11px;font-weight:600;
}
.q-text{
  font-size:14px;color:var(--text);margin-bottom:10px;line-height:1.65;
}
.q-options{list-style:none;margin:8px 0}
.q-options li{
  padding:6px 10px;margin:4px 0;border-radius:5px;
  color:var(--text);font-size:13px;
  display:flex;gap:8px;align-items:flex-start;
}
.q-options li .letter{
  font-weight:700;color:var(--text-2);flex-shrink:0;
}
.q-options li.correct{
  background:var(--success-bg);color:var(--success);
  font-weight:600;
}
.q-options li.correct .letter{color:var(--success)}
.q-answer{
  padding:8px 12px;background:var(--card-2);
  border-radius:6px;font-size:13px;
  color:var(--text);margin-top:8px;
}
.q-answer b{color:var(--accent)}
.q-evidence{
  margin-top:10px;padding:8px 12px;
  background:var(--card-2);border-radius:6px;
  font-size:12px;color:var(--text-2);font-style:italic;
  border-inline-start:2px solid var(--accent);
}
.q-evidence b{
  font-style:normal;color:var(--text);margin-inline-end:4px;
}
.empty-questions{
  padding:40px;text-align:center;color:var(--text-2);
}
.empty-questions .spinner{
  display:inline-block;width:24px;height:24px;
  border:2px solid var(--border);border-top-color:var(--accent);
  border-radius:50%;animation:spin 1s linear infinite;
  margin-bottom:12px;
}
@keyframes spin{to{transform:rotate(360deg)}}

#toast-container{
  position:fixed;bottom:20px;left:20px;z-index:1000;
  display:flex;flex-direction:column;gap:8px;
}
.toast{
  padding:10px 16px;border-radius:8px;
  background:var(--card);border:1px solid var(--border);
  box-shadow:var(--shadow-lg);
  font-size:13px;color:var(--text);
  max-width:340px;opacity:0;transform:translateY(10px);
  transition:all .3s;
}
.toast.show{opacity:1;transform:translateY(0)}
.toast-success{border-inline-start:3px solid var(--success)}
.toast-error{border-inline-start:3px solid var(--danger)}
.toast-info{border-inline-start:3px solid var(--info)}

@media(max-width:768px){
  .app{flex-direction:column}
  .sidebar{
    width:100%;height:auto;max-height:40vh;
    border-inline-end:0;border-bottom:1px solid var(--border);
  }
  .main-inner{padding:20px 16px}
  .page-header{flex-direction:column}
}
</style>
</head>
<body>

<div class="app">
  <aside class="sidebar">
    <div class="sb-header">
      <div class="sb-brand">Doc<span>QA</span></div>
      <div class="sb-status">
        <span class="status-pill">
          <span id="api-dot" class="dot warn"></span> API
        </span>
        <span class="status-pill">
          <span id="worker-dot" class="dot warn"></span>
          <span id="worker-state">...</span>
        </span>
      </div>
    </div>
    <div class="sb-toolbar">
      <button class="btn btn-primary btn-sm btn-block"
              onclick="document.getElementById('file-input').click()">
        + New file
      </button>
      <input type="file" id="file-input" hidden
             accept=".pdf,.docx,.txt,.md" onchange="onFilePicked()">
    </div>
    <div class="sb-tree" id="tree"></div>
    <div class="sb-footer" id="sb-footer">
      <span id="docs-count">0</span> files · <span id="runs-count">0</span> quizzes
    </div>
  </aside>

  <main class="main">
    <div class="main-inner" id="main-content"></div>
  </main>
</div>

<div id="toast-container"></div>

<script>

let docsCache = [];
let runsCache = {};
let questionsCache = {};
let expandedDocs = new Set();
let selectedDocId = null;
let selectedRunId = null;
let activeJob = { id: null, kind: null, docId: null, runId: null, data: null };

const TYPE_LABELS = {
  mcq: 'Multiple choice',
  true_false: 'True/False',
  short_answer: 'Short answer',
  essay: 'Essay',
  fill_blank: 'Fill in the blank',
};

const DOC_ICONS = {'.pdf':'📕','.docx':'📘','.txt':'📄','.md':'📝'};

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(res.status + ': ' + txt);
  }
  if (res.status === 204) return null;
  return await res.json();
}

function escapeHtml(s) {
  if (s == null) return '';
  return String(s).replace(/[&<>"']/g, c =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
}

function showToast(msg, type = 'info') {
  const el = document.createElement('div');
  el.className = 'toast toast-' + type;
  el.textContent = msg;
  document.getElementById('toast-container').appendChild(el);
  requestAnimationFrame(() => el.classList.add('show'));
  setTimeout(() => {
    el.classList.remove('show');
    setTimeout(() => el.remove(), 350);
  }, 3200);
}

function getStatusLabel(status) {
  return {
    uploaded: 'Waiting', processing: 'Processing', ready: 'Ready',
    failed: 'Failed', deleting: 'Deleting',
    queued: 'Queued', running: 'Running', done: 'Done', cancelled: 'Cancelled',
  }[status] || status;
}

async function loadDocs() {
  try {
    docsCache = await api('GET', '/api/documents');
    updateFooterCounts();
    renderTree();
  } catch (e) { console.error(e); }
}

async function loadRuns(docId) {
  try {
    runsCache[docId] = await api('GET', `/api/runs?document_id=${docId}`);
    updateFooterCounts();
    renderTree();
  } catch (e) { console.error(e); }
}

async function loadQuestions(runId, silent = false) {
  try {
    questionsCache[runId] = await api('GET', `/api/runs/${runId}/questions`);
    if (selectedRunId === runId) {
      if (silent) {
        updateQuestionsList(runId);
      } else {
        renderMain();
      }
    }
  } catch (e) { console.error(e); }
}

function updateFooterCounts() {
  document.getElementById('docs-count').textContent = docsCache.length;
  let total = 0;
  for (const id in runsCache) total += runsCache[id].length;
  document.getElementById('runs-count').textContent = total;
}

function renderTree() {
  const el = document.getElementById('tree');
  if (!docsCache.length) {
    el.innerHTML = `
      <div class="empty-tree">
        <div class="icon">📁</div>
        <div class="title">No files</div>
        <div class="hint">Upload a file to get started</div>
      </div>`;
    return;
  }
  el.innerHTML = docsCache.map(renderDocNode).join('');
}

function renderDocNode(doc) {
  const expanded = expandedDocs.has(doc.id);
  const selected = selectedDocId === doc.id && !selectedRunId;
  const runs = runsCache[doc.id];
  const icon = DOC_ICONS[doc.ext] || '📄';
  const isProcessing = doc.status === 'processing' || doc.status === 'uploaded';

  let html = `
    <div class="tree-node">
      <div class="tree-row ${selected ? 'selected' : ''}"
           onclick="selectDoc('${doc.id}')">
        <button class="chevron ${expanded ? 'open' : ''}"
                onclick="event.stopPropagation();toggleDoc('${doc.id}')">▸</button>
        <span class="tree-icon">${isProcessing ? '⏳' : icon}</span>
        <span class="tree-label" title="${escapeHtml(doc.filename)}">${escapeHtml(doc.filename)}</span>
        <span class="tree-badge badge-${doc.status}">${getStatusLabel(doc.status)}</span>
        <button class="tree-action"
                onclick="event.stopPropagation();deleteDoc('${doc.id}')"
                title="Delete">×</button>
      </div>`;

  if (expanded) {
    if (runs === undefined) {
      html += `<div class="tree-children"><div class="tree-empty-run">...</div></div>`;
    } else if (runs.length === 0) {
      html += `<div class="tree-children">
        <div class="tree-empty-run">No quizzes yet</div>
      </div>`;
    } else {
      html += `<div class="tree-children">${runs.map(r => renderRunNode(r)).join('')}</div>`;
    }
  }
  html += `</div>`;
  return html;
}

function renderRunNode(run) {
  const selected = selectedRunId === run.id;
  let topics = [];
  try { topics = JSON.parse(run.topics); } catch (e) {}
  const label = topics.slice(0, 2).join(' · ') +
                (topics.length > 2 ? ' +' + (topics.length - 2) : '');
  const done = run.status === 'done' || run.status === 'failed' || run.status === 'cancelled';
  const badge = done
    ? `${run.done}/${run.total_planned}`
    : `${run.status === 'queued' ? '⏳' : '●'}`;
  return `
    <div class="tree-node tree-run">
      <div class="tree-row ${selected ? 'selected' : ''}"
           onclick="event.stopPropagation();selectRun('${run.id}')">
        <span class="chevron" style="visibility:hidden">▸</span>
        <span class="tree-icon">💬</span>
        <span class="tree-label" title="${escapeHtml(topics.join(', '))}">${escapeHtml(label || 'Quiz')}</span>
        <span class="tree-badge badge-${run.status}">${badge}</span>
        <button class="tree-action"
                onclick="event.stopPropagation();deleteRun('${run.id}','${run.document_id}')"
                title="Delete">×</button>
      </div>
    </div>`;
}

async function toggleDoc(docId) {
  if (expandedDocs.has(docId)) {
    expandedDocs.delete(docId);
    renderTree();
  } else {
    expandedDocs.add(docId);
    renderTree();
    if (!runsCache[docId]) await loadRuns(docId);
  }
}

async function selectDoc(docId) {
  selectedDocId = docId;
  selectedRunId = null;
  if (!expandedDocs.has(docId)) {
    expandedDocs.add(docId);
    if (!runsCache[docId]) await loadRuns(docId);
  }
  renderTree();
  renderMain();
}

async function selectRun(runId) {
  let docId = null;
  for (const id in runsCache) {
    if (runsCache[id].some(r => r.id === runId)) { docId = id; break; }
  }
  selectedDocId = docId;
  selectedRunId = runId;
  renderTree();
  renderMain();
  if (!questionsCache[runId]) await loadQuestions(runId);
}

async function deleteDoc(docId) {
  if (!confirm('Delete this file and all of its quizzes?')) return;
  try {
    await api('DELETE', `/api/documents/${docId}`);
    if (selectedDocId === docId) {
      selectedDocId = null;
      selectedRunId = null;
    }
    expandedDocs.delete(docId);
    delete runsCache[docId];
    const doc = docsCache.find(d => d.id === docId);
    if (doc) doc.status = 'deleting';
    renderTree();
    renderMain();
    await loadDocs();
    showToast('Deleting file...', 'info');
  } catch (e) {
    showToast('Delete failed: ' + e.message, 'error');
  }
}

async function deleteRun(runId, docId) {
  if (!confirm('Delete this quiz?')) return;
  try {
    await api('DELETE', `/api/runs/${runId}`);
    if (selectedRunId === runId) selectedRunId = null;
    delete questionsCache[runId];
    await loadRuns(docId);
    renderMain();
    showToast('Quiz deleted', 'success');
  } catch (e) {
    showToast('Delete failed: ' + e.message, 'error');
  }
}

function renderMain() {
  const el = document.getElementById('main-content');

  if (!selectedDocId) {
    el.innerHTML = docsCache.length ? renderNoSelection() : renderEmptyPage();
    return;
  }
  const doc = docsCache.find(d => d.id === selectedDocId);
  if (!doc) { el.innerHTML = renderNoSelection(); return; }

  if (selectedRunId) {
    const run = (runsCache[doc.id] || []).find(r => r.id === selectedRunId);
    if (!run) { el.innerHTML = renderNoSelection(); return; }
    el.innerHTML = renderRunView(doc, run);
  } else {
    el.innerHTML = renderDocView(doc);
  }
}

function renderEmptyPage() {
  return `
    <div class="page-empty">
      <div class="big-icon">📚</div>
      <h1>Start by uploading a file</h1>
      <p>Upload a PDF, DOCX, TXT or MD file. The text will be extracted, chunked and prepared for question generation.</p>
      <button class="btn btn-primary"
              onclick="document.getElementById('file-input').click()">
        Upload a file
      </button>
    </div>`;
}

function renderNoSelection() {
  return `
    <div class="page-empty">
      <div class="big-icon">👈</div>
      <h1>Select a file or a quiz</h1>
      <p>Pick one from the sidebar, or upload a new file.</p>
    </div>`;
}

function renderDocView(doc) {
  const parts = [];

  parts.push(`
    <div class="page-header">
      <div class="title-block">
        <h1>${escapeHtml(doc.filename)}</h1>
        <div class="subtitle">
          <span class="tree-badge badge-${doc.status}">${getStatusLabel(doc.status)}</span>
          &nbsp;·&nbsp;${escapeHtml(doc.ext)}
        </div>
      </div>
      <div class="actions">
        <button class="btn btn-danger btn-sm" onclick="deleteDoc('${doc.id}')">
          Delete file
        </button>
      </div>
    </div>`);

  if (activeJob.id && activeJob.kind === 'ingest' && activeJob.docId === doc.id) {
    const j = activeJob.data || {};
    const pct = j.progress || 0;
    const stage = j.stage || j.status || 'Processing';
    parts.push(`
      <div class="card">
        <div class="progress-wrap">
          <div class="progress-head">
            <span class="stage">${escapeHtml(stage)}</span>
            <span>${pct}%</span>
          </div>
          <div class="progress"><div style="width:${pct}%"></div></div>
        </div>
      </div>`);
  }

  if (doc.status === 'failed' && doc.error) {
    parts.push(`
      <div class="card" style="border-color:var(--danger)">
        <div style="color:var(--danger);font-weight:600;margin-bottom:6px">
          Processing failed
        </div>
        <div style="color:var(--text-2);font-size:13px">${escapeHtml(doc.error)}</div>
      </div>`);
  }

  if (doc.status === 'ready') {
    parts.push(`
      <div class="meta-grid">
        <div class="meta-card">
          <div class="label">Pages</div>
          <div class="value">${doc.pages || '—'}</div>
        </div>
        <div class="meta-card">
          <div class="label">Chunks</div>
          <div class="value">${doc.chunk_count || 0}</div>
        </div>
        <div class="meta-card">
          <div class="label">Language</div>
          <div class="value">${doc.language === 'ar' ? 'Arabic' : doc.language === 'en' ? 'English' : '-'}</div>
        </div>
        <div class="meta-card">
          <div class="label">Size</div>
          <div class="value">${Math.round((doc.size_bytes || 0) / 1024)} KB</div>
        </div>
      </div>`);
  }

  if (doc.status === 'ready') {
    parts.push(renderGenerateForm(doc));
  }

  return parts.join('');
}

function renderGenerateForm(doc) {
  return `
    <form class="card" onsubmit="generate(event)">
      <div class="card-title">Generate a new quiz</div>

      <div class="field">
        <label for="topics">Topics (one per line)</label>
        <textarea id="topics" placeholder="Example:&#10;Photosynthesis&#10;Cell cycle&#10;DNA" oninput="updateTotal()"></textarea>
        <div class="help">Each topic is used for a semantic search inside the file to generate questions</div>
      </div>

      <div class="field">
        <label>Question types</label>
        <div class="checkbox-row">
          <label class="checkbox-chip">
            <input type="checkbox" value="mcq" checked onchange="updateTotal()">
            Multiple choice
          </label>
          <label class="checkbox-chip">
            <input type="checkbox" value="true_false" checked onchange="updateTotal()">
            True/False
          </label>
          <label class="checkbox-chip">
            <input type="checkbox" value="short_answer" onchange="updateTotal()">
            Short answer
          </label>
          <label class="checkbox-chip">
            <input type="checkbox" value="essay" onchange="updateTotal()">
            Essay
          </label>
          <label class="checkbox-chip">
            <input type="checkbox" value="fill_blank" onchange="updateTotal()">
            Fill in the blank
          </label>
        </div>
      </div>

      <div class="field">
        <label for="per-combo">Questions per (topic x type)</label>
        <div class="inline-row">
          <input type="number" id="per-combo" value="3" min="1" max="10"
                 style="width:80px" oninput="updateTotal()">
          <span class="divider">=</span>
          <span style="font-weight:600">Total: <span id="total-q" style="color:var(--accent)">0</span> questions</span>
        </div>
      </div>

      <div class="field">
        <label for="language">Language</label>
        <select id="language" style="width:200px">
          <option value="auto">Auto (follow the file)</option>
          <option value="ar">Arabic</option>
          <option value="en">English</option>
        </select>
      </div>

      <button type="submit" class="btn btn-primary">Generate questions</button>
    </form>`;
}

function updateTotal() {
  const topics = document.getElementById('topics');
  if (!topics) return;
  const n = topics.value.split('\n').map(s => s.trim()).filter(Boolean).length;
  const types = document.querySelectorAll(
    '.checkbox-chip input[type=checkbox]:checked').length;
  const per = parseInt(document.getElementById('per-combo').value) || 0;
  const el = document.getElementById('total-q');
  if (el) el.textContent = n * types * per;
}

function renderRunView(doc, run) {
  const parts = [];
  let topics = [], types = [];
  try { topics = JSON.parse(run.topics); } catch (e) {}
  try { types = JSON.parse(run.types); } catch (e) {}

  const active = activeJob.id && activeJob.kind === 'generate' && activeJob.runId === run.id;
  const questions = questionsCache[run.id] || [];

  parts.push(`
    <div class="page-header">
      <div class="title-block">
        <h1>${escapeHtml(topics.join(' · ') || 'Quiz')}</h1>
        <div class="subtitle">
          File: ${escapeHtml(doc.filename)}
          &nbsp;·&nbsp;${escapeHtml(types.map(t => TYPE_LABELS[t] || t).join(', '))}
          &nbsp;·&nbsp;<span id="run-q-count">${questions.length}</span>/${run.total_planned} questions
        </div>
      </div>
      <div class="actions">
        <button class="btn btn-sm" onclick="exportQ('questions')">Export questions</button>
        <button class="btn btn-sm" onclick="exportQ('answers')">Export with answers</button>
      </div>
    </div>`);

  if (active) {
    const j = activeJob.data || {};
    const pct = j.progress || 0;
    parts.push(`
      <div class="card">
        <div class="progress-wrap">
          <div class="progress-head">
            <span class="stage">Generating...</span>
            <span id="run-progress-pct">${pct}%</span>
          </div>
          <div class="progress">
            <div id="run-progress-bar" style="width:${pct}%"></div>
          </div>
          <div style="margin-top:12px;text-align:left">
            <button class="btn btn-danger btn-sm"
                    onclick="cancelGen()">Cancel generation</button>
          </div>
        </div>
      </div>`);
  }

  parts.push(`<div id="questions-list">${renderQuestionsContent(questions, active)}</div>`);

  return parts.join('');
}

function renderQuestionsContent(questions, active) {
  if (!questions.length) {
    if (active) {
      return `<div class="empty-questions">
        <div class="spinner"></div>
        <div>Generating questions...</div>
      </div>`;
    }
    return `<div class="empty-questions">No questions in this quiz</div>`;
  }

  const byTopic = {};
  for (const q of questions) {
    (byTopic[q.topic] = byTopic[q.topic] || []).push(q);
  }

  return Object.entries(byTopic).map(([topic, qs]) => `
    <div class="topic-group">
      <div class="topic-heading">
        ${escapeHtml(topic)}
        <span class="topic-count">${qs.length}</span>
      </div>
      ${qs.map((q, i) => renderQuestionCard(q, i + 1)).join('')}
    </div>
  `).join('');
}

function renderQuestionCard(q, num) {
  const ungrounded = q.grounded === 0 ? ' ungrounded' : '';
  const parts = [];

  parts.push(`<div class="question-card${ungrounded}">
    <div class="q-head">
      <span class="q-num">Q${num}</span>
      <span class="q-type">${escapeHtml(TYPE_LABELS[q.qtype] || q.qtype)}</span>
      ${q.grounded === 0 ? '<span class="q-warn">⚠ No evidence</span>' : ''}
    </div>
    <div class="q-text">${escapeHtml(q.question)}</div>`);

  if (q.options) {
    try {
      const opts = JSON.parse(q.options);
      const labels = ['A', 'B', 'C', 'D'];
      parts.push('<ul class="q-options">');
      opts.forEach((o, i) => {
        const correct = labels[i] === q.answer ? ' correct' : '';
        parts.push(`<li class="${correct}">
          <span class="letter">${labels[i]}</span>
          <span>${escapeHtml(o)}</span>
        </li>`);
      });
      parts.push('</ul>');
    } catch (e) {}
  } else if (q.qtype === 'true_false') {
    const isTrue = q.answer === 'true';
    parts.push(`<ul class="q-options">
      <li class="${isTrue ? 'correct' : ''}">
        <span class="letter">✓</span><span>True</span>
      </li>
      <li class="${!isTrue ? 'correct' : ''}">
        <span class="letter">✗</span><span>False</span>
      </li>
    </ul>`);
  } else if (q.answer) {
    parts.push(`<div class="q-answer"><b>Answer:</b> ${escapeHtml(q.answer)}</div>`);
  }

  if (q.evidence) {
    parts.push(`<div class="q-evidence">
      <b>Evidence (p. ${q.source_page || '?'}):</b>
      ${escapeHtml(q.evidence)}
    </div>`);
  }

  parts.push('</div>');
  return parts.join('');
}

function updateQuestionsList(runId) {
  const el = document.getElementById('questions-list');
  if (!el) return;
  const qs = questionsCache[runId] || [];
  const active = activeJob.id && activeJob.runId === runId;
  el.innerHTML = renderQuestionsContent(qs, active);
  const countEl = document.getElementById('run-q-count');
  if (countEl) countEl.textContent = qs.length;
}

async function onFilePicked() {
  const f = document.getElementById('file-input').files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append('file', f);
  document.getElementById('file-input').value = '';
  try {
    const r = await api('POST', '/api/documents', fd);
    if (r.job_id) {
      activeJob = {
        id: r.job_id, kind: 'ingest',
        docId: r.document_id, runId: null, data: null,
      };
    }
    await loadDocs();
    await selectDoc(r.document_id);
    if (r.message) showToast(r.message, 'info');
    else showToast('File uploaded - processing', 'success');
  } catch (e) {
    showToast('Upload failed: ' + e.message, 'error');
  }
}

async function generate(event) {
  event.preventDefault();
  const topics = document.getElementById('topics').value
    .split('\n').map(s => s.trim()).filter(Boolean);
  const types = Array.from(document.querySelectorAll(
    '.checkbox-chip input[type=checkbox]:checked')).map(c => c.value);
  const per = parseInt(document.getElementById('per-combo').value) || 0;
  const language = document.getElementById('language').value;

  if (!topics.length) return showToast('Enter at least one topic', 'error');
  if (!types.length) return showToast('Select at least one question type', 'error');
  if (per < 1) return showToast('Questions per combination must be at least 1', 'error');

  try {
    const r = await api('POST', `/api/documents/${selectedDocId}/generate`,
      { topics, types, per_combo: per, language });
    activeJob = {
      id: r.job_id, kind: 'generate',
      docId: selectedDocId, runId: r.run_id, data: null,
    };
    await loadRuns(selectedDocId);
    await selectRun(r.run_id);
    showToast(`Started generating ${r.total_planned} questions`, 'info');
  } catch (e) {
    showToast('Generation failed: ' + e.message, 'error');
  }
}

async function cancelGen() {
  if (!activeJob.id) return;
  try {
    await api('POST', `/api/jobs/${activeJob.id}/cancel`);
    showToast('Cancel request sent', 'info');
  } catch (e) {
    showToast('Cancel failed: ' + e.message, 'error');
  }
}

function exportQ(mode) {
  if (!selectedRunId) return;
  window.location = `/api/runs/${selectedRunId}/export?mode=${mode}`;
}

async function pollActiveJob() {
  if (!activeJob.id) return;
  try {
    const j = await api('GET', `/api/jobs/${activeJob.id}`);
    activeJob.data = j;

    if (activeJob.kind === 'ingest' &&
        selectedDocId === activeJob.docId && !selectedRunId) {
      renderMain();
    } else if (activeJob.kind === 'generate' &&
               selectedRunId === activeJob.runId) {
      const bar = document.getElementById('run-progress-bar');
      const pct = document.getElementById('run-progress-pct');
      if (bar) bar.style.width = (j.progress || 0) + '%';
      if (pct) pct.textContent = (j.progress || 0) + '%';
      await loadQuestions(activeJob.runId, true);
    }

    if (['done','failed','cancelled'].includes(j.status)) {
      const finished = { ...activeJob, data: j };
      activeJob.id = null;
      activeJob.data = null;

      if (finished.kind === 'ingest') {
        await loadDocs();
        if (selectedDocId === finished.docId) renderMain();
        if (j.status === 'done') showToast('File processed', 'success');
        else if (j.status === 'failed') showToast('File processing failed: ' + (j.error || ''), 'error');
      } else if (finished.kind === 'generate') {
        await loadRuns(finished.docId);
        if (selectedRunId === finished.runId) {
          await loadQuestions(finished.runId);
          renderMain();
        }
        if (j.status === 'done') showToast('Generation complete', 'success');
        else if (j.status === 'cancelled') showToast('Cancelled', 'info');
        else if (j.status === 'failed') showToast('Generation failed: ' + (j.error || ''), 'error');
      }
    }
  } catch (e) { console.error(e); }
}

async function checkHealth() {
  try {
    const h = await api('GET', '/api/health');
    document.getElementById('api-dot').className =
      'dot ' + (h.api === 'ok' ? 'ok' : 'err');
    const wd = document.getElementById('worker-dot');
    const ws = document.getElementById('worker-state');
    if (h.worker_alive) {
      wd.className = 'dot ' + (h.worker_state === 'ready' ? 'ok' : 'warn');
      ws.textContent = {
        ready: 'Ready', loading_models: 'Loading models',
        loading_llm: 'Loading LLM', starting: 'Starting', failed: 'Failed',
      }[h.worker_state] || h.worker_state;
    } else {
      wd.className = 'dot err';
      ws.textContent = 'Stopped';
    }
    if (docsCache.some(d => d.status === 'deleting')) {
      await loadDocs();
    }
  } catch (e) {
    document.getElementById('api-dot').className = 'dot err';
  }
}

async function init() {
  await loadDocs();
  renderMain();
  checkHealth();
  setInterval(checkHealth, 2500);
  setInterval(pollActiveJob, 1000);
}
init();
</script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return INDEX_HTML

@app.get("/api/health")
def health() -> dict:
    state = db.get_state("worker")
    worker_alive = False
    worker_state = "unknown"
    worker_error = ""
    if state:
        ts = state.get("updated_at", "")
        try:
            t = calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
            worker_alive = (time.time() - t) <= config.WORKER_STALE_THRESHOLD
            worker_state = state.get("value", "unknown")
        except (ValueError, OverflowError):
            worker_alive = False
    return {"api": "ok", "worker_alive": worker_alive,
            "worker_state": worker_state,
            "worker_error": worker_error}

@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)) -> dict:
    if not file.filename:
        raise HTTPException(400, "Filename is missing")
    ext = Path(file.filename).suffix.lower()
    if ext not in config.ALLOWED_EXTS:
        raise HTTPException(400, f"Unsupported extension: {ext}")

    content = await file.read()
    if len(content) > config.MAX_FILE_SIZE:
        raise HTTPException(400, "File size exceeds the allowed limit")

    sha = hashlib.sha256(content).hexdigest()

    existing = db.get_document_by_sha(sha)
    if existing and existing["status"] == "ready":
        return {"document_id": existing["id"],
                "job_id": None,
                "message": "duplicate: document already exists"}

    doc_id = db.new_id("doc_")
    up_dir = config.UPLOADS_DIR / doc_id
    up_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    stored_path = up_dir / safe_name
    with open(stored_path, "wb") as f:
        f.write(content)

    if existing and existing["status"] in ("failed", "deleting"):
        try:
            old_dir = config.UPLOADS_DIR / existing["id"]
            if old_dir.exists():
                shutil.rmtree(old_dir, ignore_errors=True)
            db.delete_document_row(existing["id"])
        except Exception:
            pass

    new_doc_id = db.insert_document(
        filename=safe_name, ext=ext, size_bytes=len(content),
        sha256=sha, stored_path=str(stored_path),
    )
    job_id = db.insert_job(kind="ingest", document_id=new_doc_id)
    ingest_document_task.delay(job_id)
    return {"document_id": new_doc_id, "job_id": job_id}

@app.get("/api/documents")
def list_documents() -> list[dict]:
    return db.list_documents()

@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str) -> dict:
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if doc["status"] == "deleting":
        return {"ok": True, "message": "already deleting"}
    db.update_document(doc_id, status="deleting")
    delete_document_task.delay(doc_id)
    return {"ok": True}

@app.post("/api/documents/{doc_id}/generate")
def start_generation(doc_id: str, body: dict) -> dict:
    doc = db.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if doc["status"] != "ready":
        raise HTTPException(409, f"Document is not ready (status: {doc['status']})")

    topics = body.get("topics", [])
    types = body.get("types", [])
    per_combo = int(body.get("per_combo", 1))
    language = body.get("language", "auto")

    if not topics or not types or per_combo < 1:
        raise HTTPException(400, "topics/types/per_combo are required")
    for t in types:
        if t not in config.QUESTION_TYPES:
            raise HTTPException(400, f"Unsupported question type: {t}")
    if per_combo > 10:
        raise HTTPException(400, "per_combo maximum is 10")
    if len(topics) > 20:
        raise HTTPException(400, "topics maximum is 20")

    total_planned = len(topics) * len(types) * per_combo
    run_id = db.insert_run(
        document_id=doc_id, topics=topics, types=types,
        per_combo=per_combo, language=language,
        total_planned=total_planned,
    )
    job_id = db.insert_job(kind="generate", document_id=doc_id,
                           run_id=run_id, total_units=total_planned)
    generate_questions_task.delay(job_id)
    return {"run_id": run_id, "job_id": job_id, "total_planned": total_planned}

@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job

@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    ok = db.cancel_job(job_id)
    return {"ok": ok,
            "message": "cancelled" if ok else "already finished or not found"}

@app.get("/api/runs")
def list_runs(document_id: str | None = Query(None)) -> list[dict]:
    return db.list_runs(document_id)

@app.get("/api/runs/{run_id}/questions")
def list_questions(run_id: str, after: int = Query(0, ge=0)) -> list[dict]:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return db.list_questions(run_id, after)

@app.get("/api/runs/{run_id}/export")
def export_html(run_id: str, mode: str = Query("questions")) -> Response:
    if mode not in ("questions", "answers"):
        raise HTTPException(400, "mode must be questions or answers")
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    doc = db.get_document(run["document_id"])
    if not doc:
        raise HTTPException(404, "Document not found")

    questions = db.list_questions(run_id, 0)
    lang = run["language"]
    if lang == "auto":
        lang = doc["language"] or "ar"
    direction = "rtl" if lang == "ar" else "ltr"

    html = _build_export_html(
        doc_title=doc["filename"],
        run=run,
        questions=questions,
        mode=mode,
        direction=direction,
        lang=lang,
    )
    fname = f"docqa_{run_id[:8]}_{mode}.html"
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )

@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    db.delete_run(run_id)
    return {"ok": True}

def _build_export_html(*, doc_title: str, run: dict,
                       questions: list[dict], mode: str,
                       direction: str, lang: str) -> str:
    show_answers = mode == "answers"
    by_topic: dict[str, list[dict]] = {}
    for q in questions:
        by_topic.setdefault(q["topic"], []).append(q)

    qtype_labels = {
        "mcq": "Multiple choice",
        "true_false": "True/False",
        "short_answer": "Short answer",
        "essay": "Essay",
        "fill_blank": "Fill in the blank",
    }

    title = "Questions and Answers" if show_answers else "Questions"
    body_parts: list[str] = []
    body_parts.append(f"<h1>{escape_html(doc_title)} — {title}</h1>")
    body_parts.append(
        f"<p class='meta'>{len(questions)} questions · "
        f"{run['done']} completed · {run['skipped']} skipped</p>"
    )

    for topic, qs in by_topic.items():
        body_parts.append(f"<h2>Topic: {escape_html(topic)}</h2>")
        for i, q in enumerate(qs, start=1):
            cls = "q grounded0" if q["grounded"] == 0 else "q"
            parts = [f"<div class='{cls}'>"]
            parts.append(
                f"<div class='qhead'><b>Q{i}.</b> "
                f"<span class='type'>{escape_html(qtype_labels.get(q['qtype'], q['qtype']))}</span>"
                + (" <span class='warn'>⚠</span>" if q["grounded"] == 0 else "")
                + "</div>"
            )
            parts.append(f"<div class='qtext'>{escape_html(q['question'])}</div>")

            if q["options"]:
                try:
                    opts = json.loads(q["options"])
                    labels = ["A", "B", "C", "D"]
                    parts.append("<ul class='opts'>")
                    for j, o in enumerate(opts):
                        correct = show_answers and labels[j] == q["answer"]
                        cls = "correct" if correct else ""
                        parts.append(
                            f"<li class='{cls}'>{labels[j]}. {escape_html(o)}</li>"
                        )
                    parts.append("</ul>")
                except json.JSONDecodeError:
                    pass
            elif q["qtype"] == "true_false":
                parts.append("<ul class='opts'>")
                if show_answers:
                    is_true = q["answer"] == "true"
                    parts.append(f"<li class='{'correct' if is_true else ''}'>True</li>")
                    parts.append(f"<li class='{'correct' if not is_true else ''}'>False</li>")
                else:
                    parts.append("<li>True / False</li>")
                parts.append("</ul>")
            elif show_answers and q["answer"]:
                parts.append(
                    f"<p class='ans'><b>Answer:</b> {escape_html(q['answer'])}</p>"
                )

            if show_answers and q["evidence"]:
                parts.append(
                    f"<p class='ev'><b>Evidence</b> (p. {q['source_page'] or '?'}): "
                    f"{escape_html(q['evidence'])}</p>"
                )
            parts.append("</div>")
            body_parts.append("".join(parts))

    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<title>{escape_html(doc_title)}</title>
<style>
:root{{--fg:#18211f;--mut:#5b6b67;--ac:#0f766e;--warn:#d97706;--bd:#cfd8d5}}
body{{font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;
     color:var(--fg);max-width:850px;margin:24px auto;padding:0 20px;line-height:1.8}}
h1{{font-size:22px;border-bottom:2px solid var(--ac);padding-bottom:6px}}
h2{{font-size:18px;margin-top:24px;color:var(--ac)}}
.meta{{color:var(--mut);font-size:13px}}
.q{{border:1px solid var(--bd);border-radius:6px;padding:10px 14px;margin:10px 0;
    background:#fafbfb;page-break-inside:avoid}}
.q.grounded0{{border-inline-start:3px solid var(--warn)}}
.qhead{{margin-bottom:4px}}
.qhead .type{{display:inline-block;padding:1px 8px;background:#e6ecea;color:var(--ac);
             border-radius:10px;font-size:11px;margin-inline-start:6px}}
.warn{{color:var(--warn)}}
.qtext{{margin:6px 0;font-size:15px}}
ul.opts{{list-style:none;padding-inline-start:0;margin:6px 0}}
ul.opts li{{padding:2px 0}}
ul.opts li.correct{{font-weight:bold;color:var(--ac)}}
.ans{{margin:6px 0;font-size:14px}}
.ev{{font-style:italic;color:var(--mut);font-size:13px;margin-top:6px;
    padding-inline-start:10px;border-inline-start:2px solid var(--ac)}}
@media print{{body{{max-width:none;margin:0}} .q{{break-inside:avoid}}}}
</style>
</head>
<body>
{''.join(body_parts)}
</body>
</html>
"""

def escape_html(s) -> str:
    if s is None:
        return ""
    return (str(s)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#39;"))

@app.on_event("startup")
def _startup() -> None:
    db.init()
